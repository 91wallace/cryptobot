"""Portfolio optimization and risk allocation powered by Riskfolio-Lib."""

from __future__ import annotations

from typing import Dict

import pandas as pd
import riskfolio as rp


def optimize_portfolio(
    returns_df: pd.DataFrame,
    model: str = "HRP",
    rm: str = "MV",
) -> Dict[str, float]:
    """Optimize portfolio weights using Riskfolio-Lib (HRP or Classic Mean-Risk)."""
    if returns_df.empty or returns_df.shape[1] < 2:
        raise ValueError("Necessario DataFrame de retornos com pelo menos 2 ativos.")

    clean = returns_df.dropna()
    if len(clean) < 10:
        raise ValueError("Necessario pelo menos 10 observacoes de retorno por ativo.")

    model_upper = model.upper()
    if model_upper == "HRP":
        port = rp.HCPortfolio(returns=clean)
        weights = port.optimization(
            model="HRP",
            codependence="pearson",
            rm=rm,
            rf=0.0,
            linkage="single",
            max_k=10,
            leaf_order=True,
        )
    elif model_upper == "CLASSIC":
        port = rp.Portfolio(returns=clean)
        port.assets_stats(method_mu="hist", method_cov="hist")
        weights = port.optimization(
            model="Classic",
            rm=rm,
            obj="Sharpe",
            rf=0.0,
            l=0,
            hist=True,
        )
    else:
        raise ValueError(f"Modelo invalido '{model}'. Use 'HRP' ou 'Classic'.")

    if weights is None or weights.empty:
        raise RuntimeError("Riskfolio-Lib nao convergiu para pesos validos.")

    series = weights["weights"] if "weights" in weights.columns else weights.iloc[:, 0]
    total = float(series.sum())
    if total > 0:
        series = series / total

    return {str(asset): round(float(w), 6) for asset, w in series.items()}
