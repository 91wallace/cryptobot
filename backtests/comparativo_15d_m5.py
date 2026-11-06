"""Relatório Oficial de Comparação de Backtests de 15 Dias em M5 no Bitcoin (BTCUSDT).

Compara a evolução dos 3 estágios da estratégia News Action:
1. Setup Inicial: Stop Fixo 1.5% e Take Profit 6.0% (Sizing Fixo)
2. Setup Anterior: Stop ATR Dinâmico com Trailing Simples 1.0x ATR (Sizing 50% margem / perda 4.0%)
3. Setup Atual Otimizado: Trailing Super Runner (3.0x ATR) + Risco Máximo Travado em 3.0% da Banca + Gatilho de Exaustão Neural Laya
"""
from __future__ import annotations

import os
import sys
import time
from decimal import Decimal
from typing import Any, Dict, List
import pandas as pd
import numpy as np

# Configuração de encoding stdout
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, CryptoPerpetual, Currency, CustomData, DataType,
    Money, OrderSide, Price, Quantity, TimeInForce, Venue, AccountType, OmsType
)
from nautilus_trader.trading import Strategy
from nautilus_trader.indicators import AverageTrueRange

from backtests.run_news_action_15d_backtest import (
    fetch_binance_futures_5m_15dias,
    criar_instrumento_perp,
    gerar_cenarios_noticias_15d,
    extrair_valor_float,
    extrair_timestamp_ms,
)
from strategies.news_action import CryptoNewsEvent, NewsActionConfig, NewsActionStrategy


