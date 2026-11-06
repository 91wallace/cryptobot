"""Teste e Calibração de Variações do Trailing Stop para Carregar Operações no BTC.

Objetivo:
  Comparar diferentes configurações de Trailing Stop Dinâmico (gatilhos, distâncias ATR e TP)
  para responder ao pedido do usuário: 'carregar operação o máximo possível podendo aumentar o lucro por operação'.
"""
from __future__ import annotations

import os
import sys
import time
from decimal import Decimal
from typing import Any, Dict, List
import pandas as pd
import numpy as np

# Imports Nautilus Trader 2.0
from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar,
    BarType,
    CryptoPerpetual,
    Currency,
    CustomData,
    DataType,
    InstrumentId,
    Money,
    OrderSide,
    Price,
    Quantity,
    Symbol,
    TimeInForce,
    Venue,
    AccountType,
    OmsType,
)

from backtests.run_news_action_15d_backtest import (
    fetch_binance_futures_5m_15dias,
    criar_instrumento_perp,
    gerar_cenarios_noticias_15d,
    extrair_valor_float,
)
from strategies.news_action import (
    CryptoNewsEvent,
    NewsActionConfig,
    NewsActionStrategy,
)


def simular_configuracao_trailing(
    nome_cenario: str,
    df: pd.DataFrame,
    news_items: List[Any],
    atr_multiplicador_stop: float = 2.5,
    atr_multiplicador_trailing: float = 1.5,
    atr_distancia_trailing: float = 1.0,
    min_distancia_trailing_pct: float = 0.005,
    min_take_profit_pct: float = 0.030,
    max_take_profit_pct: float = 0.080,
    atr_multiplicador_take: float = 5.0,
) -> Dict[str, Any]:
    """Executa simulação de um cenário de trailing stop no Nautilus Trader."""
    symbol = "BTCUSDT"
    saldo_inicial_usdt = 1000.0
    alavancagem = 5
    fracao_banca = 0.50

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
        reversal_risk_threshold=0.90,
        modo_stop_take="ATR_DINAMICO",
        atr_periodo=14,
        atr_multiplicador_stop=atr_multiplicador_stop,
        atr_multiplicador_take=atr_multiplicador_take,
        atr_multiplicador_trailing=atr_multiplicador_trailing,
        atr_distancia_trailing=atr_distancia_trailing,
        min_stop_loss_pct=0.015,
        max_stop_loss_pct=0.035,
        min_take_profit_pct=min_take_profit_pct,
        max_take_profit_pct=max_take_profit_pct,
        cb_duracao_pausa_horas=6.0,
    )
    strategy = NewsActionStrategy(strat_cfg)
    engine.add_strategy(strategy)

    t0 = time.time()
    engine.run()
    elapsed = time.time() - t0

    pos_report = engine.generate_positions_report()
    pnl_total = 0.0
    lucros = []
    prejuizos = []
    detalhes_trades = []

    if not pos_report.empty:
        for idx, row in pos_report.iterrows():
            realized = row.get("realized_pnl")
            pnl_val = extrair_valor_float(realized)
            pnl_total += pnl_val
            if pnl_val > 0:
                lucros.append(pnl_val)
            else:
                prejuizos.append(pnl_val)
            detalhes_trades.append({
                "trade_num": len(detalhes_trades) + 1,
                "pnl": pnl_val,
            })

    total_trades = len(detalhes_trades)
    winners = len(lucros)
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    lucro_medio_por_trade = (pnl_total / total_trades) if total_trades > 0 else 0.0
    lucro_medio_vencedores = (sum(lucros) / len(lucros)) if lucros else 0.0
    profit_factor = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else (99.0 if lucros else 0.0)

    return {
        "cenario": nome_cenario,
        "pnl_liquido": pnl_total,
        "retorno_pct": (pnl_total / saldo_inicial_usdt) * 100.0,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "lucro_medio_trade": lucro_medio_por_trade,
        "lucro_medio_vencedor": lucro_medio_vencedores,
        "profit_factor": profit_factor,
        "exit_counts": getattr(strategy, "exit_counts", {}),
        "detalhes_trades": detalhes_trades,
        "elapsed": elapsed,
    }


