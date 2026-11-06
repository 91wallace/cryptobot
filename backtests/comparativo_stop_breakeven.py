#!/usr/bin/env python3
"""
Backtest Comparativo de Variáveis de Stop:
1. Atual VM (Alvo 1 Nível / 100% Fixo sem Breakeven)
2. Atual Trailing Lite-3.8 (Stop só move após 2 canais / 200%)
3. Proposta do Usuário (Stop vai para entrada / 0 a 0 assim que rompe 100% do canal)

Testado em 35+ dias de dados reais 5m SOL/USDT da KuCoin Futures.
"""
import sys
import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pandas as pd
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(BASE_DIR / "core"))
sys.path.insert(0, str(BASE_DIR / "strategies"))

from strategies.strategy import EstrategiaFimathe, Direcao, Sinal


def carregar_dados_completos() -> pd.DataFrame:
    p30 = BASE_DIR / "data" / "kucoin_SOL_USDT_USDT_5m_30dias.csv"
    p7 = BASE_DIR / "data" / "kucoin_SOL_USDT_USDT_5m_7dias_backtest.csv"
    
    dfs = []
    if p30.exists():
        dfs.append(pd.read_csv(p30, index_col=0, parse_dates=True))
    if p7.exists():
        dfs.append(pd.read_csv(p7, index_col=0, parse_dates=True))
        
    if not dfs:
        raise FileNotFoundError("Nenhum CSV de histórico encontrado.")
        
    df = pd.concat(dfs)
    df = df[~df.index.duplicated(keep="last")]
    df = df.sort_index()
    return df