def executar_cenario_comparativo(
    nome_cenario: str,
    df: pd.DataFrame,
    news_items: List[Any],
    modo_stop_take: str,
    stop_loss_pct: float,
    take_profit_pct: float,
    atr_multiplicador_stop: float,
    atr_multiplicador_take: float,
    atr_multiplicador_trailing: float,
    atr_distancia_trailing: float,
    max_stop_loss_pct: float,
    risco_maximo_banca_pct: float,
    reversal_risk_threshold: float,
    reversal_risk_tightening_threshold: float,
    fracao_banca: float = 0.50,
) -> Dict[str, Any]:
    """Executa um cenário no motor de eventos Nautilus Trader 2.0."""
    symbol = "BTCUSDT"
    saldo_inicial_usdt = 1000.0
    alavancagem = 5

    preco_medio = float(df["close"].mean())
    instrument = criar_instrumento_perp(symbol, preco_medio)
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

    bars: List[Bar] = []
    p_prec = instrument.price_precision
    s_prec = instrument.size_precision
    for _, row in df.iterrows():
        ts_ns = int(row["open_time"]) * 1_000_000
        bars.append(
            Bar(
                bar_type=bar_type,
                open=Price.from_str(f"{row['open']:.{p_prec}f}"),
                high=Price.from_str(f"{row['high']:.{p_prec}f}"),
                low=Price.from_str(f"{row['low']:.{p_prec}f}"),
                close=Price.from_str(f"{row['close']:.{p_prec}f}"),
                volume=Quantity.from_str(f"{row['volume']:.{s_prec}f}"),
                ts_event=ts_ns,
                ts_init=ts_ns,
            )
        )

    custom_events: List[CustomData] = []
    for ev, desc in news_items:
        cd = CustomData(DataType("CryptoNewsEvent"), ev)
        custom_events.append(cd)

    engine_cfg = BacktestEngineConfig(run_analysis=False)
    engine = BacktestEngine(config=engine_cfg)
    venue_binance = Venue("BINANCE")
    engine.add_venue(
        venue=venue_binance,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        starting_balances=[Money(saldo_inicial_usdt, Currency.from_str("USDT"))],
        base_currency=Currency.from_str("USDT"),
        default_leverage=Decimal(alavancagem),
        fee_model=MakerTakerFeeModel(
            maker_rate=Decimal("0.0002"),
            taker_rate=Decimal("0.0004"),
        ),
    )
    engine.add_instrument(instrument)
    engine.add_data(bars + custom_events)

    strat_cfg = NewsActionConfig(
        instrument_id=str(instrument.id),
        bar_type=str(bar_type),
        alavancagem=alavancagem,
        fracao_banca_por_posicao=fracao_banca,
        min_confidence_entry=0.75,
        min_confidence_exit=0.65,
        reversal_risk_threshold=reversal_risk_threshold,
        reversal_risk_tightening_threshold=reversal_risk_tightening_threshold,
        modo_stop_take=modo_stop_take,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        trailing_trigger_pct=0.015,
        trailing_distance_pct=0.010,
        atr_periodo=14,
        atr_multiplicador_stop=atr_multiplicador_stop,
        atr_multiplicador_take=atr_multiplicador_take,
        atr_multiplicador_trailing=atr_multiplicador_trailing,
        atr_distancia_trailing=atr_distancia_trailing,
        min_stop_loss_pct=0.015,
        max_stop_loss_pct=max_stop_loss_pct,
        risco_maximo_banca_pct=risco_maximo_banca_pct,
        min_take_profit_pct=0.030,
        max_take_profit_pct=take_profit_pct,
        cb_duracao_pausa_horas=6.0,
    )
    strategy = NewsActionStrategy(strat_cfg)
    engine.add_strategy(strategy)

    t0 = time.time()
    engine.run()
    elapsed = time.time() - t0

    pos_report = engine.generate_positions_report()
    fills_report = engine.generate_order_fills_report()

    pnl_total = 0.0
    lucros = []
    prejuizos = []
    trades_detalhes = []
    pnl_diario: Dict[int, float] = {d: 0.0 for d in range(1, 16)}

    start_ts_ms = int(df.iloc[0]["open_time"])
    dia_ms = 86_400_000

    if not pos_report.empty:
        for idx, row in pos_report.iterrows():
            val = extrair_valor_float(row.get("realized_pnl"))
            ret = float(row.get("realized_return", 0.0)) * 100.0
            pnl_total += val
            if val > 0:
                lucros.append(val)
            else:
                prejuizos.append(val)

            trades_detalhes.append({
                "trade_num": len(trades_detalhes) + 1,
                "direcao": str(row.get("entry")),
                "pnl_usdt": val,
                "retorno_trade_pct": ret,
            })

            ts_close = row.get("ts_closed")
            ts_close_ms = extrair_timestamp_ms(ts_close)
            if ts_close_ms > 0:
                dia_num = min(15, max(1, int((ts_close_ms - start_ts_ms) // dia_ms) + 1))
                pnl_diario[dia_num] = pnl_diario.get(dia_num, 0.0) + val

    total_trades = len(trades_detalhes)
    winners = len(lucros)
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    pf = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else (99.0 if lucros else 0.0)
    med_win = (sum(lucros) / len(lucros)) if lucros else 0.0
    maior_perda = min(prejuizos) if prejuizos else 0.0
    maior_ganho = max(lucros) if lucros else 0.0

    # Max Drawdown
    pico = saldo_inicial_usdt
    saldo_acum = saldo_inicial_usdt
    max_dd = 0.0
    for d in range(1, 16):
        saldo_acum += pnl_diario[d]
        if saldo_acum > pico:
            pico = saldo_acum
        dd = (pico - saldo_acum) / pico * 100.0
        if dd > max_dd:
            max_dd = dd

    total_taxas = 0.0
    comm_col = "commissions" if "commissions" in fills_report.columns else ("commission" if "commission" in fills_report.columns else None)
    if not fills_report.empty and comm_col:
        for v in fills_report[comm_col]:
            if isinstance(v, (list, tuple)):
                for it in v:
                    total_taxas += extrair_valor_float(it)
            else:
                total_taxas += extrair_valor_float(v)

    return {
        "nome": nome_cenario,
        "saldo_inicial": saldo_inicial_usdt,
        "saldo_final": saldo_inicial_usdt + pnl_total,
        "pnl_total": pnl_total,
        "retorno_pct": (pnl_total / saldo_inicial_usdt) * 100.0,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "profit_factor": pf,
        "med_win": med_win,
        "maior_perda": maior_perda,
        "maior_ganho": maior_ganho,
        "max_dd_pct": max_dd,
        "total_taxas": total_taxas,
        "pnl_diario": pnl_diario,
        "exits": getattr(strategy, "exit_counts", {}),
        "trades_detalhes": trades_detalhes,
        "elapsed": elapsed,
    }


def main():
    print("\n" + "=" * 92)
    print("🚀 RELATÓRIO OFICIAL DE BACKTEST 15 DIAS (M5) - BITCOIN (BTCUSDT)")
    print("   Comparativo de Evolução: Setup Inicial vs Setup Anterior vs Setup Atual Otimizado")
    print("   Motor: Nautilus Trader 2.0 (Cython/Rust) | Inteligência: Laya System 1")
    print("=" * 92)

    df = fetch_binance_futures_5m_15dias("BTCUSDT", target_candles=4320)
    news_items = gerar_cenarios_noticias_15d(df, "BTCUSDT")

    cenarios = [
        {
            "nome": "1. Setup Inicial (Stop 1.5% Fixo, TP 6%)",
            "modo_stop_take": "FIXO",
            "stop_loss_pct": 0.015,
            "take_profit_pct": 0.060,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 5.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.0,
            "max_stop_loss_pct": 0.035,
            "risco_maximo_banca_pct": 0.050,  # Sem trava de risco (sizing fixo 50% * 5x)
            "reversal_risk_threshold": 0.90,
            "reversal_risk_tightening_threshold": 0.70,
            "fracao_banca": 0.50,
        },
        {
            "nome": "2. Setup Anterior (ATR Dinâmico + Trailing 1.0x ATR)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.080,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 5.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.0,  # Trailing curto
            "max_stop_loss_pct": 0.035,
            "risco_maximo_banca_pct": 0.050,  # Sizing padrão de 50% margem
            "reversal_risk_threshold": 0.90,
            "reversal_risk_tightening_threshold": 0.70,
            "fracao_banca": 0.50,
        },
        {
            "nome": "3. Setup Atual Otimizado (Runner 3.0x ATR + Risco <=3% + Laya Tightening)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,  # TP Aberto 20%
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 3.0,  # Folga runner
            "max_stop_loss_pct": 0.030,     # Stop no preço travado em 3%
            "risco_maximo_banca_pct": 0.030, # Risco na banca travado em 3%
            "reversal_risk_threshold": 0.85, # Gatilho Laya Nível 2
            "reversal_risk_tightening_threshold": 0.65, # Gatilho Laya Nível 1
            "fracao_banca": 0.50,
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Executando simulação de eventos para: {c['nome']}...")
        res = executar_cenario_comparativo(
            nome_cenario=c["nome"],
            df=df,
            news_items=news_items,
            modo_stop_take=c["modo_stop_take"],
            stop_loss_pct=c["stop_loss_pct"],
            take_profit_pct=c["take_profit_pct"],
            atr_multiplicador_stop=c["atr_multiplicador_stop"],
            atr_multiplicador_take=c["atr_multiplicador_take"],
            atr_multiplicador_trailing=c["atr_multiplicador_trailing"],
            atr_distancia_trailing=c["atr_distancia_trailing"],
            max_stop_loss_pct=c["max_stop_loss_pct"],
            risco_maximo_banca_pct=c["risco_maximo_banca_pct"],
            reversal_risk_threshold=c["reversal_risk_threshold"],
            reversal_risk_tightening_threshold=c["reversal_risk_tightening_threshold"],
            fracao_banca=c["fracao_banca"],
        )
        resultados.append(res)
        print(f"   ✓ Concluído em {res['elapsed']:.3f}s | PnL: ${res['pnl_total']:+,.2f} USDT ({res['retorno_pct']:+.2f}%)")

    # TABELA PRINCIPAL DE COMPARAÇÃO
    print("\n" + "=" * 96)
    print("🏆 QUADRO COMPARATIVO CONSOLIDADO: EVOLUÇÃO DA ESTRATÉGIA NO BITCOIN (15 DIAS / M5)")
    print("=" * 96)
    fmt_head = f"{'Métrica':<32} | {'1. Setup Inicial':<18} | {'2. Setup Anterior':<18} | {'3. Setup Atual (Otimizado)':<20}"
    print(fmt_head)
    print("-" * 96)

    r1, r2, r3 = resultados[0], resultados[1], resultados[2]

    metrics = [
        ("PnL Líquido Total", f"${r1['pnl_total']:+8.2f} USDT", f"${r2['pnl_total']:+8.2f} USDT", f"${r3['pnl_total']:+8.2f} USDT"),
        ("Rentabilidade (%)", f"{r1['retorno_pct']:+7.2f} %", f"{r2['retorno_pct']:+7.2f} %", f"{r3['retorno_pct']:+7.2f} %"),
        ("Taxa de Acerto (Win Rate)", f"{r1['win_rate']:6.1f} %", f"{r2['win_rate']:6.1f} %", f"{r3['win_rate']:6.1f} %"),
        ("Profit Factor", f"{r1['profit_factor']:6.2f}", f"{r2['profit_factor']:6.2f}", f"{r3['profit_factor']:6.2f}"),
        ("Max Drawdown", f"{r1['max_dd_pct']:6.2f} %", f"{r2['max_dd_pct']:6.2f} %", f"{r3['max_dd_pct']:6.2f} %"),
        ("Maior Perda em 1 Trade", f"${r1['maior_perda']:+8.2f} USDT", f"${r2['maior_perda']:+8.2f} USDT", f"${r3['maior_perda']:+8.2f} USDT"),
        ("Média por Trade Vencedor", f"${r1['med_win']:+8.2f} USDT", f"${r2['med_win']:+8.2f} USDT", f"${r3['med_win']:+8.2f} USDT"),
        ("Maior Trade Vencedor", f"${r1['maior_ganho']:+8.2f} USDT", f"${r2['maior_ganho']:+8.2f} USDT", f"${r3['maior_ganho']:+8.2f} USDT"),
        ("Total de Operações", f"{r1['total_trades']} trades", f"{r2['total_trades']} trades", f"{r3['total_trades']} trades"),
        ("Total de Taxas Pagas", f"${r1['total_taxas']:6.2f} USDT", f"${r2['total_taxas']:6.2f} USDT", f"${r3['total_taxas']:6.2f} USDT"),
    ]

    for label, v1, v2, v3 in metrics:
        print(f"{label:<32} | {v1:<18} | {v2:<18} | {v3:<20}")
    print("=" * 96)

    # TABELA TRADE A TRADE
    print("\n🔍 COMPARAÇÃO TRADE A TRADE (RESULTADO LÍQUIDO POR OPERAÇÃO):")
    print("-" * 88)
    print(f"{'Operação':<10} | {'Direção':<8} | {'1. Inicial':<18} | {'2. Anterior':<18} | {'3. Atual Otimizado':<20}")
    print("-" * 88)
    for i in range(len(r3["trades_detalhes"])):
        t1_val = r1["trades_detalhes"][i]["pnl_usdt"] if i < len(r1["trades_detalhes"]) else 0.0
        t2_val = r2["trades_detalhes"][i]["pnl_usdt"] if i < len(r2["trades_detalhes"]) else 0.0
        t3_val = r3["trades_detalhes"][i]["pnl_usdt"]
        dir_t = r3["trades_detalhes"][i]["direcao"]
        print(f"Trade #{i+1:<5} | {dir_t:<8} | ${t1_val:>+8.2f} USDT     | ${t2_val:>+8.2f} USDT     | ${t3_val:>+8.2f} USDT")
    print("-" * 88)

    # PnL DIA A DIA
    print("\n📅 PnL DIA A DIA (15 DIAS):")
    print("-" * 88)
    print(f"{'Dia':<8} | {'1. Inicial (USDT)':<20} | {'2. Anterior (USDT)':<20} | {'3. Atual Otimizado (USDT)':<24}")
    print("-" * 88)
    for d in range(1, 16):
        d1 = r1["pnl_diario"][d]
        d2 = r2["pnl_diario"][d]
        d3 = r3["pnl_diario"][d]
        print(f"Dia {d:<4} | ${d1:>+10.2f} USDT      | ${d2:>+10.2f} USDT      | ${d3:>+10.2f} USDT")
    print("=" * 88)


if __name__ == "__main__":
    main()
