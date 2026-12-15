"""Pesquisa H1 do Apex Dinamics: funil, ablação, walk-forward e M5 vs H1.

NÃO altera engine.py. Usa run_apex_backtest como baseline reproduzível e captura
a lista de trades via wrapper de _compute_stats (o engine não a expõe).

Política de dados: candles brutos ficam só em memória. O cache CSV criado pelo
datasets.py é apagado ao final, exceto com --keep-raw. Só o relatório consolidado
(JSON + MD) é gravado em results/h1_research_<stamp>/.

Uso:
  python backtests/apex_dinamics/h1_research.py all --days 730
  python backtests/apex_dinamics/h1_research.py funnel --days 730
  python backtests/apex_dinamics/h1_research.py ablation --days 730
  python backtests/apex_dinamics/h1_research.py walkforward --days 730
  python backtests/apex_dinamics/h1_research.py compare --days 180   # M5 vs H1
  python backtests/apex_dinamics/h1_research.py all --synthetic      # só testa o pipeline
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
for _p in (ROOT, ROOT / "strategies", ROOT / "core", HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import engine as E  # noqa: E402
from engine import ApexConfig, run_apex_backtest  # noqa: E402

RESULTS = HERE / "results"
KEEP = ("net_return_pct", "sharpe", "sortino", "calmar", "profit_factor", "max_drawdown_pct",
        "trades_total", "win_rate_pct", "expectancy_r", "payoff", "fees_total_usdt",
        "funding_net_usdt", "slippage_total_usdt", "avg_mae_pct", "avg_mfe_pct",
        "avg_exposure_pct", "time_in_market_pct", "maker_entry_ratio_pct", "max_effective_leverage")

# ---------------------------------------------------------------- captura de trades
_CAPTURE: dict = {}
_orig_stats = E._compute_stats


def _wrapped_stats(equity_curve, trades, *a, **k):
    _CAPTURE["trades"] = list(trades)
    return _orig_stats(equity_curve, trades, *a, **k)


E._compute_stats = _wrapped_stats


def run_cfg(df: pd.DataFrame, cfg: ApexConfig, funding=None) -> dict:
    if len(df) < 300:
        return {"status": "insufficient_bars", "bars": len(df), "trades_total": 0, "r": []}
    _CAPTURE.clear()
    res = run_apex_backtest(df, cfg, funding or None)
    trades = _CAPTURE.get("trades", [])
    out = {k: res.get(k) for k in KEEP}
    out["counters"] = res.get("counters", {})
    out["r"] = [float(t["r_mult"]) for t in trades]
    out["entry_bars"] = [t.get("bars_held") for t in trades]
    out["avg_bars_held"] = float(np.mean([t["bars_held"] for t in trades])) if trades else None
    out["reasons"] = dict(Counter(t["reason"] for t in trades))
    return out


# ---------------------------------------------------------------- estatística
def boot_ci(x, n=5000, seed=7):
    x = np.asarray(x, dtype=float)
    if len(x) < 3:
        return {"n": int(len(x)), "mean": float(x.mean()) if len(x) else None, "lo": None, "hi": None, "p_gt0": None}
    rng = np.random.default_rng(seed)
    m = rng.choice(x, (n, len(x)), replace=True).mean(1)
    return {"n": int(len(x)), "mean": float(x.mean()), "lo": float(np.percentile(m, 2.5)),
            "hi": float(np.percentile(m, 97.5)), "p_gt0": float((m <= 0).mean())}


def holm(pvals: dict) -> dict:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m, out, run = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        run = max(run, min(1.0, (m - i) * p))
        out[k] = run
    return out


def required_n(delta_r: float, sd_r: float, z_a=1.645, z_b=0.84) -> int:
    return int(math.ceil(((z_a + z_b) * sd_r / max(delta_r, 1e-9)) ** 2))


def pf(r):
    r = np.asarray(r)
    g, l = r[r > 0].sum(), -r[r < 0].sum()
    return float(g / l) if l > 0 else None


# ---------------------------------------------------------------- dados
def synthetic(days: int, tf_min: int, seed=1) -> pd.DataFrame:
    n = days * 1440 // tf_min
    rng = np.random.default_rng(seed)
    ret = rng.normal(0, 0.0035 * math.sqrt(tf_min / 60), n)
    c = 100 * np.exp(np.cumsum(ret))
    o = np.r_[c[0], c[:-1]]
    sp = np.abs(rng.normal(0, 0.002 * math.sqrt(tf_min / 60), n))
    ts = pd.date_range("2025-01-01", periods=n, freq=f"{tf_min}min", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": o, "high": np.maximum(o, c) * (1 + sp),
                         "low": np.minimum(o, c) * (1 - sp), "close": c, "volume": rng.uniform(1e3, 5e3, n)})


def load(args, tf: str):
    tf_min = {"5m": 5, "15m": 15, "1h": 60}[tf]
    if args.synthetic:
        return synthetic(args.days, tf_min), None
    from datasets import fetch_asset_ohlcv_and_funding, APEX_DATASETS_DIR
    df, funding, _ = fetch_asset_ohlcv_and_funding(args.symbol, timeframe=tf, days=args.days, exchange_id=args.exchange)
    df = df.reset_index(drop=True).drop_duplicates("timestamp").sort_values("timestamp")
    df = df[df["timestamp"] < pd.Timestamp.now(tz="UTC").floor(f"{tf_min}min")].reset_index(drop=True)
    return df, funding


def cleanup(args):
    if args.synthetic or args.keep_raw:
        return
    from datasets import APEX_DATASETS_DIR
    for p in APEX_DATASETS_DIR.glob("*.csv"):
        p.unlink()


def base_cfg(args, tf: str) -> ApexConfig:
    from backtest_apex_m15_30d import build_config, load_env
    env_path = Path(args.env_file) if args.env_file else ROOT / ".env"
    if not env_path.exists():
        env_path = ROOT / ".env.example"
    return build_config(load_env(env_path), bars_per_day={"5m": 288, "15m": 96, "1h": 24}[tf])


def fslice(funding, a, b):
    return {k: v for k, v in (funding or {}).items() if a <= k < b}


def market_contract_spec(symbol: str, exchange_id: str) -> dict:
    """Real contract size / lot minimums from the exchange, so other assets are
    not rejected as infeasible lots."""
    import ccxt
    ex = getattr(ccxt, exchange_id)({"enableRateLimit": True, "timeout": 30000})
    market = ex.load_markets()[symbol]
    limits = market.get("limits") or {}
    spec = {}
    if market.get("contractSize"):
        spec["contract_size"] = float(market["contractSize"])
    if (limits.get("amount") or {}).get("min"):
        spec["min_contracts"] = float(limits["amount"]["min"])
    if (limits.get("cost") or {}).get("min"):
        spec["min_order_notional_usdt"] = float(limits["cost"]["min"])
    return spec


# ---------------------------------------------------------------- ETAPA 2: funil independente
def causal_events(df: pd.DataFrame, cfg: ApexConfig) -> pd.DataFrame:
    """Para cada barra, avalia CADA filtro de forma independente (sem curto-circuito),
    usando apenas pivôs confirmados (ocorrência <= t - j). Gera 1 linha por barra."""
    j = cfg.janela_pivo
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    n = len(df)
    is_top, is_bot, _ = E._precompute_causal_fractals(h, l, j)
    tops, bots = np.where(is_top)[0], np.where(is_bot)[0]
    t_idx = np.arange(n)
    kt, kb = np.searchsorted(tops, t_idx - j, side="right"), np.searchsorted(bots, t_idx - j, side="right")
    have2 = (kt >= 2) & (kb >= 2)
    topo = np.where(kt >= 1, h[tops[np.maximum(kt - 1, 0)]] if len(tops) else np.nan, np.nan)
    fundo = np.where(kb >= 1, l[bots[np.maximum(kb - 1, 0)]] if len(bots) else np.nan, np.nan)
    t_prev = np.where(have2, h[tops[np.maximum(kt - 2, 0)]] if len(tops) else np.nan, np.nan)
    b_prev = np.where(have2, l[bots[np.maximum(kb - 2, 0)]] if len(bots) else np.nan, np.nan)
    chan = (kt >= 1) & (kb >= 1) & (fundo < topo)
    amp = topo - fundo
    amp_pct = amp / topo * 100
    atr = E._compute_atr_array(h, l, c, cfg.atr_periodo)
    p = cfg.ker_periodo
    path = pd.Series(np.abs(np.r_[0, np.diff(c)])).rolling(p - 1).sum().to_numpy()
    disp = np.abs(c - np.r_[[np.nan] * (p - 1), c[: n - p + 1]])
    ker = np.where(path > 0, disp / path, 0.0)
    up = have2 & (topo > t_prev) & (fundo > b_prev)
    dn = have2 & (topo < t_prev) & (fundo < b_prev)
    prev = np.r_[np.nan, c[:-1]]
    cross_up = up & (prev <= topo) & (topo < c)
    cross_dn = dn & (prev >= fundo) & (fundo > c)
    # alvo_1 (1ª expansão acima do fechamento) -> stop estrutural = distância simétrica
    with np.errstate(invalid="ignore", divide="ignore"):
        k_up = np.maximum(1, np.ceil((c - topo) / amp + 1e-12))
        k_dn = np.maximum(1, np.ceil((fundo - c) / amp + 1e-12))
        dist = np.where(cross_up, topo + amp * k_up - c, np.where(cross_dn, c - (fundo - amp * k_dn), np.nan))
    stop_pct = dist / c * 100
    out = pd.DataFrame({
        "t": t_idx, "chan": chan, "amp_pct": amp_pct, "amp_ok": chan & (amp_pct >= cfg.amplitude_min_pct),
        "atr_ok": chan & (amp / np.maximum(atr, 1e-12) >= cfg.fator_min_atr) & (amp / np.maximum(atr, 1e-12) <= cfg.fator_max_atr),
        "ker": ker, "ker_ok": ker >= cfg.ker_minimo, "up": up, "dn": dn,
        "event": chan & (cross_up | cross_dn), "side": np.where(cross_up, 1, np.where(cross_dn, -1, 0)),
        "stop_pct": stop_pct, "dist": dist,
    })
    out["stop_ok"] = out["stop_pct"] <= cfg.max_stop_pct
    out["amp_max_ok"] = out["amp_pct"] <= cfg.amplitude_max_pct
    return out


def triple_barrier(df, ev: pd.DataFrame, cfg: ApexConfig, horizon: int):
    """Contrafactual: entra no fechamento do sinal; alvo = +1R (alvo_1) e stop = -1R (estrutural).
    Se stop e alvo estão na mesma barra, conta STOP (conservador). Custo round-trip em R."""
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    cost_pct = (cfg.maker_fee + cfg.taker_fee + 2 * cfg.slippage) * 100
    res = []
    for _, r in ev[ev["event"]].iterrows():
        t, side, d = int(r["t"]), int(r["side"]), float(r["dist"])
        entry, end = c[t], min(len(c) - 1, t + horizon)
        tgt, stp = entry + side * d, entry - side * d
        out = None
        for u in range(t + 1, end + 1):
            hit_s = l[u] <= stp if side > 0 else h[u] >= stp
            hit_t = h[u] >= tgt if side > 0 else l[u] <= tgt
            if hit_s:
                out = -1.0
                break
            if hit_t:
                out = 1.0
                break
        if out is None:
            out = side * (c[end] - entry) / d
        res.append(out - cost_pct / max(float(r["stop_pct"]), 1e-9))
    return np.array(res)


def funnel(df, cfg, horizon):
    ev = causal_events(df, cfg)
    n = len(ev)
    ev_e = ev[ev["event"]].copy()
    ev_e["R"] = triple_barrier(df, ev, cfg, horizon)
    filt = {"amp_min": ~ev_e["amp_ok"], "ker": ~ev_e["ker_ok"], "max_stop": ~ev_e["stop_ok"],
            "atr_hipotetico": ~ev_e["atr_ok"], "amp_max_hipotetico": ~ev_e["amp_max_ok"]}
    live = ["amp_min", "ker", "max_stop"]
    stages = [("candles_analisados", n), ("canais_validos", int(ev.chan.sum())),
              ("amplitude_ok", int(ev.amp_ok.sum())), ("ker_ok(barras)", int(ev.ker_ok.sum())),
              ("tendencia_alinhada(barras)", int((ev.up | ev.dn).sum())),
              ("rompimentos_estrutura_valida(eventos)", int(len(ev_e)))]
    seq, alive = [], np.ones(len(ev_e), bool)
    for k in live:
        rej = alive & filt[k].to_numpy()
        seq.append({"filtro": k, "rejeita_sequencial": int(rej.sum()),
                    "pct_dos_eventos": round(float(rej.sum() / max(1, len(ev_e)) * 100), 1)})
        alive &= ~filt[k].to_numpy()
    seq.append({"filtro": "SOBREVIVEM_AOS_FILTROS(sinais)", "n": int(alive.sum())})
    per = {}
    for k, m in filt.items():
        m = m.to_numpy()
        only = m & ~np.any([filt[o].to_numpy() for o in live if o != k], axis=0) if k in live else m
        per[k] = {"rejeita_total": int(m.sum()), "rejeita_so_ele": int(only.sum()),
                  "R_rejeitados": boot_ci(ev_e["R"].to_numpy()[m]), "R_aceitos_por_ele": boot_ci(ev_e["R"].to_numpy()[~m])}
    overlap = {a: {b: int((filt[a].to_numpy() & filt[b].to_numpy()).sum()) for b in live} for a in live}
    combos = Counter(tuple(k for k in live if filt[k].iloc[i]) or ("nenhum",) for i in range(len(ev_e)))
    return {"estagios": stages, "rejeicao_sequencial": seq, "por_filtro": per, "sobreposicao": overlap,
            "combinacoes": {"+".join(k): v for k, v in combos.items()},
            "R_todos_eventos": boot_ci(ev_e["R"].to_numpy()), "R_sinais_finais": boot_ci(ev_e["R"].to_numpy()[alive]),
            "nota": "Eventos = cruzamentos com estrutura/tendência válidas, avaliados sem estado (sem posição aberta/CB/ordem pendente). "
                    "Os contadores vetoed_* do engine contam BARRAS, não eventos; não use como funil de sinais."}


# ---------------------------------------------------------------- ETAPA 4: ablação
def variants(base: ApexConfig):
    v = {"baseline": {}}
    for x in (False,): v["ker_off"] = {"ker_filtro_ativo": False}
    for x in (0.10, 0.15, 0.35): v[f"ker_min={x}"] = {"ker_filtro_ativo": True, "ker_minimo": x}
    for x in (6, 24): v[f"ker_per={x}"] = {"ker_periodo": x}
    for x in (0.0, 0.2, 0.3, 0.8, 1.2): v[f"amp_min={x}"] = {"amplitude_min_pct": x}
    for x in (1.0, 2.0, 3.0): v[f"amp_max={x}"] = {"enforce_amplitude_max": True, "amplitude_max_pct": x}
    v["atr_filter_on"] = {"atr_filtro_ativo": True}
    for x in (2, 3, 5, 6): v[f"pivo={x}"] = {"janela_pivo": x}
    for x in (2, 8, 16): v[f"reteste={x}"] = {"prazo_reteste_candles": x}
    v["entry_MARKET"] = {"tipo_ordem": "MARKET"}
    for x in (2.5, 4.0, 6.0, 999.0): v[f"max_stop={x}"] = {"max_stop_pct": x}
    for x in ("none_counterfactual", "daily_limit_only"): v[f"cb={x}"] = {"cb_mode": x}
    v["cb_pausa=2h"] = {"cb_pausa_horas": 2.0, "cb_janela_horas": 2.0}
    v["risk_A1_corrigido"] = {"risk_mode": "A1_RISK_CORRECTED"}
    for x in ("F1_min_penetration", "F2_conservative_vol_prob"): v[f"fill={x[:2]}"] = {"fill_model": x}
    v["exit_LIVE"] = {"exit_policy": "LIVE"}
    v["exit_X2_estrutural_Rfixo"] = {"exit_policy": "X2_structural_fixed_r"}
    v["stress_custos_x2"] = {"maker_fee": base.maker_fee * 2, "taker_fee": base.taker_fee * 2, "slippage": base.slippage * 3}
    for x in ("M1_ema200_1h",): v[f"macro={x}"] = {"macro_filter": x}
    return v


def ablation(df, funding, base):
    rows, pvals = {}, {}
    for name, ov in variants(base).items():
        try:
            r = run_cfg(df, replace(base, **ov), funding)
        except Exception as ex:  # parâmetro/valor não suportado pelo engine
            rows[name] = {"erro": f"{type(ex).__name__}: {ex}"}
            continue
        ci = boot_ci(r["r"])
        rows[name] = {**{k: r.get(k) for k in KEEP}, "R_ci": ci, "pf_trades": pf(r["r"]),
                      "avg_bars_held": r["avg_bars_held"], "reasons": r["reasons"],
                      "orders": {k: r["counters"].get(k) for k in ("signals_long", "signals_short", "signals_rejected_max_stop",
                                 "signals_rejected_rr", "signals_rejected_cb", "orders_emitted", "orders_filled", "orders_expired")}}
        if ci["p_gt0"] is not None:
            pvals[name] = ci["p_gt0"]
    adj = holm(pvals)
    for k, v in adj.items():
        rows[k]["p_holm_expectancia>0"] = round(v, 4)
    rows["_nota"] = (f"{len(pvals)} variantes testadas; p ajustado por Holm. Variante só é candidata se IC95% da expectância em R "
                     "excluir 0 E p_holm<0.05; caso contrário é ruído amostral.")
    return rows


# ---------------------------------------------------------------- ETAPA 5: walk-forward
GRID = {"prazo_reteste_candles": [4, 8, 16], "max_stop_pct": [1.5, 4.0, 6.0], "ker_minimo": [0.25, 0.10]}


def walkforward(df, funding, base, n_folds, holdout_frac, min_trades):
    n = len(df)
    hold0 = int(n * (1 - holdout_frac))
    dev = df.iloc[:hold0].reset_index(drop=True)
    first_test = int(len(dev) * 0.4)
    step = (len(dev) - first_test) // n_folds
    folds, oos_r, chosen = [], [], []
    keys = list(GRID)
    for f in range(n_folds):
        a, b = first_test + f * step, first_test + (f + 1) * step
        tr, te = dev.iloc[:a].reset_index(drop=True), dev.iloc[a:b].reset_index(drop=True)
        trf = fslice(funding, tr.timestamp.iloc[0], tr.timestamp.iloc[-1] + pd.Timedelta(days=1))
        tef = fslice(funding, te.timestamp.iloc[0], te.timestamp.iloc[-1] + pd.Timedelta(days=1))
        best, best_s = None, -1e9
        for vals in product(*(GRID[k] for k in keys)):
            p = dict(zip(keys, vals))
            r = run_cfg(tr, replace(base, **p), trf)
            if len(r["r"]) >= min_trades and np.mean(r["r"]) > best_s:
                best, best_s = p, float(np.mean(r["r"]))
        base_te = run_cfg(te, base, tef)
        sel_te = run_cfg(te, replace(base, **best), tef) if best else None
        chosen.append(best)
        if sel_te:
            oos_r += sel_te["r"]
        folds.append({"fold": f + 1, "train_bars": len(tr), "test": [str(te.timestamp.iloc[0]), str(te.timestamp.iloc[-1])],
                      "selecionado": best, "train_expR": best_s if best else None,
                      "oos_selecionado": {k: sel_te.get(k) for k in KEEP} if sel_te else None,
                      "oos_baseline": {k: base_te.get(k) for k in KEEP}, "oos_baseline_n": len(base_te["r"]),
                      "oos_sel_n": len(sel_te["r"]) if sel_te else 0})
    hold = df.iloc[hold0:].reset_index(drop=True)
    hf = fslice(funding, hold.timestamp.iloc[0], hold.timestamp.iloc[-1] + pd.Timedelta(days=1))
    h_base = run_cfg(hold, base, hf)
    common = Counter(json.dumps(c, sort_keys=True) for c in chosen if c).most_common(1)
    h_sel = run_cfg(hold, replace(base, **json.loads(common[0][0])), hf) if common else None
    all_r = [x for f in folds for x in ([] if not f["oos_selecionado"] else [])]
    sd = float(np.std(oos_r)) if len(oos_r) > 2 else 1.0
    return {"folds": folds, "oos_concatenado_selecionado": boot_ci(oos_r),
            "holdout_final_baseline": {**{k: h_base.get(k) for k in KEEP}, "R_ci": boot_ci(h_base["r"])},
            "holdout_final_config_mais_escolhida": ({"params": json.loads(common[0][0]), **{k: h_sel.get(k) for k in KEEP},
                                                     "R_ci": boot_ci(h_sel["r"])} if h_sel else None),
            "poder_estatistico": {"n_oos": len(oos_r), "sd_R": sd,
                                  "trades_necessarios_para_detectar_0.10R": required_n(0.10, sd),
                                  "trades_necessarios_para_detectar_0.20R": required_n(0.20, sd)},
            "grade_combinacoes": int(np.prod([len(v) for v in GRID.values()])),
            "nota": "Holdout final não participou de nenhuma seleção. Rode UMA vez; reexecutar após ver o resultado o invalida."}


# ---------------------------------------------------------------- M5 vs H1
def compare(args):
    out = {}
    for tf in ("5m", "1h"):
        df, fund = load(args, tf)
        cfg = base_cfg(args, tf)
        r = run_cfg(df, cfg, fslice(fund, df.timestamp.iloc[0], df.timestamp.iloc[-1] + pd.Timedelta(days=1)))
        pdays = max(1, (df.timestamp.iloc[-1] - df.timestamp.iloc[0]).days)
        c = df["close"].to_numpy()
        step = {"5m": 288, "1h": 24}[tf]
        d = pd.Series(c[::step]).pct_change().dropna()
        out[tf] = {**{k: r.get(k) for k in KEEP}, "R_ci": boot_ci(r["r"]), "trades_por_30d": round(len(r["r"]) / pdays * 30, 2),
                   "avg_bars_held": r["avg_bars_held"], "orders": {k: r["counters"].get(k) for k in ("orders_emitted", "orders_filled", "orders_expired")},
                   "buy_hold_retorno_pct": round((c[-1] / c[0] - 1) * 100, 2),
                   "buy_hold_sharpe_diario_correto": round(float(d.mean() / d.std() * math.sqrt(365)), 3) if len(d) > 2 and d.std() > 0 else None,
                   "periodo": [str(df.timestamp.iloc[0]), str(df.timestamp.iloc[-1])]}
    out["nota"] = ("M5 usa bars_per_day=288; H1 usa 24 e os MESMOS parâmetros do .env (H1 'sem modificações'). "
                   "engine.run_buy_and_hold amostra a cada 288 barras mesmo em H1 (Sharpe do B&H inválido); aqui recalculado.")
    cleanup(args)
    return out


# ---------------------------------------------------------------- relatório
def md(res: dict) -> str:
    L = ["# Pesquisa H1 — Apex Dinamics (consolidado)", f"Gerado: {res['meta']['generated']}", ""]
    if "funnel" in res:
        f = res["funnel"]
        L += ["## Funil (H1)", *[f"- {k}: {v}" for k, v in f["estagios"]], "", "Rejeição sequencial:",
              *[f"- {s}" for s in f["rejeicao_sequencial"]], "", f"Contrafactual R (todos eventos): {f['R_todos_eventos']}",
              f"R (sinais finais): {f['R_sinais_finais']}", ""]
        for k, v in f["por_filtro"].items():
            L.append(f"- **{k}**: rejeita {v['rejeita_total']} (só ele {v['rejeita_so_ele']}) | R rejeitados {v['R_rejeitados']['mean']} (n={v['R_rejeitados']['n']}) vs aceitos {v['R_aceitos_por_ele']['mean']} (n={v['R_aceitos_por_ele']['n']})")
        L.append("")
    if "ablation" in res:
        L += ["## Ablação (1 componente por vez)", "| variante | trades | expR | IC95 | PF | net% | DD% | p_holm |", "|---|---|---|---|---|---|---|---|"]
        for k, v in res["ablation"].items():
            if k.startswith("_") or "erro" in v:
                continue
            ci = v["R_ci"]
            L.append(f"| {k} | {v['trades_total']} | {ci['mean']} | [{ci['lo']}, {ci['hi']}] | {v['profit_factor']} | {v['net_return_pct']} | {v['max_drawdown_pct']} | {v.get('p_holm_expectancia>0')} |")
        L.append(res["ablation"]["_nota"])
        L.append("")
    if "variants" in res:
        L += ["## Variantes pre-declaradas", "| variante | trades | expR | IC95 | PF | net% | DD% | p_holm | lot inviavel |", "|---|---|---|---|---|---|---|---|---|"]
        for k, v in res["variants"].items():
            ci = v["R_ci"]
            L.append(f"| {k} | {v['trades_total']} | {ci['mean']} | [{ci['lo']}, {ci['hi']}] | {v['profit_factor']} | {v['net_return_pct']} | {v['max_drawdown_pct']} | {v.get('p_holm')} | {v['counters'].get('signals_rejected_infeasible_lot')} |")
        L.append("")
    if "walkforward" in res:
        w = res["walkforward"]
        L += ["## Walk-forward", f"OOS concatenado (config selecionada): {w['oos_concatenado_selecionado']}",
              f"Holdout baseline: {w['holdout_final_baseline']['R_ci']}", f"Poder: {w['poder_estatistico']}", ""]
    if "compare" in res:
        L += ["## M5 vs H1", "```", json.dumps(res["compare"], indent=1, default=str), "```"]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["funnel", "ablation", "walkforward", "compare", "variants", "all"])
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbol", default="SOL/USDT:USDT")
    ap.add_argument("--exchange", default="kucoinfutures")
    ap.add_argument("--env-file", default="")
    ap.add_argument("--horizon", type=int, default=24, help="barras do contrafactual triple-barrier")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--holdout", type=float, default=0.20)
    ap.add_argument("--min-trades", type=int, default=8)
    ap.add_argument("--synthetic", action="store_true", help="dados sintéticos: SÓ para testar o pipeline")
    ap.add_argument("--keep-raw", action="store_true")
    ap.add_argument("--variants-file", default="")
    args = ap.parse_args()

    res = {"meta": {"generated": datetime.now(timezone.utc).isoformat(), "days": args.days, "symbol": args.symbol,
                    "exchange": args.exchange, "synthetic": args.synthetic}}
    if args.cmd in ("funnel", "ablation", "walkforward", "all"):
        df, funding = load(args, "1h")
        cfg = base_cfg(args, "1h")
        res["meta"]["config_hash"] = cfg.config_hash()
        res["meta"]["bars"] = len(df)
        res["meta"]["periodo"] = [str(df.timestamp.iloc[0]), str(df.timestamp.iloc[-1])]
        res["meta"]["funding_pontos"] = len(funding or {})
        if args.cmd in ("funnel", "all"):
            res["funnel"] = funnel(df, cfg, args.horizon)
            res["baseline_engine"] = {k: v for k, v in run_cfg(df, cfg, funding).items() if k not in ("r", "entry_bars")}
        if args.cmd in ("ablation", "all"):
            res["ablation"] = ablation(df, funding, cfg)
        if args.cmd in ("walkforward", "all"):
            res["walkforward"] = walkforward(df, funding, cfg, args.folds, args.holdout, args.min_trades)
        cleanup(args)
    if args.cmd == "variants":
        df, funding = load(args, "1h")
        spec = {} if args.synthetic else market_contract_spec(args.symbol, args.exchange)
        cfg = replace(base_cfg(args, "1h"), **spec)
        res["meta"].update({"config_hash": cfg.config_hash(), "bars": len(df),
                            "periodo": [str(df.timestamp.iloc[0]), str(df.timestamp.iloc[-1])],
                            "contract_spec": spec})
        V = json.loads(Path(args.variants_file).read_text())
        rows, pv = {}, {}
        for name, ov in V.items():
            r = run_cfg(df, replace(cfg, **ov), funding)
            ci = boot_ci(r["r"])
            rows[name] = {**{k: r.get(k) for k in KEEP}, "R_ci": ci, "counters": r["counters"]}
            # Holm over the whole pre-declared family: variants without a CI get p=1.
            pv[name] = ci["p_gt0"] if ci["p_gt0"] is not None else 1.0
        for k, v in holm(pv).items():
            rows[k]["p_holm"] = round(v, 4)
        res["variants"] = rows
        cleanup(args)
    if args.cmd in ("compare", "all"):
        res["compare"] = compare(args)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_symbol = args.symbol.replace("/", "_").replace(":", "")
    outdir = RESULTS / f"h1_research_{stamp}_{safe_symbol}{'_SYNTHETIC' if args.synthetic else ''}"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "report.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    (outdir / "report.md").write_text(md(res), encoding="utf-8")
    print("Relatório:", outdir)


if __name__ == "__main__":
    main()
