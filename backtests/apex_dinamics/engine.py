"""Causal backtester and diagnostic engine for Apex Dinamics (STRAT_APEX_DINAMICS_V1).

Independent from Grid Expert engine. Guarantees:
- Zero look-ahead bias on fractal pivots: pivot at i confirmed only at i + janela_pivo.
- Strict prefix invariance on signal evaluation.
- Causal order placement at bar t, eligible only on bars >= t + 1.
- F0 (optimistic touch), F1 (strict penetration + post-only), F2 (conservative vol/prob + partial fills).
- Conservative vs optimistic intrabar ambiguity checks.
- P90 exact vs main.py hidden protection comparison, plus LIVE degraus mode.
- A0_ORIGINAL vs A1_RISK_CORRECTED financial sizing & daily/CB risk limits.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ApexConfig:
    capital_usdt: float = 1000.0
    leverage: float = 5.0
    fracao_banca: float = 0.333
    use_structure_trend: bool = True
    janela_pivo: int = 4
    qtd_niveis: int = 4
    romper_no_canal: bool = True
    usar_filtro_50: bool = False
    amplitude_min_pct: float = 0.40
    amplitude_max_pct: float = 1.0
    enforce_amplitude_max: bool = False
    stop_modo: str = "fora_caixinha"
    folga_stop: float = 0.10
    ker_filtro_ativo: bool = True
    ker_minimo: float = 0.25
    ker_periodo: int = 12
    atr_filtro_ativo: bool = False
    atr_periodo: int = 14
    fator_min_atr: float = 0.8
    fator_max_atr: float = 3.5
    max_stop_pct: float = 1.5
    rr_minimo: float = 1.0
    rr_tolerance: float = 0.90
    tipo_ordem: str = "LIMIT_RETESTE"  # "MARKET" | "LIMIT_RETESTE"
    post_only: bool = True
    enforce_post_only: bool = False
    fill_model: str = "F0_optimistic_touch"  # "F0_optimistic_touch" | "F1_min_penetration" | "F2_conservative_vol_prob"
    penetration_pct: float = 0.0001
    prazo_reteste_candles: int = 4
    exit_policy: str = "P90_pure"  # "P90_pure" | "P90_main_hidden_prot" | "LIVE"
    p90_stop_pct: float = 2.052
    p90_trigger_pct: float = 0.859
    p90_espaco_mult: float = 1.0
    intrabar_mode: str = "conservative"  # "conservative" | "optimistic"
    risk_mode: str = "A0_ORIGINAL"  # "A0_ORIGINAL" | "A1_RISK_CORRECTED"
    risco_por_trade_pct: float = 1.0
    perda_diaria_max_pct: float = 30.0
    cb_max_losses: int = 2
    cb_janela_horas: float = 6.0
    cb_pausa_horas: float = 6.0
    maker_fee: float = 0.0002
    taker_fee: float = 0.0006
    slippage: float = 0.0001
    use_funding: bool = True
    contract_size: float = 0.1
    min_contracts: float = 1.0
    min_order_notional_usdt: float = 5.0
    maintenance_margin_rate: float = 0.005
    seed: int = 42

    def config_hash(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _quantize_contracts(qty_base: float, price: float, cfg: ApexConfig) -> Tuple[float, float]:
    """Quantize base qty to KuCoin Futures contract lots (0.1 SOL steps, >= 1 contract)."""
    if qty_base <= 0 or price <= 0:
        return 0.0, 0.0
    contracts = math.floor(qty_base / cfg.contract_size)
    if contracts < cfg.min_contracts:
        return 0.0, 0.0
    q_base = contracts * cfg.contract_size
    if q_base * price < cfg.min_order_notional_usdt:
        return 0.0, 0.0
    return float(contracts), float(q_base)


def _compute_atr_array(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int) -> np.ndarray:
    prev_close = np.empty_like(closes)
    prev_close[0] = closes[0]
    prev_close[1:] = closes[:-1]
    tr = np.maximum(highs - lows, np.maximum(np.abs(highs - prev_close), np.abs(lows - prev_close)))
    tr[0] = highs[0] - lows[0]
    out = pd.Series(tr).rolling(window=period, min_periods=1).mean().to_numpy(dtype=np.float64)
    return out


def _precompute_causal_fractals(highs: np.ndarray, lows: np.ndarray, j: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute pivot occurrence flags and tie flags strictly on centered window [i-j .. i+j].

    Pivot at index i is ONLY causally visible when bar t = i + j has closed (t >= i + j).
    """
    n = len(highs)
    is_top = np.zeros(n, dtype=bool)
    is_bot = np.zeros(n, dtype=bool)
    is_tie = np.zeros(n, dtype=bool)
    win = 2 * j + 1
    if n < win:
        return is_top, is_bot, is_tie

    roll_max = pd.Series(highs).rolling(win, center=True, min_periods=win).max().to_numpy(dtype=np.float64)
    roll_min = pd.Series(lows).rolling(win, center=True, min_periods=win).min().to_numpy(dtype=np.float64)
    for i in range(j, n - j):
        if highs[i] == roll_max[i]:
            is_top[i] = True
            if (i > j and is_top[i - 1]):
                is_tie[i] = True
        if lows[i] == roll_min[i]:
            is_bot[i] = True
            if (i > j and is_bot[i - 1]):
                is_tie[i] = True
    return is_top, is_bot, is_tie


