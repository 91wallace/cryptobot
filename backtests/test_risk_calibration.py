"""Script de Calibração Fina: Maximização de Lucro (>10%) com Assimetria de Risco Favorável."""

import sys
from pathlib import Path
import pandas as pd
from decimal import Decimal

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, Currency, CustomData, DataType, Money, Price, Quantity, Venue, AccountType, OmsType
)
from backtests.run_news_action_15d_backtest import criar_instrumento_perp, extrair_valor_float
from backtests.comparativo_30d_m5 import gerar_cenarios_noticias_30d
from strategies.news_action import NewsActionConfig, NewsActionStrategy

df = pd.read_csv(BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_30dias.csv")
news = gerar_cenarios_noticias_30d(df)

symbol = "BTCUSDT"
preco_medio = float(df["close"].mean())
instrument = criar_instrumento_perp(symbol, preco_medio)
bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

bars = []
for _, row in df.iterrows():
    ts_ns = int(row["open_time"]) * 1_000_000
    bars.append(
        Bar(
            bar_type=bar_type,
            open=Price.from_str(f"{row['open']:.2f}"),
            high=Price.from_str(f"{row['high']:.2f}"),
            low=Price.from_str(f"{row['low']:.2f}"),
            close=Price.from_str(f"{row['close']:.2f}"),
            volume=Quantity.from_str(f"{row['volume']:.3f}"),
            ts_event=ts_ns,
            ts_init=ts_ns,
        )
    )

custom_events = [CustomData(DataType("CryptoNewsEvent"), ev) for ev, _ in news]


def testar_configuracao(
    nome: str,
    risco_banca: float,
    atr_dist_trailing: float,
    atr_mult_stop: float,
    be_trig: float,
    be_lock: float,
):
    engine = BacktestEngine(config=BacktestEngineConfig(run_analysis=False))
    engine.add_venue(
        venue=Venue("BINANCE"),
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        starting_balances=[Money(1000.0, Currency.from_str("USDT"))],
        base_currency=Currency.from_str("USDT"),
        default_leverage=Decimal(5),
        fee_model=MakerTakerFeeModel(maker_rate=Decimal("0.0002"), taker_rate=Decimal("0.0004")),
    )
    engine.add_instrument(instrument)
    engine.add_data(bars + custom_events)

    cfg = NewsActionConfig(
        instrument_id=str(instrument.id),
        bar_type=str(bar_type),
        alavancagem=5,
        fracao_banca_por_posicao=0.50,
        modo_stop_take="ATR_DINAMICO",
        stop_loss_pct=0.025,
        take_profit_pct=0.200,
        atr_periodo=14,
        atr_multiplicador_stop=atr_mult_stop,
        atr_multiplicador_take=10.0,
        atr_multiplicador_trailing=1.5,
        atr_distancia_trailing=atr_dist_trailing,
        min_stop_loss_pct=0.012,
        max_stop_loss_pct=0.025,
        risco_maximo_banca_pct=risco_banca,
        breakeven_trigger_pct=be_trig,
        breakeven_lock_pct=be_lock,
        reversal_risk_threshold=0.85,
        reversal_risk_tightening_threshold=0.65,
    )
    strategy = NewsActionStrategy(cfg)
    engine.add_strategy(strategy)
    engine.run()

    pos = engine.generate_positions_report()
    pnls = [extrair_valor_float(r["realized_pnl"]) for _, r in pos.iterrows()]
    total_pnl = sum(pnls)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]

    med_win = sum(wins) / len(wins) if wins else 0.0
    med_loss = abs(sum(losses) / len(losses)) if losses else 0.0
    max_loss = min(losses) if losses else 0.0
    ratio_loss_to_win = (med_loss / med_win) if med_win > 0 else 0.0

    print(f"\n--- {nome} ---")
    print(f"PnL Total:        ${total_pnl:+.2f} USDT ({total_pnl/10.0:+.2f}%)")
    print(f"Taxa de Acerto:   {len(wins)}/{len(pnls)} ({len(wins)/len(pnls)*100:.1f}%)")
    print(f"Profit Factor:    {sum(wins)/abs(sum(losses)) if losses else 99:.2f}")
    print(f"Média Ganho:      ${med_win:+.2f} USDT")
    print(f"Média Perda:      ${-med_loss:.2f} USDT")
    print(f"Maior Perda:      ${max_loss:.2f} USDT")
    print(f"Assimetria:       1 Loss equivale a {ratio_loss_to_win:.2f} Wins")
    return total_pnl, ratio_loss_to_win


print("=" * 70)
print("TESTANDO CALIBRAÇÕES DE ALTO LUCRO (>10%) COM RISCO ASSIMÉTRICO:")
print("=" * 70)

# 1. Risco 2.5% + Trailing 2.0x ATR + Breakeven
testar_configuracao("Config A: Risco 2.5%, Trailing 2.0x ATR, BE +1.0%", 0.025, 2.0, 2.0, 0.010, 0.001)

# 2. Risco 2.5% + Trailing 1.8x ATR + Breakeven +0.8%
testar_configuracao("Config B: Risco 2.5%, Trailing 1.8x ATR, BE +0.8%", 0.025, 1.8, 1.8, 0.008, 0.001)

# 3. Risco 2.2% + Trailing 2.2x ATR + Breakeven +0.9%
testar_configuracao("Config C: Risco 2.2%, Trailing 2.2x ATR, BE +0.9%", 0.022, 2.2, 1.8, 0.009, 0.001)

# 4. Risco 2.8% + Trailing 2.0x ATR + Breakeven +0.8%
testar_configuracao("Config D: Risco 2.8%, Trailing 2.0x ATR, BE +0.8%", 0.028, 2.0, 1.8, 0.008, 0.001)
