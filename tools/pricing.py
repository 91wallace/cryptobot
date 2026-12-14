"""Option and derivative pricing powered by QuantLib."""

from __future__ import annotations

from typing import Any, Dict

import QuantLib as ql


def price_european_option(
    spot: float,
    strike: float,
    rate: float,
    volatility: float,
    days_to_maturity: int,
    option_type: str = "call",
) -> Dict[str, Any]:
    """Price a European option using Black-Scholes-Merton and return price + Greeks."""
    if spot <= 0 or strike <= 0 or volatility <= 0 or days_to_maturity <= 0:
        raise ValueError("spot, strike, volatility e days_to_maturity devem ser positivos.")

    opt_kind = option_type.strip().lower()
    if opt_kind == "call":
        ql_type = ql.Option.Call
    elif opt_kind == "put":
        ql_type = ql.Option.Put
    else:
        raise ValueError("option_type deve ser 'call' ou 'put'.")

    calendar = ql.NullCalendar()
    day_count = ql.Actual365Fixed()
    today = ql.Date.todaysDate()
    ql.Settings.instance().evaluationDate = today
    maturity = today + int(days_to_maturity)

    payoff = ql.PlainVanillaPayoff(ql_type, float(strike))
    exercise = ql.EuropeanExercise(maturity)
    option = ql.VanillaOption(payoff, exercise)

    spot_handle = ql.QuoteHandle(ql.SimpleQuote(float(spot)))
    rate_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, float(rate), day_count))
    div_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, 0.0, day_count))
    vol_ts = ql.BlackVolTermStructureHandle(
        ql.BlackConstantVol(today, calendar, float(volatility), day_count)
    )

    process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rate_ts, vol_ts)
    option.setPricingEngine(ql.AnalyticEuropeanEngine(process))

    return {
        "option_type": opt_kind,
        "spot": float(spot),
        "strike": float(strike),
        "rate": float(rate),
        "volatility": float(volatility),
        "days_to_maturity": int(days_to_maturity),
        "npv": round(float(option.NPV()), 6),
        "delta": round(float(option.delta()), 6),
        "gamma": round(float(option.gamma()), 6),
        "vega": round(float(option.vega()), 6),
        "theta": round(float(option.theta()), 6),
        "rho": round(float(option.rho()), 6),
    }