def evaluate_causal_signal_at(df_prefix: pd.DataFrame, cfg: ApexConfig) -> Optional[Dict[str, Any]]:
    """Direct prefix-only causal evaluator mirroring strategies/strategy.py with explicit confirmation."""
    j = cfg.janela_pivo
    if len(df_prefix) < 4 * j + 2:
        return None

    highs = df_prefix["high"].to_numpy(dtype=np.float64)
    lows = df_prefix["low"].to_numpy(dtype=np.float64)
    closes = df_prefix["close"].to_numpy(dtype=np.float64)
    is_top, is_bot, _ = _precompute_causal_fractals(highs, lows, j)

    # All confirmed pivots available on df_prefix have occurrence index <= len(df_prefix) - 1 - j
    max_occ = len(df_prefix) - 1 - j
    if max_occ < j:
        return None
    top_idxs = np.where(is_top[: max_occ + 1])[0]
    bot_idxs = np.where(is_bot[: max_occ + 1])[0]
    if len(top_idxs) == 0 or len(bot_idxs) == 0:
        return None

    topo = float(highs[top_idxs[-1]])
    fundo = float(lows[bot_idxs[-1]])
    if fundo >= topo:
        return None

    amplitude = topo - fundo
    amp_pct = (amplitude / topo) * 100.0
    if amp_pct < cfg.amplitude_min_pct:
        return None
    if cfg.enforce_amplitude_max and amp_pct > cfg.amplitude_max_pct:
        return None

    if cfg.atr_filtro_ativo:
        atr_val = float(_compute_atr_array(highs, lows, closes, cfg.atr_periodo)[-1])
        if atr_val > 0:
            ratio = amplitude / atr_val
            if not (cfg.fator_min_atr <= ratio <= cfg.fator_max_atr):
                return None

    if cfg.ker_filtro_ativo and len(closes) >= cfg.ker_periodo + 1:
        seg = closes[-cfg.ker_periodo :]
        disp = abs(float(seg[-1] - seg[0]))
        path = float(np.abs(np.diff(seg)).sum())
        ker = (disp / path) if path > 0 else 0.0
        if ker < cfg.ker_minimo:
            return None

    fech = float(closes[-1])
    ant = float(closes[-2])

    side: Optional[str] = None
    if cfg.use_structure_trend:
        if len(top_idxs) < 2 or len(bot_idxs) < 2:
            return None
        t1, t2 = float(highs[top_idxs[-2]]), float(highs[top_idxs[-1]])
        b1, b2 = float(lows[bot_idxs[-2]]), float(lows[bot_idxs[-1]])
        if t2 > t1 and b2 > b1:
            side = "buy"
        elif t2 < t1 and b2 < b1:
            side = "sell"
        else:
            return None
    else:
        if ant <= topo < fech:
            side = "buy"
        elif ant >= fundo > fech:
            side = "sell"
        else:
            return None

    if side == "buy":
        if cfg.romper_no_canal:
            nivel = topo
            rompeu = ant <= nivel < fech
            zona = (fundo, topo)
        else:
            nivel = topo + amplitude
            meio = topo + 0.5 * amplitude
            rompeu = ant <= nivel < fech and (not cfg.usar_filtro_50 or ant >= meio)
            zona = (topo, nivel)
        if not rompeu:
            return None
        alvos = [topo + amplitude * i for i in range(1, cfg.qtd_niveis + 1) if topo + amplitude * i > fech]
        if not alvos:
            alvos = [fech + amplitude * i for i in range(1, cfg.qtd_niveis)]
        alvo_1 = alvos[0]
        if cfg.stop_modo == "fora_caixinha":
            stop_struct = fech - abs(alvo_1 - fech)
        elif cfg.stop_modo == "linha_50":
            stop_struct = (zona[0] + zona[1]) / 2.0 - cfg.folga_stop * amplitude
        else:
            stop_struct = zona[1] - cfg.folga_stop * amplitude
    else:
        if cfg.romper_no_canal:
            nivel = fundo
            rompeu = ant >= nivel > fech
            zona = (fundo, topo)
        else:
            nivel = fundo - amplitude
            meio = fundo - 0.5 * amplitude
            rompeu = ant >= nivel > fech and (not cfg.usar_filtro_50 or ant <= meio)
            zona = (nivel, fundo)
        if not rompeu:
            return None
        alvos = [fundo - amplitude * i for i in range(1, cfg.qtd_niveis + 1) if fundo - amplitude * i < fech]
        if not alvos:
            alvos = [fech - amplitude * i for i in range(1, cfg.qtd_niveis)]
        alvo_1 = alvos[0]
        if cfg.stop_modo == "fora_caixinha":
            stop_struct = fech + abs(alvo_1 - fech)
        elif cfg.stop_modo == "linha_50":
            stop_struct = (zona[0] + zona[1]) / 2.0 + cfg.folga_stop * amplitude
        else:
            stop_struct = zona[0] + cfg.folga_stop * amplitude

    return {
        "side": side,
        "nivel": float(nivel),
        "close_entry": fech,
        "stop_struct": float(stop_struct),
        "alvo_1": float(alvo_1),
        "alvos": alvos,
        "amplitude": float(amplitude),
        "amplitude_pct": float(amp_pct),
        "topo": topo,
        "fundo": fundo,
        "top_confirm_bar": int(top_idxs[-1] + j),
        "bot_confirm_bar": int(bot_idxs[-1] + j),
    }


