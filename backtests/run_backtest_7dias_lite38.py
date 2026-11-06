#!/usr/bin/env python3
"""
Backtest Oficial de 7 Dias: Rompimento Trailingstop Lite-3.8
Par: SOL/USDT:USDT (KuCoin Futures 5m)
Simula exatamente a estratégia ativa na VM:
- Fimathe Lite-3.8 (Pivô 4, Qtd Níveis 4, Amplitude Mín 0.4%, Stop Fora da Caixinha)
- Trailing Stop Progressivo (Degrau de 1.0x Amplitude)
- Circuit Breaker (Pausa de 6h após 1 stop dentro da janela de 24h)
- Alavancagem 5x e Taxas Reais KuCoin Futures (0.06% Taker)
"""
import sys
import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pandas as pd
import numpy as np

# Configurar paths
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(BASE_DIR / "core"))
sys.path.insert(0, str(BASE_DIR / "strategies"))

import ccxt
from strategies.strategy import EstrategiaFimathe, Direcao, Sinal


def baixar_dados_kucoin_7dias(symbol: str = "SOL/USDT:USDT", dias: int = 7) -> pd.DataFrame:
    """Busca candles de 5m paginados na KuCoin Futures API com cache local."""
    cache_dir = BASE_DIR / "data"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"kucoin_{symbol.replace('/', '_').replace(':', '_')}_5m_{dias}dias_backtest.csv"

    # Verificar se temos cache com menos de 1 hora
    if cache_file.exists():
        idade = time.time() - cache_file.stat().st_mtime
        if idade < 3600:
            print(f"📦 Usando dados em cache ({idade/60:.1f} min atrás): {cache_file.name}")
            df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
            return df

    dias_totais = dias + 1  # +1 dia para aquecimento dos fractais/pivôs
    target_candles = dias_totais * 288
    kf = ccxt.kucoinfutures({"enableRateLimit": True, "timeout": 25000})
    now_ms = int(time.time() * 1000)
    total_ms = target_candles * 5 * 60 * 1000
    start_ms = now_ms - total_ms

    print(f"📡 Baixando {target_candles} velas de 5m ({dias_totais} dias) da KuCoin Futures para {symbol}...")
    all_ohlcv = []
    curr_since = start_ms

    while len(all_ohlcv) < target_candles:
        try:
            ohlcv = kf.fetch_ohlcv(symbol, timeframe="5m", since=curr_since, limit=200)
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            curr_since = ohlcv[-1][0] + (5 * 60 * 1000)
            if curr_since >= now_ms:
                break
            time.sleep(0.08)
        except Exception as e:
            print(f"Aviso na busca: {e}. Aguardando...")
            time.sleep(1.0)
            break

    # Remover duplicatas e ordenar
    unique_map = {item[0]: item for item in all_ohlcv}
    sorted_items = [unique_map[k] for k in sorted(unique_map.keys())]

    records = []
    for item in sorted_items:
        records.append({
            "timestamp": pd.to_datetime(item[0], unit="ms", utc=True),
            "open": float(item[1]),
            "high": float(item[2]),
            "low": float(item[3]),
            "close": float(item[4]),
            "volume": float(item[5]),
        })

    df = pd.DataFrame(records).set_index("timestamp")
    df.to_csv(cache_file)
    print(f"✅ Total baixado: {len(df)} velas de 5m ({df.index[0]} até {df.index[-1]}).")
    return df


