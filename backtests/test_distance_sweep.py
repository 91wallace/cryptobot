"""Diagnóstico Detalhado de Excursão Máxima Favitável (MFE) e Saídas por Trade no BTC."""
import sys
import pandas as pd
from backtests.run_news_action_15d_backtest import fetch_binance_futures_5m_15dias, gerar_cenarios_noticias_15d
from backtests.test_trailing_stop_variations import simular_configuracao_trailing

df = fetch_binance_futures_5m_15dias("BTCUSDT", 4320)
news_items = gerar_cenarios_noticias_15d(df, "BTCUSDT")

distancias = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
resultados = []

for d in distancias:
    res = simular_configuracao_trailing(
        nome_cenario=f"Distância {d:.1f}x ATR",
        df=df,
        news_items=news_items,
        atr_multiplicador_stop=2.5,
        atr_multiplicador_trailing=2.0,
        atr_distancia_trailing=d,
        min_take_profit_pct=0.040,
        max_take_profit_pct=0.250,
        atr_multiplicador_take=12.0,
    )
    resultados.append(res)
    trades_str = ", ".join([f"T{t['trade_num']}: ${t['pnl']:+.1f}" for t in res["detalhes_trades"]])
    print(f"Distância {d:.1f}x ATR | PnL: ${res['pnl_liquido']:+,.2f} ({res['retorno_pct']:+.2f}%) | Méd/Win: ${res['lucro_medio_vencedor']:+.2f} | PF: {res['profit_factor']:.2f} | {trades_str}")