def _compute_stats(
    equity_curve: List[float],
    trades: List[Dict[str, Any]],
    cfg: ApexConfig,
    n_bars: int,
    pos_bars: int,
    exposure_ratios: List[float],
    eff_leverages: List[float],
    counters: Dict[str, Any],
    retest_diag: Dict[str, Any],
    markouts: Dict[str, List[float]],
    regime_stats: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    eq_arr = np.array(equity_curve, dtype=np.float64)
    cap0 = cfg.capital_usdt
    eq_end = float(eq_arr[-1]) if len(eq_arr) else cap0
    net_ret = (eq_end / cap0 - 1.0) * 100.0 if cap0 > 0 else 0.0

    peak = np.maximum.accumulate(eq_arr)
    dd = np.where(peak > 0, (eq_arr - peak) / peak * 100.0, 0.0)
    max_dd = float(dd.min()) if len(dd) else 0.0

    # Daily equity returns for annualized Sharpe/Sortino (288 5m bars/day)
    step = 288
    if len(eq_arr) > step + 1:
        daily_eq = eq_arr[::step]
        d_ret = np.diff(daily_eq) / np.maximum(daily_eq[:-1], 1e-9)
        mean_d = float(d_ret.mean())
        std_d = float(d_ret.std(ddof=1)) if len(d_ret) > 1 else 0.0
        down_d = d_ret[d_ret < 0]
        down_std = float(np.sqrt((down_d ** 2).mean())) if len(down_d) > 0 else 0.0
        sharpe = (mean_d / std_d) * math.sqrt(365.0) if std_d > 1e-12 else 0.0
        sortino = (mean_d / down_std) * math.sqrt(365.0) if down_std > 1e-12 else 0.0
    else:
        sharpe, sortino = 0.0, 0.0

    years = max(1e-6, n_bars / (288.0 * 365.0))
    if years >= 0.05 and eq_end > 0 and cap0 > 0:
        cagr = ((eq_end / cap0) ** (1.0 / years) - 1.0) * 100.0
    else:
        cagr = 0.0
    calmar = cagr / abs(max_dd) if abs(max_dd) > 1e-6 else 0.0

    pnls = [float(t["net_pnl"]) for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (99.0 if gross_win > 0 else 0.0)
    win_rate = (len(wins) / len(pnls) * 100.0) if pnls else 0.0
    avg_win = (gross_win / len(wins)) if wins else 0.0
    avg_loss = (-gross_loss / len(losses)) if losses else 0.0
    payoff = (avg_win / abs(avg_loss)) if abs(avg_loss) > 1e-9 else 0.0
    expectancy = (sum(pnls) / len(pnls)) if pnls else 0.0

    max_loss_streak = 0
    cur_streak = 0
    for p in pnls:
        if p <= 0:
            cur_streak += 1
            max_loss_streak = max(max_loss_streak, cur_streak)
        else:
            cur_streak = 0

    def _side_summary(side_filter: str) -> Dict[str, Any]:
        sub = [t for t in trades if t["side"] == side_filter]
        sp = [float(t["net_pnl"]) for t in sub]
        sw = [x for x in sp if x > 0]
        sl = [x for x in sp if x <= 0]
        gl = abs(sum(sl))
        return {
            "trades": len(sub),
            "net_pnl_usdt": round(sum(sp), 4),
            "win_rate_pct": round(len(sw) / len(sp) * 100.0, 2) if sp else 0.0,
            "expectancy_usdt": round(sum(sp) / len(sp), 4) if sp else 0.0,
            "profit_factor": round(sum(sw) / gl, 3) if gl > 1e-9 else (99.0 if sum(sw) > 0 else 0.0),
        }

    avg_mae = float(np.mean([t["mae_pct"] for t in trades])) if trades else 0.0
    avg_mfe = float(np.mean([t["mfe_pct"] for t in trades])) if trades else 0.0
    avg_ttf_bars = float(np.mean([t["ttf_bars"] for t in trades])) if trades else 0.0
    fill_rate_pct = (
        counters["orders_filled"] / counters["orders_emitted"] * 100.0
        if counters["orders_emitted"] > 0
        else 0.0
    )

    retest_summary = {}
    for k in ("filled", "unfilled"):
        bucket = retest_diag[k]
        cnt = bucket["count"]
        retest_summary[k] = {
            "count": cnt,
            "avg_fav_15m_pct": round(float(np.mean(bucket["fav_3"])), 4) if cnt else None,
            "avg_adv_15m_pct": round(float(np.mean(bucket["adv_3"])), 4) if cnt else None,
            "avg_fav_60m_pct": round(float(np.mean(bucket["fav_12"])), 4) if cnt else None,
            "avg_adv_60m_pct": round(float(np.mean(bucket["adv_12"])), 4) if cnt else None,
            "avg_fav_240m_pct": round(float(np.mean(bucket["fav_48"])), 4) if cnt else None,
            "sustained_breakout_60m_pct": round(bucket["sustained_12"] / cnt * 100.0, 2) if cnt else None,
            "channel_return_60m_pct": round(bucket["reentered_12"] / cnt * 100.0, 2) if cnt else None,
        }

    markout_means = {
        "1m": None,  # 1m horizon not resolvable strictly on 5m OHLCV
        "5m": round(float(np.mean(markouts["5m"])), 4) if markouts["5m"] else None,
        "15m": round(float(np.mean(markouts["15m"])), 4) if markouts["15m"] else None,
        "60m": round(float(np.mean(markouts["60m"])), 4) if markouts["60m"] else None,
    }

    reg_out = {}
    for rname, rvals in regime_stats.items():
        rp = rvals["pnls"]
        rw = [x for x in rp if x > 0]
        reg_out[rname] = {
            "trades": len(rp),
            "net_pnl_usdt": round(sum(rp), 4),
            "win_rate_pct": round(len(rw) / len(rp) * 100.0, 2) if rp else 0.0,
            "expectancy_usdt": round(sum(rp) / len(rp), 4) if rp else 0.0,
        }

    return {
        "config_hash": cfg.config_hash(),
        "equity_initial": round(cap0, 4),
        "equity_final": round(eq_end, 4),
        "net_return_pct": round(net_ret, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe": round(sharpe, 3),
        "sortino": round(sortino, 3),
        "calmar": round(calmar, 3),
        "profit_factor": round(pf, 3),
        "expectancy_usdt": round(expectancy, 4),
        "win_rate_pct": round(win_rate, 2),
        "avg_win_usdt": round(avg_win, 4),
        "avg_loss_usdt": round(avg_loss, 4),
        "payoff": round(payoff, 3),
        "trades_total": len(trades),
        "fees_total_usdt": round(sum(t["fees"] for t in trades), 4),
        "funding_net_usdt": round(sum(t["funding"] for t in trades), 4),
        "slippage_total_usdt": round(sum(t["slippage"] for t in trades), 4),
        "avg_exposure_pct": round(float(np.mean(exposure_ratios)) * 100.0, 2) if exposure_ratios else 0.0,
        "avg_effective_leverage": round(float(np.mean(eff_leverages)), 3) if eff_leverages else 0.0,
        "max_effective_leverage": round(float(np.max(eff_leverages)), 3) if eff_leverages else 0.0,
        "time_in_market_pct": round(pos_bars / max(1, n_bars) * 100.0, 2),
        "avg_mae_pct": round(avg_mae, 4),
        "avg_mfe_pct": round(avg_mfe, 4),
        "avg_time_to_fill_bars": round(avg_ttf_bars, 2),
        "avg_time_to_fill_min": round(avg_ttf_bars * 5.0, 2),
        "fill_rate_pct": round(fill_rate_pct, 2),
        "max_losing_streak": max_loss_streak,
        "long_stats": _side_summary("buy"),
        "short_stats": _side_summary("sell"),
        "markout_mean_pct": markout_means,
        "retest_analysis": retest_summary,
        "regime_breakdown": reg_out,
        "counters": counters,
    }


def run_apex_backtest(
    df: pd.DataFrame,
    cfg: ApexConfig,
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
) -> Dict[str, Any]:
    """Run causal bar-by-bar simulation of Apex Dinamics."""
    rng = np.random.default_rng(cfg.seed)
    n = len(df)
    j = cfg.janela_pivo

    ts_arr = pd.to_datetime(df["timestamp"], utc=True).to_numpy()
    ts_sec_arr = pd.to_datetime(df["timestamp"], utc=True).astype("int64").to_numpy() / 1e9
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = df["volume"].to_numpy(dtype=np.float64)

    is_top, is_bot, is_tie = _precompute_causal_fractals(highs, lows, j)
    atr_arr = _compute_atr_array(highs, lows, closes, cfg.atr_periodo)
    atr_pct_s = pd.Series(atr_arr / np.maximum(closes, 1e-9) * 100.0)
    atr_med_s = atr_pct_s.rolling(window=288 * 14, min_periods=50).median().ffill().to_numpy(dtype=np.float64)

    confirmed_tops: List[Tuple[int, float]] = []
    confirmed_bots: List[Tuple[int, float]] = []
    # Seed initial confirmed pivots up to bar warmup_start - 1 so loop starts causally identical
    warmup = max(4 * j + 2, cfg.ker_periodo + 2, 20)
    for k in range(0, min(n, warmup)):
        occ = k - j
        if occ >= j:
            if is_top[occ]:
                confirmed_tops.append((occ, float(highs[occ])))
            if is_bot[occ]:
                confirmed_bots.append((occ, float(lows[occ])))

    capital = cfg.capital_usdt
    equity_curve: List[float] = []
    trades: List[Dict[str, Any]] = []
    exposure_ratios: List[float] = []
    eff_leverages: List[float] = []
    pos_bars = 0

    pos: Optional[Dict[str, Any]] = None
    pending: Optional[Dict[str, Any]] = None
    day_str = str(pd.Timestamp(ts_arr[0]).date()) if n > 0 else "1970-01-01"
    pnl_dia = 0.0
    cb_losses_ts: List[float] = []
    cb_suspended_until = 0.0
    liquidated = False

    last_channel_key: Optional[Tuple[int, int]] = None
    channel_breakout_counts: Dict[Tuple[int, int], int] = {}

    counters = {
        "signals_long": 0,
        "signals_short": 0,
        "signals_rejected_max_stop": 0,
        "signals_rejected_rr": 0,
        "signals_rejected_daily_loss": 0,
        "signals_rejected_cb": 0,
        "signals_rejected_infeasible_lot": 0,
        "vetoed_ker": 0,
        "vetoed_atr": 0,
        "vetoed_amp_min": 0,
        "vetoed_amp_max": 0,
        "invalid_channels_inverted": 0,
        "tied_pivots_seen": int(is_tie.sum()),
        "repeated_channel_breakouts": 0,
        "orders_emitted": 0,
        "orders_filled": 0,
        "orders_partial_filled": 0,
        "orders_expired": 0,
        "post_only_rejected": 0,
        "false_breakouts_stopped": 0,
        "circuit_breaker_trips": 0,
        "daily_loss_blocks": 0,
        "intrabar_ambiguity_bars": 0,
        "liquidations": 0,
    }

    retest_diag = {
        "filled": {"count": 0, "fav_3": [], "adv_3": [], "fav_12": [], "adv_12": [], "fav_48": [], "sustained_12": 0, "reentered_12": 0},
        "unfilled": {"count": 0, "fav_3": [], "adv_3": [], "fav_12": [], "adv_12": [], "fav_48": [], "sustained_12": 0, "reentered_12": 0},
    }
    markouts: Dict[str, List[float]] = {"5m": [], "15m": [], "60m": []}
    pending_markouts: List[Dict[str, Any]] = []
    regime_stats: Dict[str, Dict[str, Any]] = {
        k: {"pnls": []} for k in ("UP_TREND", "DOWN_TREND", "SIDEWAYS", "HIGH_VOL", "LOW_VOL")
    }

    def _record_retest_horizon(bucket_key: str, side: str, nivel: float, ref_bar: int, fundo: float, topo: float) -> None:
        if ref_bar + 48 >= n:
            return
        comp = side == "buy"
        bucket = retest_diag[bucket_key]
        bucket["count"] += 1
        for h_bars, key_fav, key_adv in ((3, "fav_3", "adv_3"), (12, "fav_12", "adv_12")):
            hi_w = float(np.max(highs[ref_bar + 1 : ref_bar + 1 + h_bars]))
            lo_w = float(np.min(lows[ref_bar + 1 : ref_bar + 1 + h_bars]))
            if comp:
                bucket[key_fav].append((hi_w - nivel) / nivel * 100.0)
                bucket[key_adv].append((lo_w - nivel) / nivel * 100.0)
            else:
                bucket[key_fav].append((nivel - lo_w) / nivel * 100.0)
                bucket[key_adv].append((nivel - hi_w) / nivel * 100.0)
        hi_48 = float(np.max(highs[ref_bar + 1 : ref_bar + 49]))
        lo_48 = float(np.min(lows[ref_bar + 1 : ref_bar + 49]))
        bucket["fav_48"].append(((hi_48 - nivel) if comp else (nivel - lo_48)) / nivel * 100.0)
        c12 = float(closes[ref_bar + 12])
        if (comp and c12 > nivel) or ((not comp) and c12 < nivel):
            bucket["sustained_12"] += 1
        if (comp and float(np.min(lows[ref_bar + 1 : ref_bar + 13])) < topo) or ((not comp) and float(np.max(highs[ref_bar + 1 : ref_bar + 13])) > fundo):
            bucket["reentered_12"] += 1

    def _init_position(
        bar_idx: int,
        side: str,
        entry_px: float,
        qty_base: float,
        entry_fee: float,
        entry_slip: float,
        sig: Dict[str, Any],
        ttf_bars: int,
        partial_flag: bool,
    ) -> Dict[str, Any]:
        nonlocal capital
        capital -= entry_fee
        comp = side == "buy"
        if cfg.exit_policy in ("P90_pure", "P90_main_hidden_prot"):
            dist = entry_px * cfg.p90_stop_pct / 100.0
            stop_px = entry_px - dist if comp else entry_px + dist
            trig = entry_px * cfg.p90_trigger_pct / 100.0
            espaco = dist * cfg.p90_espaco_mult
        else:
            stop_px = sig["stop_struct"]
            trig, espaco = 0.0, 0.0
        alvo = float(sig["alvos"][0]) if cfg.tipo_ordem == "LIMIT_RETESTE" else float(sig["alvos"][-1])
        return {
            "side": side,
            "entry": entry_px,
            "entry_bar": bar_idx,
            "qty": qty_base,
            "stop": stop_px,
            "alvo": alvo,
            "amplitude": sig["amplitude"],
            "extremo": entry_px,
            "trailing_ativo": False,
            "trig": trig,
            "espaco": espaco,
            "entry_fee": entry_fee,
            "entry_slip": entry_slip,
            "funding": 0.0,
            "mae_pct": 0.0,
            "mfe_pct": 0.0,
            "ttf_bars": ttf_bars,
            "partial": partial_flag,
            "regime_trend": sig["regime_trend"],
            "regime_vol": sig["regime_vol"],
        }

    def _close_position(bar_idx: int, exit_px: float, reason: str, taker_exit: bool = True) -> None:
        nonlocal capital, pos, pnl_dia, cb_suspended_until, liquidated
        assert pos is not None
        comp = pos["side"] == "buy"
        notional_exit = exit_px * pos["qty"]
        slip_exit = notional_exit * (cfg.slippage if taker_exit else 0.0)
        eff_exit_px = exit_px * (1.0 - cfg.slippage if comp and taker_exit else (1.0 + cfg.slippage if (not comp) and taker_exit else 1.0))
        fee_exit = (eff_exit_px * pos["qty"]) * (cfg.taker_fee if taker_exit else cfg.maker_fee)
        gross_pnl = (eff_exit_px - pos["entry"]) * pos["qty"] * (1.0 if comp else -1.0)
        capital += gross_pnl - fee_exit
        total_fees = pos["entry_fee"] + fee_exit
        total_slip = pos["entry_slip"] + slip_exit
        net_pnl = gross_pnl - total_fees + pos["funding"]

        # Daily PnL tracking: A0 tracks gross closed pnl (main.py line 594-595); A1 tracks net realized
        pnl_dia += gross_pnl if cfg.risk_mode == "A0_ORIGINAL" else (gross_pnl - total_fees + pos["funding"])
        if net_pnl < 0:
            counters["false_breakouts_stopped"] += 1 if "stop" in reason else 0
            now_s = float(ts_sec_arr[bar_idx])
            cb_losses_ts.append(now_s)
            cutoff = now_s - cfg.cb_janela_horas * 3600.0
            cb_losses_ts[:] = [t for t in cb_losses_ts if t >= cutoff]
            if len(cb_losses_ts) >= cfg.cb_max_losses:
                cb_suspended_until = now_s + cfg.cb_pausa_horas * 3600.0
                counters["circuit_breaker_trips"] += 1
        elif reason == "alvo" or net_pnl > 0:
            cb_losses_ts.clear()

        trade_rec = {
            "side": pos["side"],
            "entry": pos["entry"],
            "exit": eff_exit_px,
            "qty": pos["qty"],
            "gross_pnl": gross_pnl,
            "fees": total_fees,
            "slippage": total_slip,
            "funding": pos["funding"],
            "net_pnl": net_pnl,
            "reason": reason,
            "mae_pct": pos["mae_pct"],
            "mfe_pct": pos["mfe_pct"],
            "ttf_bars": pos["ttf_bars"],
            "partial": pos["partial"],
            "bars_held": bar_idx - pos["entry_bar"],
        }
        trades.append(trade_rec)
        regime_stats[pos["regime_trend"]]["pnls"].append(net_pnl)
        regime_stats[pos["regime_vol"]]["pnls"].append(net_pnl)
        if capital <= 0:
            capital = 0.0
            liquidated = True
        pos = None

    for t in range(warmup, n):
        # Resolve causal markouts whose target bars have elapsed
        if pending_markouts:
            still_wait = []
            for pm in pending_markouts:
                dt = t - pm["entry_bar"]
                if dt in (1, 3, 12):
                    key = {1: "5m", 3: "15m", 12: "60m"}[dt]
                    comp = pm["side"] == "buy"
                    ret_pct = ((closes[t] - pm["entry"]) / pm["entry"] * 100.0) * (1.0 if comp else -1.0)
                    markouts[key].append(ret_pct)
                if dt < 12:
                    still_wait.append(pm)
            pending_markouts = still_wait

        cur_day = str(pd.Timestamp(ts_arr[t]).date())
        if cur_day != day_str:
            day_str = cur_day
            pnl_dia = 0.0

        # Confirmed fractal pivot at t - j becomes visible when bar t closes (except open-of-bar checks first!)
        # IMPORTANT: Execution checks for pending orders & open positions at bar t use ONLY state created before bar t!
        if liquidated:
            equity_curve.append(0.0)
            continue

        o_t, h_t, l_t, c_t, v_t = float(opens[t]), float(highs[t]), float(lows[t]), float(closes[t]), float(vols[t])

        # 1. Manage pending LIMIT_RETESTE order on bar t (created strictly on earlier bar < t)
        if pending is not None and pos is None:
            comp = pending["side"] == "buy"
            nivel = pending["nivel"]
            # Check post-only crossing at bar t open on first eligible bar
            if t == pending["eligible_from"] and cfg.enforce_post_only and cfg.post_only:
                if (comp and o_t <= nivel) or ((not comp) and o_t >= nivel):
                    counters["post_only_rejected"] += 1
                    _record_retest_horizon("unfilled", pending["side"], nivel, pending["signal_bar"], pending["fundo"], pending["topo"])
                    pending = None

            if pending is not None:
                pending["waited"] += 1
                filled_now = False
                fill_ratio = 1.0
                maker_fill = True
                if cfg.fill_model == "F0_optimistic_touch":
                    filled_now = (l_t <= nivel) if comp else (h_t >= nivel)
                elif cfg.fill_model == "F1_min_penetration":
                    pen = cfg.penetration_pct
                    filled_now = (l_t <= nivel * (1.0 - pen)) if comp else (h_t >= nivel * (1.0 + pen))
                else:  # F2_conservative_vol_prob
                    pen = cfg.penetration_pct
                    penetrated = (l_t <= nivel * (1.0 - pen)) if comp else (h_t >= nivel * (1.0 + pen))
                    touched = (l_t <= nivel) if comp else (h_t >= nivel)
                    if penetrated:
                        filled_now = bool(rng.random() < 0.70)
                    elif touched:
                        filled_now = bool(rng.random() < 0.25)
                    if filled_now:
                        bar_notional = max(1e-9, v_t * c_t)
                        ord_notional = pending["qty"] * nivel
                        if ord_notional > 0:
                            fill_ratio = min(1.0, max(0.35, bar_notional / (ord_notional * 25.0)))
                        if rng.random() < 0.10:
                            maker_fill = False

                if filled_now:
                    qty_exec = pending["qty"] * fill_ratio
                    _, qty_exec = _quantize_contracts(qty_exec, nivel, cfg)
                    if qty_exec > 0:
                        counters["orders_filled"] += 1
                        if fill_ratio < 0.999:
                            counters["orders_partial_filled"] += 1
                        fee_rate = cfg.maker_fee if maker_fill else cfg.taker_fee
                        slip_rate = 0.0 if maker_fill else cfg.slippage
                        slip_usdt = qty_exec * nivel * slip_rate
                        fee_usdt = qty_exec * nivel * fee_rate
                        pos = _init_position(
                            t, pending["side"], nivel, qty_exec, fee_usdt, slip_usdt,
                            pending["sig"], pending["waited"], fill_ratio < 0.999,
                        )
                        pending_markouts.append({"entry_bar": t, "entry": nivel, "side": pending["side"]})
                        _record_retest_horizon("filled", pending["side"], nivel, t, pending["fundo"], pending["topo"])
                        # Conservative same-bar stop ambiguity check after fill
                        sl_hit_entry_bar = (l_t <= pos["stop"]) if comp else (h_t >= pos["stop"])
                        if sl_hit_entry_bar and cfg.intrabar_mode == "conservative":
                            counters["intrabar_ambiguity_bars"] += 1
                            _close_position(t, pos["stop"], "stop_entry_bar_ambig", taker_exit=True)
                    pending = None
                elif pending["waited"] >= cfg.prazo_reteste_candles:
                    counters["orders_expired"] += 1
                    _record_retest_horizon("unfilled", pending["side"], nivel, pending["signal_bar"], pending["fundo"], pending["topo"])
                    pending = None

        # 2. Apply funding & manage open position on bar t
        if pos is not None:
            pos_bars += 1
            comp = pos["side"] == "buy"
            if cfg.use_funding and funding_map:
                ts_cur = pd.Timestamp(ts_arr[t])
                fr = funding_map.get(ts_cur)
                if fr is not None:
                    # Positive funding rate: longs pay, shorts receive
                    f_cash = -(pos["qty"] * c_t * fr) if comp else (pos["qty"] * c_t * fr)
                    pos["funding"] += f_cash
                    capital += f_cash

            # Update MAE / MFE on bar t
            bar_fav = (h_t - pos["entry"]) / pos["entry"] * 100.0 if comp else (pos["entry"] - l_t) / pos["entry"] * 100.0
            bar_adv = (l_t - pos["entry"]) / pos["entry"] * 100.0 if comp else (pos["entry"] - h_t) / pos["entry"] * 100.0
            pos["mfe_pct"] = max(pos["mfe_pct"], bar_fav)
            pos["mae_pct"] = min(pos["mae_pct"], bar_adv)

            # Liquidation check under A1_RISK_CORRECTED
            unrl_worst = (l_t - pos["entry"]) * pos["qty"] if comp else (pos["entry"] - h_t) * pos["qty"]
            mm_req = abs(pos["qty"] * pos["entry"]) * cfg.maintenance_margin_rate
            if cfg.risk_mode == "A1_RISK_CORRECTED" and (capital + unrl_worst) <= mm_req:
                counters["liquidations"] += 1
                _close_position(t, l_t if comp else h_t, "liquidation", taker_exit=True)
            else:
                sl_hit = (l_t <= pos["stop"]) if comp else (h_t >= pos["stop"])
                tp_hit = (h_t >= pos["alvo"]) if comp else (l_t <= pos["alvo"])
                trig_hit = (
                    pos["trig"] > 0 and ((h_t - pos["entry"]) >= pos["trig"] if comp else (pos["entry"] - l_t) >= pos["trig"])
                )

                if cfg.intrabar_mode == "conservative":
                    if sl_hit and (tp_hit or trig_hit):
                        counters["intrabar_ambiguity_bars"] += 1
                    if sl_hit:
                        lucro_trava = (pos["stop"] > pos["entry"]) if comp else (pos["stop"] < pos["entry"])
                        _close_position(t, pos["stop"], "trailing_stop" if lucro_trava else "stop", taker_exit=True)
                    elif tp_hit:
                        _close_position(t, pos["alvo"], "alvo", taker_exit=True)
                    else:
                        # Update trailing strictly after confirming SL didn't hit first
                        if pos["trig"] > 0 or pos["trailing_ativo"]:
                            ext_cand = h_t if comp else l_t
                            pos["extremo"] = max(pos["extremo"], ext_cand) if comp else min(pos["extremo"], ext_cand)
                            avanco = (pos["extremo"] - pos["entry"]) if comp else (pos["entry"] - pos["extremo"])
                            if pos["trig"] > 0 and avanco >= pos["trig"]:
                                pos["trailing_ativo"] = True
                            novo = None
                            if pos["trailing_ativo"] and pos["espaco"] > 0:
                                cand = pos["extremo"] - pos["espaco"] if comp else pos["extremo"] + pos["espaco"]
                                if (cand > pos["stop"]) if comp else (cand < pos["stop"]):
                                    novo = cand
                            if cfg.exit_policy == "P90_main_hidden_prot" and novo is None and pos["entry"] > 0:
                                av_pct = avanco / pos["entry"]
                                pcand = None
                                if av_pct >= 0.010:
                                    pcand = pos["extremo"] * (1.0 - 0.005) if comp else pos["extremo"] * (1.0 + 0.005)
                                elif av_pct >= 0.006:
                                    pcand = pos["entry"] * (1.0 + 0.001) if comp else pos["entry"] * (1.0 - 0.001)
                                if pcand is not None and ((pcand > pos["stop"]) if comp else (pcand < pos["stop"])):
                                    novo = pcand
                            if novo is not None:
                                pos["stop"] = novo
                        elif cfg.exit_policy == "LIVE" and pos["amplitude"] > 0:
                            ext_cand = h_t if comp else l_t
                            pos["extremo"] = max(pos["extremo"], ext_cand) if comp else min(pos["extremo"], ext_cand)
                            avanco = (pos["extremo"] - pos["entry"]) if comp else (pos["entry"] - pos["extremo"])
                            passos = int(avanco // pos["amplitude"])
                            if passos >= 2:
                                cand = (
                                    pos["entry"] + (passos - 1) * pos["amplitude"]
                                    if comp
                                    else pos["entry"] - (passos - 1) * pos["amplitude"]
                                )
                                if (cand > pos["stop"]) if comp else (cand < pos["stop"]):
                                    pos["stop"] = cand
                else:  # optimistic intrabar
                    if tp_hit:
                        _close_position(t, pos["alvo"], "alvo", taker_exit=True)
                    else:
                        if pos["trig"] > 0 or pos["trailing_ativo"]:
                            ext_cand = h_t if comp else l_t
                            pos["extremo"] = max(pos["extremo"], ext_cand) if comp else min(pos["extremo"], ext_cand)
                            avanco = (pos["extremo"] - pos["entry"]) if comp else (pos["entry"] - pos["extremo"])
                            if pos["trig"] > 0 and avanco >= pos["trig"]:
                                pos["trailing_ativo"] = True
                            novo = None
                            if pos["trailing_ativo"] and pos["espaco"] > 0:
                                cand = pos["extremo"] - pos["espaco"] if comp else pos["extremo"] + pos["espaco"]
                                if (cand > pos["stop"]) if comp else (cand < pos["stop"]):
                                    novo = cand
                            if novo is not None:
                                pos["stop"] = novo
                        if (l_t <= pos["stop"]) if comp else (h_t >= pos["stop"]):
                            lucro_trava = (pos["stop"] > pos["entry"]) if comp else (pos["stop"] < pos["entry"])
                            _close_position(t, pos["stop"], "trailing_stop" if lucro_trava else "stop", taker_exit=True)

        # Record MTM equity & exposure at close of bar t
        unrl_close = 0.0
        cur_notional = 0.0
        if pos is not None:
            comp = pos["side"] == "buy"
            unrl_close = (c_t - pos["entry"]) * pos["qty"] if comp else (pos["entry"] - c_t) * pos["qty"]
            cur_notional = pos["qty"] * c_t
        eq_now = max(0.0, capital + unrl_close)
        equity_curve.append(eq_now)
        exposure_ratios.append(cur_notional / max(eq_now, 1e-9) if eq_now > 0 else 0.0)
        eff_leverages.append(cur_notional / max(eq_now, 1e-9) if eq_now > 0 else 0.0)

        # 3. Reveal newly confirmed fractal pivot from index occ = t - j at bar t close
        occ = t - j
        if occ >= j:
            if is_top[occ]:
                confirmed_tops.append((occ, float(highs[occ])))
            if is_bot[occ]:
                confirmed_bots.append((occ, float(lows[occ])))

        # 4. Evaluate signal on closed bar t only when flat and no pending order
        if pos is not None or pending is not None or t + 1 >= n:
            continue

        now_s = float(ts_sec_arr[t])
        if now_s < cb_suspended_until:
            counters["signals_rejected_cb"] += 1
            continue

        # Daily loss limit: A1 includes unrealized MTM (= eq_now == capital when flat)
        if eq_now > 0 and pnl_dia <= -(eq_now * cfg.perda_diaria_max_pct / 100.0):
            counters["daily_loss_blocks"] += 1
            continue

        if not confirmed_tops or not confirmed_bots:
            continue
        top_occ, topo = confirmed_tops[-1]
        bot_occ, fundo = confirmed_bots[-1]
        if fundo >= topo:
            counters["invalid_channels_inverted"] += 1
            continue

        amplitude = topo - fundo
        amp_pct = (amplitude / topo) * 100.0
        if amp_pct < cfg.amplitude_min_pct:
            counters["vetoed_amp_min"] += 1
            continue
        if cfg.enforce_amplitude_max and amp_pct > cfg.amplitude_max_pct:
            counters["vetoed_amp_max"] += 1
            continue

        if cfg.atr_filtro_ativo:
            atr_val = float(atr_arr[t])
            if atr_val > 0 and not (cfg.fator_min_atr <= (amplitude / atr_val) <= cfg.fator_max_atr):
                counters["vetoed_atr"] += 1
                continue

        if cfg.ker_filtro_ativo and t + 1 >= cfg.ker_periodo + 1:
            seg = closes[t - cfg.ker_periodo + 1 : t + 1]
            disp = abs(float(seg[-1] - seg[0]))
            path = float(np.abs(np.diff(seg)).sum())
            ker = (disp / path) if path > 0 else 0.0
            if ker < cfg.ker_minimo:
                counters["vetoed_ker"] += 1
                continue

        # Classify trend regime (retrospective-free causal label at bar t)
        regime_trend = "SIDEWAYS"
        if len(confirmed_tops) >= 2 and len(confirmed_bots) >= 2:
            if confirmed_tops[-1][1] > confirmed_tops[-2][1] and confirmed_bots[-1][1] > confirmed_bots[-2][1]:
                regime_trend = "UP_TREND"
            elif confirmed_tops[-1][1] < confirmed_tops[-2][1] and confirmed_bots[-1][1] < confirmed_bots[-2][1]:
                regime_trend = "DOWN_TREND"
        atr_pct_now = float(atr_pct_s.iloc[t])
        regime_vol = "HIGH_VOL" if atr_pct_now >= float(atr_med_s[t]) else "LOW_VOL"

        ant = float(closes[t - 1])
        fech = c_t
        side: Optional[str] = None
        if cfg.use_structure_trend:
            if regime_trend == "UP_TREND":
                side = "buy"
            elif regime_trend == "DOWN_TREND":
                side = "sell"
            else:
                continue
        else:
            if ant <= topo < fech:
                side = "buy"
            elif ant >= fundo > fech:
                side = "sell"
            else:
                continue

        if side == "buy":
            nivel = topo if cfg.romper_no_canal else (topo + amplitude)
            rompeu = ant <= nivel < fech
            if not rompeu:
                continue
            alvos = [topo + amplitude * i for i in range(1, cfg.qtd_niveis + 1) if topo + amplitude * i > fech]
            if not alvos:
                alvos = [fech + amplitude * i for i in range(1, cfg.qtd_niveis)]
            alvo_1 = alvos[0]
            stop_struct = fech - abs(alvo_1 - fech) if cfg.stop_modo == "fora_caixinha" else (fundo - cfg.folga_stop * amplitude)
            counters["signals_long"] += 1
        else:
            nivel = fundo if cfg.romper_no_canal else (fundo - amplitude)
            rompeu = ant >= nivel > fech
            if not rompeu:
                continue
            alvos = [fundo - amplitude * i for i in range(1, cfg.qtd_niveis + 1) if fundo - amplitude * i < fech]
            if not alvos:
                alvos = [fech - amplitude * i for i in range(1, cfg.qtd_niveis)]
            alvo_1 = alvos[0]
            stop_struct = fech + abs(alvo_1 - fech) if cfg.stop_modo == "fora_caixinha" else (topo + cfg.folga_stop * amplitude)
            counters["signals_short"] += 1

        ch_key = (top_occ, bot_occ)
        channel_breakout_counts[ch_key] = channel_breakout_counts.get(ch_key, 0) + 1
        if channel_breakout_counts[ch_key] > 1:
            counters["repeated_channel_breakouts"] += 1
        last_channel_key = ch_key

        # MAX_STOP_PCT and R:R check (mirrors main.py lines 327-340 & core/risk.py)
        if cfg.max_stop_pct > 0:
            dist_struct_pct = abs(fech - stop_struct) / fech * 100.0
            if dist_struct_pct > cfg.max_stop_pct:
                counters["signals_rejected_max_stop"] += 1
                continue
        risco_d = abs(fech - stop_struct)
        ret_d = abs(alvo_1 - fech)
        if risco_d <= 0 or (ret_d / risco_d) < (cfg.rr_minimo * cfg.rr_tolerance):
            counters["signals_rejected_rr"] += 1
            continue

        # Sizing
        entry_ref = nivel if cfg.tipo_ordem == "LIMIT_RETESTE" else float(opens[t + 1])
        if cfg.risk_mode == "A0_ORIGINAL":
            qty_raw = eq_now * cfg.fracao_banca * cfg.leverage / max(entry_ref, 1e-9)
        else:
            # A1_RISK_CORRECTED: min of 1% risk net of expected costs, leverage ceiling, margin available
            risk_budget = eq_now * (cfg.risco_por_trade_pct / 100.0)
            stop_dist_frac = cfg.p90_stop_pct / 100.0 if cfg.exit_policy.startswith("P90") else (abs(entry_ref - stop_struct) / entry_ref)
            roundtrip_cost_frac = (cfg.maker_fee + cfg.taker_fee + cfg.slippage) if cfg.tipo_ordem == "LIMIT_RETESTE" else (2.0 * cfg.taker_fee + 2.0 * cfg.slippage)
            per_unit_loss = max(1e-9, entry_ref * (stop_dist_frac + roundtrip_cost_frac))
            qty_by_risk = risk_budget / per_unit_loss
            qty_by_lev = (eq_now * cfg.leverage) / max(entry_ref, 1e-9)
            qty_by_margin = (capital * 0.90 * cfg.leverage) / max(entry_ref, 1e-9)
            qty_raw = min(qty_by_risk, qty_by_lev, qty_by_margin)

        _, qty_q = _quantize_contracts(qty_raw, entry_ref, cfg)
        if qty_q <= 0:
            counters["signals_rejected_infeasible_lot"] += 1
            continue

        sig_payload = {
            "alvos": alvos,
            "stop_struct": stop_struct,
            "amplitude": amplitude,
            "regime_trend": regime_trend,
            "regime_vol": regime_vol,
        }

        if cfg.tipo_ordem == "MARKET":
            exec_px = float(opens[t + 1]) * (1.0 + cfg.slippage if side == "buy" else 1.0 - cfg.slippage)
            slip_u = abs(exec_px - float(opens[t + 1])) * qty_q
            fee_u = exec_px * qty_q * cfg.taker_fee
            counters["orders_emitted"] += 1
            counters["orders_filled"] += 1
            pos = _init_position(t + 1, side, exec_px, qty_q, fee_u, slip_u, sig_payload, 1, False)
            pending_markouts.append({"entry_bar": t + 1, "entry": exec_px, "side": side})
        else:
            counters["orders_emitted"] += 1
            pending = {
                "side": side,
                "nivel": nivel,
                "qty": qty_q,
                "signal_bar": t,
                "eligible_from": t + 1,
                "waited": 0,
                "fundo": fundo,
                "topo": topo,
                "sig": sig_payload,
            }

    return _compute_stats(
        equity_curve, trades, cfg, n, pos_bars, exposure_ratios, eff_leverages,
        counters, retest_diag, markouts, regime_stats,
    )


def run_buy_and_hold(df: pd.DataFrame, capital_usdt: float = 1000.0, fee_rate: float = 0.0006) -> Dict[str, Any]:
    """Spot unleveraged 1x Buy & Hold benchmark over identical timestamps."""
    closes = df["close"].to_numpy(dtype=np.float64)
    if len(closes) < 2:
        return {"net_return_pct": 0.0, "max_drawdown_pct": 0.0, "sharpe": 0.0, "equity_final": capital_usdt}
    c0 = closes[0]
    eq = capital_usdt * (1.0 - 2.0 * fee_rate) * (closes / c0)
    peak = np.maximum.accumulate(eq)
    dd = (eq - peak) / peak * 100.0
    step = 288
    sharpe = 0.0
    if len(eq) > step + 1:
        deq = eq[::step]
        dr = np.diff(deq) / np.maximum(deq[:-1], 1e-9)
        if dr.std(ddof=1) > 1e-12:
            sharpe = float(dr.mean() / dr.std(ddof=1) * math.sqrt(365.0))
    return {
        "equity_initial": round(capital_usdt, 4),
        "equity_final": round(float(eq[-1]), 4),
        "net_return_pct": round((float(eq[-1]) / capital_usdt - 1.0) * 100.0, 2),
        "max_drawdown_pct": round(float(dd.min()), 2),
        "sharpe": round(sharpe, 3),
        "leverage": 1.0,
        "funding_applicable": False,
        "exposure_pct": 100.0,
    }
