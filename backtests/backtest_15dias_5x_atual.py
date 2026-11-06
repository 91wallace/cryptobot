#!/usr/bin/env python3
"""
Backtest Oficial de 15 Dias - SOL/USDT:USDT (KuCoin Futures 5m)
Configuração exata do robô na VM (.env e main.py):
  - Par: SOL/USDT:USDT (5m)
  - Período: Últimos 15 dias
  - Alavancagem: 5x
  - Estratégia: Rompimento Trailingstop Lite-3.8 (Pivô 4, Níveis 4, Folga 0.10, Amp Mín 0.40%, Fora da Caixinha)
  - Circuit Breaker: 1 Loss -> 6h de pausa (janela 24h)
  - Taxas: Taker 0.06% + Slippage 0.02%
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


def obter_dados_15dias() -> pd.DataFrame:
    p30 = BASE_DIR / "data" / "kucoin_SOL_USDT_USDT_5m_30dias.csv"
    p7 = BASE_DIR / "data" / "kucoin_SOL_USDT_USDT_5m_7dias_backtest.csv"
    dfs = []
    if p30.exists():
        dfs.append(pd.read_csv(p30, index_col=0, parse_dates=True))
    if p7.exists():
        dfs.append(pd.read_csv(p7, index_col=0, parse_dates=True))
    
    if not dfs:
        raise FileNotFoundError("CSVs de dados não encontrados em data/")
    df = pd.concat(dfs)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    
    dt_fim = df.index[-1]
    dt_inicio = dt_fim - timedelta(days=15)
    df_15d = df[df.index >= dt_inicio]
    return df, df_15d, dt_inicio, dt_fim


def rodar_simulacao(df_completo: pd.DataFrame, dt_inicio, modo_alvo: str = "alvo_1_fixo", alavancagem: float = 5.0, capital_inicial: float = 1000.0) -> dict:
    taxa_taker = 0.0006
    slippage = 0.0002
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
    
    start_idx = df_completo.index.get_indexer([dt_inicio], method="bfill")[0]
    posicao = None
    trades = []
    circuit_breaker_ate = None
    
    for i in range(start_idx, len(df_completo)):
        ts_atual = df_completo.index[i]
        candle = df_completo.iloc[i]
        c_open = float(candle["open"])
        c_high = float(candle["high"])
        c_low = float(candle["low"])
        c_close = float(candle["close"])
        
        # 1. Gerenciar posição aberta
        if posicao is not None:
            compra = posicao["side"] == "buy"
            amp = posicao["amplitude"]
            
            preco_extremo_candle = c_high if compra else c_low
            if compra:
                posicao["extremo"] = max(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["extremo"] - posicao["entrada"]
            else:
                posicao["extremo"] = min(posicao["extremo"], preco_extremo_candle)
                avanco = posicao["entrada"] - posicao["extremo"]
                
            # Trailing stop para modo estendido
            if modo_alvo == "trailing_lite38":
                passos = int(avanco // amp) if amp > 0 else 0
                if passos >= 2:
                    mult = passos - 1
                    novo_stop = posicao["entrada"] + (mult * amp) if compra else posicao["entrada"] - (mult * amp)
                    if (novo_stop > posicao["stop"]) if compra else (novo_stop < posicao["stop"]):
                        posicao["stop"] = novo_stop
                        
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
                    lucro_travado = (posicao["stop"] > posicao["entrada"]) if compra else (posicao["stop"] < posicao["entrada"])
                    motivo = "trailing_gain" if lucro_travado else "stop_loss"
                    preco_saida = posicao["stop"] * (1 - slippage if compra else 1 + slippage)
                    
                fator_dir = 1.0 if compra else -1.0
                pnl_bruto_pct = ((preco_saida - posicao["entrada"]) / posicao["entrada"]) * fator_dir
                custo_taxas_pct = taxa_taker * 2
                pnl_liq_pct = (pnl_bruto_pct - custo_taxas_pct) * alavancagem
                pnl_usd = capital * pnl_liq_pct
                capital = max(0.0, capital + pnl_usd)
                
                trades.append({
                    "num": len(trades) + 1,
                    "ts_entrada": posicao["ts_entrada"],
                    "ts_saida": ts_atual,
                    "side": posicao["side"].upper(),
                    "entrada": posicao["entrada"],
                    "saida": preco_saida,
                    "motivo": motivo,
                    "duracao_min": int((ts_atual - posicao["ts_entrada"]).total_seconds() / 60),
                    "pnl_pct": pnl_liq_pct * 100,
                    "pnl_usd": pnl_usd,
                    "saldo": capital,
                })
                
                if motivo in ("stop", "stop_loss") and pnl_usd < 0:
                    circuit_breaker_ate = ts_atual + timedelta(hours=6.0)
                    
                posicao = None
                continue
                
        # 2. Avaliação de nova entrada
        if circuit_breaker_ate is not None:
            if ts_atual < circuit_breaker_ate:
                continue
            else:
                circuit_breaker_ate = None
                
        df_hist = df_completo.iloc[max(0, i - 150):i]
        sinal = estrategia.avaliar(df_hist)
        if sinal is None:
            continue
            
        compra = sinal.direcao is Direcao.COMPRA
        preco_exec = c_open * (1 + slippage if compra else 1 - slippage)
        amp = (sinal.grade or {}).get("amplitude", abs(sinal.alvos[0] - preco_exec))
        
        if modo_alvo == "alvo_1_fixo":
            alvo = sinal.alvos[0]
        else:
            alvo = sinal.alvos[-1] if len(sinal.alvos) >= 2 else (preco_exec + amp * 3 if compra else preco_exec - amp * 3)
            
        posicao = {
            "ts_entrada": ts_atual,
            "side": "buy" if compra else "sell",
            "entrada": preco_exec,
            "stop": sinal.stop_loss,
            "alvo": alvo,
            "amplitude": amp,
            "extremo": preco_exec,
        }
        
    pnls = [t["pnl_usd"] for t in trades]
    ganhos = [p for p in pnls if p > 0]
    perdas = [abs(p) for p in pnls if p < 0]
    
    total_trades = len(trades)
    winrate = (len(ganhos) / total_trades * 100) if total_trades > 0 else 0.0
    pnl_total = capital - capital_inicial
    retorno_pct = (pnl_total / capital_inicial) * 100
    pf = (sum(ganhos) / sum(perdas)) if sum(perdas) > 0 else 999.0
    
    saldos = [capital_inicial] + [t["saldo"] for t in trades]
    picos = np.maximum.accumulate(saldos)
    dds = (picos - saldos) / picos * 100
    max_dd = np.max(dds) if len(dds) > 0 else 0.0
    
    return {
        "trades": trades,
        "total_trades": total_trades,
        "winrate": winrate,
        "capital_final": capital,
        "lucro_usd": pnl_total,
        "retorno_pct": retorno_pct,
        "profit_factor": pf,
        "max_dd_pct": max_dd,
    }


def main():
    df_completo, df_15d, dt_inicio, dt_fim = obter_dados_15dias()
    
    print("\n" + "=" * 90)
    print(" 🚀 BACKTEST OFICIAL: ESTRATÉGIA LITE-3.8 CONFIGURAÇÃO ATUAL (15 DIAS - 5X)")
    print("=" * 90)
    print(f"Par / Mercado        : SOL/USDT:USDT (KuCoin Futures)")
    print(f"Período Avaliado     : {dt_inicio.strftime('%Y-%m-%d %H:%M UTC')} até {dt_fim.strftime('%Y-%m-%d %H:%M UTC')} (15 Dias)")
    print(f"Total de Velas (5m)  : {len(df_15d)} velas")
    print(f"Alavancagem          : 5x | Margem: 100% (Juros Compostos)")
    print(f"Taxas                : KuCoin Taker 0.06% + Slippage 0.02%")
    print(f"Circuit Breaker      : 1 Stop -> 6h de Pausa (Janela 24h)")
    print(f"Capital Inicial      : $1.000,00 USDT")
    print("-" * 90)
    
    # 1. Configuração ativa no robô hoje (Alvo 1 Fixo)
    res_atual = rodar_simulacao(df_completo, dt_inicio, modo_alvo="alvo_1_fixo", alavancagem=5.0)
    
    print("\n📋 LISTA DE TRADES EXECUTADOS NOS ÚLTIMOS 15 DIAS (CONFIGURAÇÃO ATUAL DA VM):")
    print("-" * 90)
    print(f"{'#':<3} {'Entrada (UTC)':<16} {'Lado':<5} {'Entrada':<9} {'Saída':<9} {'Motivo':<12} {'Duração':<7} {'PnL (%)':<9} {'PnL ($)':<10} {'Saldo ($)':<10}")
    print("-" * 90)
    
    for t in res_atual["trades"]:
        cor = "+" if t["pnl_usd"] > 0 else ""
        print(
            f"{t['num']:<3} {t['ts_entrada'].strftime('%m-%d %H:%M'):<16} "
            f"{t['side']:<5} {t['entrada']:<9.3f} {t['saida']:<9.3f} {t['motivo']:<12} "
            f"{t['duracao_min']}m{' ':<3} {cor}{t['pnl_pct']:<8.2f}% {cor}{t['pnl_usd']:<9.2f} ${t['saldo']:<9.2f}"
        )
        
    print("-" * 90)
    print("📊 RESUMO DE PERFORMANCE (15 DIAS - CONFIGURAÇÃO ATUAL DA VM):")
    print("-" * 90)
    print(f"• Saldo Inicial       : $ 1.000,00 USDT")
    print(f"• Saldo Final         : $ {res_atual['capital_final']:,.2f} USDT")
    cor_ret = "+" if res_atual['lucro_usd'] >= 0 else ""
    print(f"• Lucro Líquido Total : {cor_ret}$ {res_atual['lucro_usd']:,.2f} USDT ({cor_ret}{res_atual['retorno_pct']:.2f}%)")
    print(f"• Total de Trades     : {res_atual['total_trades']}")
    print(f"• Taxa de Acerto      : {res_atual['winrate']:.1f}%")
    print(f"• Profit Factor       : {res_atual['profit_factor']:.2f}")
    print(f"• Rebaixamento Máx    : {res_atual['max_dd_pct']:.2f}%")
    print("=" * 90)
    
    # 2. Configuração com Trailingstop Lite-3.8 Estendido
    res_trailing = rodar_simulacao(df_completo, dt_inicio, modo_alvo="trailing_lite38", alavancagem=5.0)
    print("\n🔍 COMPARAÇÃO COM MODO TRAILING STOP ESTENDIDO (APEX DINAMICS):")
    print("-" * 90)
    print(f"• Saldo Final         : $ {res_trailing['capital_final']:,.2f} USDT ({cor_ret}{res_trailing['retorno_pct']:.2f}%)")
    print(f"• Total de Trades     : {res_trailing['total_trades']} | Winrate: {res_trailing['winrate']:.1f}% | PF: {res_trailing['profit_factor']:.2f}")
    print("=" * 90 + "\n")


if __name__ == "__main__":
    main()
