# Fibonacci retracement study - output conventions

* `E_bruta` uses ideal exit prices (target, stop, or the gapped open at the stop),
  before fees, slippage and funding.
* `E_liquida = E_bruta - (taxas_R + slippage_R + funding_R)` holds trade by trade.
* `E_oportunidade = sum(R_liquida) / n_sinais_validos`, where `n_sinais_validos`
  is the number of swings that passed every validity rule of Section 3.2 for the
  pair/timeframe (unfilled signals count as 0R).
* `p_bruto` is the one-sided weekly-block bootstrap p-value for `H0: E <= 0`
  (`(1 + #{E* <= 0}) / (B + 1)`); `p_adj` is Holm-Bonferroni over the primary
  family of 12 (3 Fibonacci levels x 2 targets x 2 timeframes).
* Weeks are calendar weeks (Monday 00:00 UTC). Empty and partial weeks are
  included and the same week draws are shared by every variant.
* `retorno_%`, `max_dd_%`, `Sharpe` and `Calmar` use the fixed 10,000 USDT base
  (no compounding). Sharpe is daily and annualised by sqrt(365).
* Trades still open at the end of the history are excluded from the metrics and
  counted as `n_open_end`.
* Liquidation loss follows the spec's simplified model: initial margin +
  liquidation fee (+ funding accrued until the liquidation bar).
