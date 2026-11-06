from backtests.run_news_action_15d_backtest import fetch_binance_futures_5m_15dias, gerar_cenarios_noticias_15d
from backtests.test_trailing_stop_variations import simular_configuracao_trailing

df = fetch_binance_futures_5m_15dias('BTCUSDT', 4320)
news_items = gerar_cenarios_noticias_15d(df, 'BTCUSDT')

configs = [
    ("1. Baseline (Dist. 1.0x ATR, Gatilho 1.5x ATR, TP Cap 8%)", 1.5, 1.0, 0.08, 5.0),
    ("2. Folgado (Dist. 2.0x ATR, Gatilho 2.0x ATR, TP Cap 12%)", 2.0, 2.0, 0.12, 8.0),
    ("3. Amplo / Runner (Dist. 2.5x ATR, Gatilho 2.0x ATR, TP Cap 15%)", 2.0, 2.5, 0.15, 10.0),
    ("4. Super Runner (Dist. 3.0x ATR, Gatilho 2.5x ATR, TP Cap 25%)", 2.5, 3.0, 0.25, 15.0),
    ("5. Extremo (Dist. 3.5x ATR, Gatilho 2.5x ATR, TP Cap 25%)", 2.5, 3.5, 0.25, 15.0),
]

print(f"{'Configuração':<40} | {'PnL Total':<12} | {'Retorno':<9} | {'Méd/Win':<11} | {'PF':<5} | {'Trade 6 (Super Rally)'}")
print("-" * 100)
for nome, trig, dist, max_tp, mult_tp in configs:
    res = simular_configuracao_trailing(
        nome_cenario=nome,
        df=df,
        news_items=news_items,
        atr_multiplicador_stop=2.5,
        atr_multiplicador_trailing=trig,
        atr_distancia_trailing=dist,
        min_take_profit_pct=0.035,
        max_take_profit_pct=max_tp,
        atr_multiplicador_take=mult_tp,
    )
    t6 = [t['pnl'] for t in res['detalhes_trades'] if t['trade_num'] == 6][0]
    pnl = res['pnl_liquido']
    ret = res['retorno_pct']
    m_win = res['lucro_medio_vencedor']
    pf = res['profit_factor']
    print(f"{nome:<40} | ${pnl:>+8.2f} USDT | {ret:>+6.2f}% | ${m_win:>+8.2f} | {pf:>4.2f} | ${t6:>+6.2f} USDT")
print("=" * 100)
