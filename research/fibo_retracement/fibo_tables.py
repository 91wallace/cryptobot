"""Small CSV/Markdown table writer used by the study reports."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

import pandas as pd


def _fmt(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return f"{value:.6g}"
    if isinstance(value, (int,)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def df_to_markdown(df: pd.DataFrame, title: Optional[str] = None) -> str:
    lines = []
    if title:
        lines.append(f"## {title}")
        lines.append("")
    if df is None or len(df) == 0:
        lines.append("_(empty)_")
        return "\n".join(lines)
    cols = list(df.columns)
    lines.append("| " + " | ".join(str(c) for c in cols) + " |")
    lines.append("|" + "|".join("---" for _ in cols) + "|")
    for _, row in df.iterrows():
        lines.append("| " + " | ".join(_fmt(row[c]) for c in cols) + " |")
    return "\n".join(lines)


def write_table(df: pd.DataFrame, out_dir: Path, name: str, title: Optional[str] = None) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / f"{name}.csv", index=False)
    (out_dir / f"{name}.md").write_text(df_to_markdown(df, title=title or name) + "\n", encoding="utf-8")