def main():
    print("=" * 85)
    print("🔬 EXPERIMENTO: OTIMIZAÇÃO DO TRAILING STOP PARA CARREGAR OPERAÇÕES NO BTC (15 DIAS)")
    print("=" * 85)

    df = fetch_binance_futures_5m_15dias("BTCUSDT", target_candles=4320)
    news_items = gerar_cenarios_noticias_15d(df, "BTCUSDT")

    cenarios = [
        {
            "nome": "Cenário 0: Baseline Atual (Distância 1.0x ATR, Gatilho 1.5x ATR, Max TP 8%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.0,
            "min_take_profit_pct": 0.030,
            "max_take_profit_pct": 0.080,
            "atr_multiplicador_take": 5.0,
        },
        {
            "nome": "Cenário 1: Trailing Moderado (Distância 1.5x ATR, Gatilho 1.5x ATR, Max TP 10%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.5,
            "min_take_profit_pct": 0.030,
            "max_take_profit_pct": 0.100,
            "atr_multiplicador_take": 6.0,
        },
        {
            "nome": "Cenário 2: Trailing Folgado (Distância 2.0x ATR, Gatilho 2.0x ATR, Max TP 12%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 2.0,
            "min_take_profit_pct": 0.040,
            "max_take_profit_pct": 0.120,
            "atr_multiplicador_take": 8.0,
        },
        {
            "nome": "Cenário 3: Trailing Amplo / Runner (Distância 2.5x ATR, Gatilho 2.0x ATR, Max TP 15%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 2.5,
            "min_take_profit_pct": 0.040,
            "max_take_profit_pct": 0.150,
            "atr_multiplicador_take": 10.0,
        },
        {
            "nome": "Cenário 4: Super Runner / TP Aberto (Distância 3.0x ATR, Gatilho 2.5x ATR, Max TP 25%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 2.5,
            "atr_distancia_trailing": 3.0,
            "min_take_profit_pct": 0.050,
            "max_take_profit_pct": 0.250,
            "atr_multiplicador_take": 15.0,
        },
        {
            "nome": "Cenário 5: Trailing Equilibrado (Distância 1.8x ATR, Gatilho 1.8x ATR, Max TP 12%)",
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_trailing": 1.8,
            "atr_distancia_trailing": 1.8,
            "min_take_profit_pct": 0.035,
            "max_take_profit_pct": 0.120,
            "atr_multiplicador_take": 7.0,
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Testando: {c['nome']}...")
        res = simular_configuracao_trailing(
            nome_cenario=c["nome"],
            df=df,
            news_items=news_items,
            atr_multiplicador_stop=c["atr_multiplicador_stop"],
            atr_multiplicador_trailing=c["atr_multiplicador_trailing"],
            atr_distancia_trailing=c["atr_distancia_trailing"],
            min_take_profit_pct=c["min_take_profit_pct"],
            max_take_profit_pct=c["max_take_profit_pct"],
            atr_multiplicador_take=c["atr_multiplicador_take"],
        )
        resultados.append(res)
        print(f"   => PnL Líquido: ${res['pnl_liquido']:+,.2f} USDT ({res['retorno_pct']:+.2f}%) | "
              f"WinRate: {res['win_rate']:.1f}% | Lucro Médio/Trade: ${res['lucro_medio_trade']:+.2f} USDT | "
              f"Profit Factor: {res['profit_factor']:.2f}")

    print("\n" + "=" * 95)
    print("📊 QUADRO COMPARATIVO: IMPACTO DO TRAILING STOP NO LUCRO POR OPERAÇÃO (BTC)")
    print("=" * 95)
    header = f"{'Cenário':<38} | {'PnL (USDT)':<12} | {'Retorno':<9} | {'WinRate':<8} | {'Méd/Trade':<10} | {'Méd/Win':<10} | {'PF':<5}"
    print(header)
    print("-" * 95)
    for r in resultados:
        nome_curto = r["cenario"].split(":")[0] + ":" + r["cenario"].split(":")[1].split("(")[0]
        line = (
            f"{nome_curto:<38} | "
            f"{r['pnl_liquido']:+10.2f} $ | "
            f"{r['retorno_pct']:+7.2f}% | "
            f"{r['win_rate']:6.1f}%  | "
            f"{r['lucro_medio_trade']:+8.2f} $ | "
            f"{r['lucro_medio_vencedor']:+8.2f} $ | "
            f"{r['profit_factor']:4.2f}"
        )
        print(line)
    print("=" * 95)

    # Detalhamento trade a trade para os melhores cenários
    print("\n🔍 DETALHE TRADE A TRADE DOS TRADES VENCEDORES:")
    for r in resultados:
        trades_str = ", ".join([f"T{t['trade_num']}: ${t['pnl']:+.1f}" for t in r["detalhes_trades"]])
        print(f"• {r['cenario'].split(':')[0]}: {trades_str}")


if __name__ == "__main__":
    main()