def simular_cenario(
    df: pd.DataFrame,
    nome_cenario: str,
    modo_stop_breakeven: str,  # "atual_alvo_fixo", "atual_trailing_2degraus", "proposta_breakeven_100"
    alavancagem: float = 5.0,
    capital_inicial: float = 1000.0,
    cb_pausa_horas: float = 6.0,
) -> dict:
    taxa_taker = 0.0006  # 0.06%
    slippage = 0.0002    # 0.02%
    capital = capital_inicial
    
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
    
    posicao = None
    trades = []
    circuit_breaker_ate = None
    
    # Aquecimento de 30 velas
    start_idx = 30
    
    # Rastreamento de métricas específicas
    salvos_pelo_be = 0
    violinadas_be = 0
    
    for i in range(start_idx, len(df)):
        ts_atual = df.index[i]
        candle = df.iloc[i]
        c_open = float(candle["open"])
        c_high = float(candle["high"])
        c_low = float(candle["low"])
        c_close = float(candle["close"])
        
        # 1. Gerenciar posição aberta
        if posicao is not None:
            compra = posicao["side"] == "buy"
            amp = posicao["amplitude"]
            
            # Atualiza extremo da operação
            preco_extremo_candle = c_high if compra else c_low
            if compra:
                posicao["extremo"] = max(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["extremo"] - posicao["entrada"]
            else:
                posicao["extremo"] = min(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["entrada"] - posicao["extremo"]
                
            # Lógica de atualização do Stop
            if modo_stop_breakeven == "atual_alvo_fixo":
                # Não mexe no stop; sai no alvo (1 canal) ou no stop inicial
                pass
            elif modo_stop_breakeven == "atual_trailing_2degraus":
                # Forma Atual: Só move quando avança >= 2 degraus (200% do canal)
                passos = int(avanco // amp) if amp > 0 else 0
                if passos >= 2:
                    mult = passos - 1
                    novo_stop = posicao["entrada"] + (mult * amp) if compra else posicao["entrada"] - (mult * amp)
                    if (novo_stop > posicao["stop"]) if compra else (novo_stop < posicao["stop"]):
                        posicao["stop"] = novo_stop
            elif modo_stop_breakeven == "proposta_breakeven_100":
                # PROPOSTA DO USUÁRIO: Ao romper 100% do canal (avanço >= 1.0 * amp), stop vai para a entrada!
                passos = int(avanco // amp) if amp > 0 else 0
                if passos >= 1:
                    if passos == 1:
                        # Move exatamente para a entrada (Breakeven / 0 a 0)
                        novo_stop = posicao["entrada"]
                    else:
                        # Continua o trailing stop nos degraus seguintes (+1 canal, +2 canais...)
                        mult = passos - 1
                        novo_stop = posicao["entrada"] + (mult * amp) if compra else posicao["entrada"] - (mult * amp)
                        
                    if (novo_stop > posicao["stop"]) if compra else (novo_stop < posicao["stop"]):
                        posicao["stop"] = novo_stop
            
            # Verificação de Saída
            atingiu_stop = (c_low <= posicao["stop"]) if compra else (c_high >= posicao["stop"])
            atingiu_alvo = (c_high >= posicao["alvo"]) if compra else (c_low <= posicao["alvo"])
            
            if atingiu_stop or atingiu_alvo:
                if atingiu_stop and atingiu_alvo:
                    motivo = "stop"
                    preco_saida = posicao["stop"] * (1 - slippage if compra else 1 + slippage)
                elif atingiu_alvo:
                    motivo = "alvo"
                    preco_saida = posicao["alvo"] * (1 - slippage if compra else 1 + slippage)
                else:
                    if abs(posicao["stop"] - posicao["entrada"]) < (amp * 0.05):
                        motivo = "breakeven"
                    elif (posicao["stop"] > posicao["entrada"]) if compra else (posicao["stop"] < posicao["entrada"]):
                        motivo = "trailing_gain"
                    else:
                        motivo = "stop_loss"
                    preco_saida = posicao["stop"] * (1 - slippage if compra else 1 + slippage)
                    
                # Cálculos PnL
                fator_dir = 1.0 if compra else -1.0
                pnl_bruto_pct = ((preco_saida - posicao["entrada"]) / posicao["entrada"]) * fator_dir
                custo_taxas_pct = taxa_taker * 2
                pnl_liq_pct = (pnl_bruto_pct - custo_taxas_pct) * alavancagem
                pnl_usd = capital * pnl_liq_pct
                
                capital = max(0.0, capital + pnl_usd)
                
                trades.append({
                    "ts_entrada": posicao["ts_entrada"],
                    "ts_saida": ts_atual,
                    "side": posicao["side"],
                    "motivo": motivo,
                    "pnl_pct": pnl_liq_pct * 100,
                    "pnl_usd": pnl_usd,
                    "saldo": capital,
                    "duracao_min": int((ts_atual - posicao["ts_entrada"]).total_seconds() / 60),
                })
                
                # Circuit Breaker só para loss real (não breakeven ou gain)
                if motivo == "stop_loss" and pnl_usd < 0:
                    circuit_breaker_ate = ts_atual + timedelta(hours=cb_pausa_horas)
                    
                posicao = None
                continue
                
        # 2. Avaliação de nova entrada
        if circuit_breaker_ate is not None:
            if ts_atual < circuit_breaker_ate:
                continue
            else:
                circuit_breaker_ate = None
                
        df_hist = df.iloc[max(0, i - 150):i]
        sinal = estrategia.avaliar(df_hist)
        if sinal is None:
            continue
            
        compra = sinal.direcao is Direcao.COMPRA
        preco_exec = c_open * (1 + slippage if compra else 1 - slippage)
        amp = (sinal.grade or {}).get("amplitude", abs(sinal.alvos[0] - preco_exec))
        
        # Definição do Alvo de acordo com o modo
        if modo_stop_breakeven == "atual_alvo_fixo":
            alvo = sinal.alvos[0]
        else:
            # Nos modos com trailing, busca surfar até o último nível (alvo estendido de 3 a 4 canais)
            alvo = sinal.alvos[-1] if len(sinal.alvos) >= 2 else (preco_exec + amp * 3 if compra else preco_exec - amp * 3)
            
        posicao = {
            "ts_entrada": ts_atual,
            "side": "buy" if compra else "sell",
            "entrada": preco_exec,
            "stop": sinal.stop_loss,
            "stop_inicial": sinal.stop_loss,
            "alvo": alvo,
            "amplitude": amp,
            "extremo": preco_exec,
        }

    # Consolidação de Métricas
    total_trades = len(trades)
    if total_trades == 0:
        return {"nome": nome_cenario, "trades": 0, "saldo_final": capital_inicial}
        
    pnls = [t["pnl_usd"] for t in trades]
    ganhos = [p for p in pnls if p > 0]
    perdas = [abs(p) for p in pnls if p < 0]
    
    winrate = (len(ganhos) / total_trades) * 100
    pnl_total = capital - capital_inicial
    retorno_pct = (pnl_total / capital_inicial) * 100
    pf = (sum(ganhos) / sum(perdas)) if sum(perdas) > 0 else 999.0
    
    # Drawdown
    saldos = [capital_inicial] + [t["saldo"] for t in trades]
    picos = np.maximum.accumulate(saldos)
    dds = (picos - saldos) / picos * 100
    max_dd = np.max(dds)
    
    contagem_motivos = {}
    for t in trades:
        m = t["motivo"]
        contagem_motivos[m] = contagem_motivos.get(m, 0) + 1
        
    return {
        "nome": nome_cenario,
        "total_trades": total_trades,
        "saldo_final": capital,
        "lucro_usd": pnl_total,
        "retorno_pct": retorno_pct,
        "winrate": winrate,
        "profit_factor": pf,
        "max_dd_pct": max_dd,
        "motivos": contagem_motivos,
        "trades_detalhe": trades,
    }


def main():
    print("=" * 95)
    print(" 🔬 BACKTEST COMPARATIVO: IMPACTO DA VARIÁVEL DE STOP A 100% DO CANAL (BREAKEVEN)")
    print("=" * 95)
    
    df = carregar_dados_completos()
    print(f"📊 Dataset Carregado : {len(df)} candles de 5m ({df.index[0]} até {df.index[-1]})")
    print(f"⏱️ Duração Coberta    : {(df.index[-1] - df.index[0]).days} dias de operação contínua")
    print(f"💰 Capital Inicial   : $1.000,00 USDT | Alavancagem: 5x | Par: SOL/USDT:USDT")
    print("-" * 95)
    
    cenarios = [
        ("1. Atual VM (Alvo 1 Fixo sem BE)", "atual_alvo_fixo"),
        ("2. Atual Trailing (Stop move só em 200%)", "atual_trailing_2degraus"),
        ("3. Proposta Usuário (Stop no 0 a 0 aos 100%)", "proposta_breakeven_100"),
    ]
    
    resultados = []
    for nome, modo in cenarios:
        print(f"⏳ Executando simulação: {nome}...")
        t0 = time.time()
        res = simular_cenario(df, nome, modo)
        t_exec = time.time() - t0
        print(f"   Concluído em {t_exec:.2f}s | Retorno: {res['retorno_pct']:+.2f}% | PF: {res['profit_factor']:.2f} | Max DD: {res['max_dd_pct']:.2f}%")
        resultados.append(res)
        
    print("\n" + "=" * 95)
    print(" 📋 TABELA COMPARATIVA DE RESULTADOS")
    print("=" * 95)
    print(f"{'Cenário':<42} {'Trades':<8} {'Winrate':<9} {'Lucro ($)':<12} {'Retorno (%)':<13} {'Profit Factor':<15} {'Max DD (%)':<10}")
    print("-" * 95)
    
    for r in resultados:
        cor = "+" if r['lucro_usd'] >= 0 else ""
        print(
            f"{r['nome']:<42} "
            f"{r['total_trades']:<8} "
            f"{r['winrate']:<8.1f}% "
            f"{cor}{r['lucro_usd']:<11.2f} "
            f"{cor}{r['retorno_pct']:<12.2f}% "
            f"{r['profit_factor']:<15.2f} "
            f"{r['max_dd_pct']:<10.2f}%"
        )
    print("=" * 95)
    
    print("\n🔍 DETALHAMENTO DE SAÍDAS POR MOTIVO:")
    print("-" * 95)
    for r in resultados:
        motivos_str = " | ".join([f"{k}: {v}" for k, v in r["motivos"].items()])
        print(f"• {r['nome']}:\n  └─ {motivos_str}")
    print("-" * 95)


if __name__ == "__main__":
    main()
