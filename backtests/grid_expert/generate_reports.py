"""Generate PNG charts and Markdown documentation/reports from JSON experiment results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
RESULTS_DIR = Path(__file__).resolve().parent / "results"
REPORTS_DIR = Path(__file__).resolve().parent / "reports"
DOCS_DIR = ROOT_DIR / "docs" / "grid-expert"


def _load(name: str) -> Dict[str, Any]:
    return json.loads((RESULTS_DIR / name).read_text(encoding="utf-8"))


def generate_charts(p3: Dict[str, Any], p49: Dict[str, Any]) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    curves = p3["daily_curves_24m"]

    # 1. Equity Curves 24m
    plt.figure(figsize=(12, 5))
    for label in ["1. Grid Expert Original", "4. EMA 200 (1h)", "5. EMA 50 (4h)", "7. EMA 200 (4h)"]:
        if label in curves:
            s = pd.Series(curves[label])
            s.index = pd.to_datetime(s.index)
            plt.plot(s.index, s.values, label=label)
    plt.title("Equity Curve 24 Meses — SOL/USDT:USDT (100 USDT @ 3x)")
    plt.ylabel("Equity (USDT)")
    plt.legend()
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(REPORTS_DIR / "equity_curves_24m.png", dpi=150)
    plt.close()

    # 2. Quarterly Returns
    q_labels = [q["quarter"] + f"\n({q['regime']})" for q in p3["quarterly"]]
    r_orig = [q["results"]["1. Grid Expert Original"]["net_return_pct"] for q in p3["quarterly"]]
    r_ema200 = [q["results"]["7. EMA 200 (4h)"]["net_return_pct"] for q in p3["quarterly"]]
    x = range(len(q_labels))
    plt.figure(figsize=(12, 5))
    plt.bar([i - 0.18 for i in x], r_orig, width=0.36, label="Original")
    plt.bar([i + 0.18 for i in x], r_ema200, width=0.36, label="EMA 200 (4h)")
    plt.axhline(0, color="black", linewidth=0.8)
    plt.xticks(list(x), q_labels)
    plt.ylabel("Retorno Trimestral (%)")
    plt.title("Retorno por Trimestre (Q1-Q8) e Regime")
    plt.legend()
    plt.grid(alpha=0.3, axis="y")
    plt.tight_layout()
    plt.savefig(REPORTS_DIR / "quarterly_returns.png", dpi=150)
    plt.close()

    # 3. Leverage & Stress
    levs = p49["phase_7_leverage_experiments"]
    plt.figure(figsize=(10, 4))
    plt.bar([r["scenario"] for r in levs], [r["net_return_pct"] for r in levs], color="steelblue")
    plt.title("Sensibilidade a Alavancagem (Dev+Val 18m)")
    plt.ylabel("Retorno Liquido (%)")
    plt.grid(alpha=0.3, axis="y")
    plt.tight_layout()
    plt.savefig(REPORTS_DIR / "stress_leverage.png", dpi=150)
    plt.close()


def generate_docs(p1: Dict, p2: Dict, p3: Dict, p49: Dict, ds24: Dict) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    (DOCS_DIR / "strategy.md").write_text(
        "# Grid Expert — Especificação da Estratégia\n\n"
        "- **Implementação:** `tools/grid_expert.py` + motor v2.0 `backtests/grid_expert/engine.py`.\n"
        "- **Seletor Direcional:** `compute_ema_direction_series` (EMA 1h/4h, distância >= 0.30%, inclinação >= 0.05% em 3 velas, confirmação 2 velas fechadas).\n"
        "- **Grade:** Faixa `4x ATR(14)`, passo `0.6x ATR(14)` (mínimo econômico ajustado por taxas), até 20 níveis, `3x` alavancagem.\n"
        "- **Transição:** Drenagem controlada sem novas entradas até zerar slots ou atingir stop.\n",
        encoding="utf-8",
    )

    (DOCS_DIR / "validation-methodology.md").write_text(
        "# Metodologia de Validação (v2.0)\n\n"
        "- **Zero Look-Ahead:** Alinhamento por horário de fechamento da vela HTF (`merge_asof(..., direction='backward')`).\n"
        "- **Execução Conservadora:** Bloqueio de entrada+saída na mesma vela de 15m, penetração estrita (`<` / `>`), quantização por `contractSize` (`0.1` SOL), liquidação por margem de manutenção (`0.5%`).\n"
        "- **Funding & Custos:** Funding histórico real de 8h (`binanceusdm`), Maker `0.02%`, Taker `0.06%`, Slippage `0.01%`.\n"
        "- **Walk-Forward:** 24 meses divididos em 8 trimestres (`Dev: Q1-Q4`, `Val: Q5-Q6`, `Teste Final Intocado: Q7-Q8`).\n"
        "- **Métricas:** Sharpe/Sortino/Calmar anualizados em 365 dias/ano (`rf=0.0`), drawdown mark-to-market.\n",
        encoding="utf-8",
    )

    lines = ["# Log de Experimentos — Grid Expert (Fases 1 a 9)\n"]
    lines.append("## Fase 1 — Sensibilidade Intrabar (60d KuCoin, EMA 200 4h)\n")
    for r in p1["intrabar_sensitivity_ema200_4h"]:
        lines.append(f"- `{r['scenario']}`: Ret `{r['net_return_pct']:+.2f}%` | DD `{r['max_drawdown_pct']:.2f}%` | Ciclos `{r['cycles_total']}` | Funding `{r['net_funding_usdt']:+.2f}`")

    lines.append("\n## Fase 2 — Benchmarks 60d (`B01`–`B08`)\n")
    for r in p2["benchmarks_60d"]:
        lines.append(f"- `{r['scenario']}`: Ret `{r['net_return_pct']:+.2f}%` | DD `{r['max_drawdown_pct']:.2f}%` | Sharpe `{r['sharpe']}` | AvgNotional `{r['avg_notional_usdt']}`")

    lines.append("\n## Fase 3 — Contínuo 24 Meses (`SOL/USDT:USDT`)\n")
    for r in p3["continuous_24m"]:
        lines.append(f"- `{r['scenario']}`: Ret `{r['net_return_pct']:+.2f}%` | DD `{r['max_drawdown_pct']:.2f}%` | Sharpe `{r['sharpe']}` | Stops `{r['hard_stops']}`")

    lines.append("\n## Fase 9 — Teste Final Intocado (`Q7-Q8`)\n")
    for r in p49["phase_9_untouched_oos_q7_q8"]:
        lines.append(f"- `{r['scenario']}`: Ret `{r['net_return_pct']:+.2f}%` | DD `{r['max_drawdown_pct']:.2f}%` | Sharpe `{r['sharpe']}`")

    (DOCS_DIR / "experiment-log.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    best_24m = max(p3["continuous_24m"], key=lambda x: (x["sharpe"], x["net_return_pct"]))
    (DOCS_DIR / "current-status.md").write_text(
        "# Estado Atual — Grid Expert\n\n"
        f"- **Melhor Candidata Contínua (24m):** `{best_24m['scenario']}` | Retorno `{best_24m['net_return_pct']:+.2f}%` | Max DD `{best_24m['max_drawdown_pct']:.2f}%` | Sharpe `{best_24m['sharpe']}`.\n"
        f"- **Dataset 24m:** `{ds24['eval_start_utc']}` -> `{p3['continuous_24m'][0]['end_utc']}`.\n"
        "- **Fases Concluídas:** 1 a 10 (infraestrutura de paper trading pronta em `tools/grid_paper_runner.py`).\n",
        encoding="utf-8",
    )


def main() -> None:
    p1 = _load("phase_1.json")
    p2 = _load("phase_2.json")
    p3 = _load("phase_3.json")
    p49 = _load("phases_4_to_9.json")
    ds24 = _load("dataset_24m_integrity.json")
    generate_charts(p3, p49)
    generate_docs(p1, p2, p3, p49, ds24)
    print("Graficos e documentacao gerados em backtests/grid_expert/reports/ e docs/grid-expert/.")


if __name__ == "__main__":
    main()