def executar_backtest():
    symbol = "SOL/USDT:USDT"
    dias = 7
    df = baixar_dados_kucoin_7dias(symbol, dias=dias)

    # Identificar ponto de início do período de teste (exatos 7 dias atrás)
    dt_fim = df.index[-1]
    dt_inicio = dt_fim - timedelta(days=dias)

    print("\n" + "=" * 90)
    print(f" 🚀 BACKTEST OFICIAL: ESTRATÉGIA LITE-3.8 ({dias} DIAS)")
    print("=" * 90)
    print(f"Par / Mercado     : {symbol} (KuCoin Futures)")
    print(f"Período Avaliado  : {dt_inicio.strftime('%Y-%m-%d %H:%M UTC')} até {dt_fim.strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"Total de Velas    : {len(df[df.index >= dt_inicio])} velas de 5m")
    print(f"Alavancagem       : 5x | Margem: 100% (Juros Compostos)")
    print(f"Taxa KuCoin       : 0.06% Taker (entrada e saída) | Slippage: 0.02%")
    print(f"Circuit Breaker   : 1 Stop -> Pausa de 6h")
    print(f"Capital Inicial   : $1.000,00 USDT")
    print("-" * 90)

    # Configuração oficial da estratégia
    estrategia = EstrategiaFimathe(
        janela_pivo=4,
        qtd_niveis=4,
        folga_stop=0.10,
        amplitude_min_pct=0.40,
        modo_stop="fora_caixinha",
        atr_filtro_ativo=False,
        romper_no_canal=True,
        ker_filtro_ativo=False,
    )

    alavancagem = 5.0
    taxa_taker = 0.0006  # 0.06%
    slippage = 0.0002    # 0.02%
    capital_inicial = 1000.0
    capital = capital_inicial

    # Estado da simulação
    posicao = None
    trades = []
    circuit_breaker_ate = None
    ultimo_candle_processado = None

    # Índice onde começa a avaliação oficial de 7 dias
    start_idx = df.index.get_indexer([dt_inicio], method="bfill")[0]
    min_warmup = 4 * 4 + 2
    if start_idx < min_warmup:
        start_idx = min_warmup

    fator_degrau = 1.00

    for i in range(start_idx, len(df)):
        ts_atual = df.index[i]
        candle_atual = df.iloc[i]
        c_open = float(candle_atual["open"])
        c_high = float(candle_atual["high"])
        c_low = float(candle_atual["low"])
        c_close = float(candle_atual["close"])

        # -------------------------------------------------------------
        # 1. Gerenciamento de Posição Aberta
        # -------------------------------------------------------------
        if posicao is not None:
            compra = posicao["side"] == "buy"
            amp = posicao["amplitude"]
            degrau = amp * fator_degrau

            # A) Atualização do Trailing Stop intra-candle
            preco_extremo_candle = c_high if compra else c_low
            if compra:
                posicao["extremo"] = max(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["extremo"] - posicao["entrada"]
            else:
                posicao["extremo"] = min(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["entrada"] - posicao["extremo"]

            passos = int(avanco // degrau) if degrau > 0 else 0
            if passos >= 2:
                mult = (passos - 1) * fator_degrau
                novo_stop = posicao["entrada"] + mult * amp if compra else posicao["entrada"] - mult * amp
                if (novo_stop > posicao["stop"]) if compra else (novo_stop < posicao["stop"]):
                    posicao["stop"] = novo_stop

            # B) Verificação de saída (Stop Loss, Trailing Stop ou Alvo)
            atingiu_stop = (c_low <= posicao["stop"]) if compra else (c_high >= posicao["stop"])
            atingiu_alvo = (c_high >= posicao["alvo"]) if compra else (c_low <= posicao["alvo"])

            if atingiu_stop or atingiu_alvo:
                # Se ambos ocorrerem na mesma vela de 5m, assume stop por conservadorismo
                if atingiu_stop and atingiu_alvo:
                    motivo = "stop"
                    preco_saida = posicao["stop"] * (1 - slippage if compra else 1 + slippage)
                elif atingiu_alvo:
                    motivo = "alvo"
                    preco_saida = posicao["alvo"] * (1 - slippage if compra else 1 + slippage)
                else:
                    motivo = "trailing_stop" if ((posicao["stop"] > posicao["entrada"]) if compra else (posicao["stop"] < posicao["entrada"])) else "stop"
                    preco_saida = posicao["stop"] * (1 - slippage if compra else 1 + slippage)

                # Cálculo de PnL financeiro
                fator_dir = 1.0 if compra else -1.0
                pnl_bruto_pct = ((preco_saida - posicao["entrada"]) / posicao["entrada"]) * fator_dir
                
                # Custos de corretagem KuCoin Futuros alavancado
                custo_taxas_pct = (taxa_taker * 2)
                pnl_liq_pct = (pnl_bruto_pct - custo_taxas_pct) * alavancagem
                
                pnl_usd = capital * pnl_liq_pct
                saldo_anterior = capital
                capital = max(0.0, capital + pnl_usd)

                duracao_min = int((ts_atual - posicao["ts_entrada"]).total_seconds() / 60)

                trade_info = {
                    "num": len(trades) + 1,
                    "ts_entrada": posicao["ts_entrada"],
                    "ts_saida": ts_atual,
                    "side": posicao["side"].upper(),
                    "entrada": posicao["entrada"],
                    "saida": preco_saida,
                    "stop_inicial": posicao["stop_inicial"],
                    "alvo": posicao["alvo"],
                    "motivo": motivo,
                    "duracao_min": duracao_min,
                    "pnl_pct": pnl_liq_pct * 100,
                    "pnl_usd": pnl_usd,
                    "saldo": capital,
                }
                trades.append(trade_info)

                # Ativação do Circuit Breaker se for Stop Loss
                if motivo == "stop" and pnl_usd < 0:
                    circuit_breaker_ate = ts_atual + timedelta(hours=6)

                posicao = None
                continue

        # -------------------------------------------------------------
        # 2. Avaliação de Nova Entrada (Candles Fechados)
        # -------------------------------------------------------------
        # Se estiver em pausa pelo Circuit Breaker, pula
        if circuit_breaker_ate is not None:
            if ts_atual < circuit_breaker_ate:
                continue
            else:
                circuit_breaker_ate = None

        # Avalia com base nos candles até o candle anterior fechado
        df_hist = df.iloc[:i]
        sinal = estrategia.avaliar(df_hist)
        if sinal is None:
            continue

        compra = sinal.direcao is Direcao.COMPRA
        preco_exec = c_open * (1 + slippage if compra else 1 - slippage)

        posicao = {
            "ts_entrada": ts_atual,
            "side": "buy" if compra else "sell",
            "entrada": preco_exec,
            "stop": sinal.stop_loss,
            "stop_inicial": sinal.stop_loss,
            "alvo": sinal.alvos[0],
            "amplitude": (sinal.grade or {}).get("amplitude", abs(sinal.alvos[0] - preco_exec)),
            "extremo": preco_exec,
        }

    # -------------------------------------------------------------
    # Relatório e Métricas
    # -------------------------------------------------------------
    print("\n📋 LISTA DE TRADES EXECUTADOS NOS ÚLTIMOS 7 DIAS:")
    print("-" * 90)
    print(f"{'#':<3} {'Entrada (UTC)':<16} {'Lado':<5} {'Entrada':<9} {'Saída':<9} {'Motivo':<13} {'Duração':<7} {'PnL (%)':<9} {'PnL ($)':<10} {'Saldo ($)':<10}")
    print("-" * 90)

    for t in trades:
        cor_sinal = "+" if t["pnl_usd"] > 0 else ""
        print(f"{t['num']:<3} {t['ts_entrada'].strftime('%m-%d %H:%M'):<16} {t['side']:<5} {t['entrada']:<9.3f} {t['saida']:<9.3f} {t['motivo']:<13} {t['duracao_min']}m{' ':<3} {cor_sinal}{t['pnl_pct']:<8.2f}% {cor_sinal}{t['pnl_usd']:<9.2f} ${t['saldo']:<9.2f}")

    if not trades:
        print("Nenhum trade executado no período (mercado em consolidação ou filtrado pelo pivô).")
        return

    # Cálculos estatísticos
    pnls = [t["pnl_usd"] for t in trades]
    pnls_pct = [t["pnl_pct"] for t in trades]
    ganhos = [p for p in pnls if p > 0]
    perdas = [abs(p) for p in pnls if p <= 0]

    total_trades = len(trades)
    wins = len(ganhos)
    losses = len(perdas)
    win_rate = (wins / total_trades) * 100 if total_trades > 0 else 0.0

    lucro_bruto = sum(ganhos)
    prejuizo_bruto = sum(perdas)
    profit_factor = (lucro_bruto / prejuizo_bruto) if prejuizo_bruto > 0 else (999.0 if lucro_bruto > 0 else 0.0)

    retorno_usd = capital - capital_inicial
    retorno_pct = (retorno_usd / capital_inicial) * 100

    # Curva de drawdown
    saldos = [capital_inicial] + [t["saldo"] for t in trades]
    picos = np.maximum.accumulate(saldos)
    dds = (picos - saldos) / picos * 100
    max_dd = float(np.max(dds)) if len(dds) > 0 else 0.0

    print("-" * 90)
    print("📊 RESUMO DE PERFORMANCE (7 DIAS):")
    print("-" * 90)
    print(f"• Saldo Inicial       : ${capital_inicial:,.2f} USDT")
    print(f"• Saldo Final         : ${capital:,.2f} USDT")
    print(f"• Lucro / Prejuízo Líq: {('+' if retorno_usd >= 0 else '')}${retorno_usd:,.2f} USDT ({'+' if retorno_pct >= 0 else ''}{retorno_pct:.2f}%)")
    print(f"• Total de Operações  : {total_trades}")
    print(f"• Operações Vencedoras: {wins} ({win_rate:.1f}%)")
    print(f"• Operações Perdedoras: {losses} ({100 - win_rate:.1f}%)")
    print(f"• Fator de Lucro (PF) : {profit_factor:.2f}")
    print(f"• Drawdown Máximo     : {max_dd:.2f}%")
    if ganhos:
        print(f"• Maior Ganho         : +${max(ganhos):,.2f} USDT (+{max([t['pnl_pct'] for t in trades]):.2f}%)")
    if perdas:
        print(f"• Maior Perda         : -${max(perdas):,.2f} USDT ({min([t['pnl_pct'] for t in trades]):.2f}%)")
    print("=" * 90)


if __name__ == "__main__":
    executar_backtest()
