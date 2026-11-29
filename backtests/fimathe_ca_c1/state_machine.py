"""Canonical configuration, causal ATR, and finite-state machine for Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1)."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


class CycleState(str, Enum):
    """Canonical states plus explicit minimal auxiliary states."""

    AGUARDANDO_GATILHO_INICIAL = "AGUARDANDO_GATILHO_INICIAL"
    FORMANDO_CA = "FORMANDO_CA"
    AGUARDANDO_C1 = "AGUARDANDO_C1"
    AGUARDANDO_ENTRADA = "AGUARDANDO_ENTRADA"
    AGUARDANDO_RETORNO_CAIXA = "AGUARDANDO_RETORNO_CAIXA"
    ORDEM_PENDENTE_ENTRADA = "ORDEM_PENDENTE_ENTRADA"
    POSICIONADO = "POSICIONADO"
    POS_ENCERRAMENTO = "POS_ENCERRAMENTO"


@dataclass(frozen=True)
class FimatheConfig:
    """Deterministic configuration manifest for STRAT_FIMATHE_CA_C1_V1.

    All percentage/fraction fields have explicit fractional units unless noted:
    e.g., risk_pct=0.01 means 1.0% of account equity; taker_fee_pct=0.0006 means 0.06%.
    """

    # Identification
    strategy_id: str = "STRAT_FIMATHE_CA_C1_V1"
    strategy_name: str = "fimathe_ca_c1"
    backtester_version: str = "1.0.0"

    # Market
    exchange: str = "kucoinfutures"
    market_type: str = "futures"
    symbol: str = "SOL/USDT:USDT"
    timeframe: str = "5m"
    timezone: str = "UTC"

    # Operation
    mode: str = "ABERTURA_DIA"  # ABERTURA_DIA | TRES_SESSOES | PCM
    breakout_criterion: str = "FECHAMENTO_CANDLE"  # FECHAMENTO_CANDLE | TOQUE_NIVEL
    daily_anchor_utc: str = "00:00"
    session_anchors_utc: Tuple[str, ...] = ("00:00", "08:00", "13:00")
    session_names: Tuple[str, ...] = ("ASIA", "LONDRES", "NOVA_YORK")
    initial_target: str = "TP_1"  # TP_1 | TP_2
    expire_unentered_on_next_trigger: bool = True
    m15_fallback_enabled: bool = False

    # Geometry
    ca_candles: int = 4
    c1_height_multiplier: float = 1.0
    box_height_multiplier: float = 2.0
    sl_buffer_h_fraction: float = 0.05
    tp_shrink_box_fraction: float = 0.05

    # Kid Bengala (anomalous candle / excessive extension guard)
    kid_bengala_enabled: bool = True
    atr_period: int = 14
    max_candle_atr_mult: float = 2.5
    max_breakout_extension: float = 0.35
    opening_action: str = "RESTART_AFTER_ANOMALOUS_CANDLE"
    breakout_action: str = "ESPERAR_RETORNO_CAIXA"  # ESPERAR_RETORNO_CAIXA | CRIAR_NOVO_CANAL | ABORTAR_CICLO

    # Flip (Virada de mão)
    flip_on_stop: str = "DESATIVADO"  # DESATIVADO | ATIVO | ATIVO_TAKE_1_EMPATE
    flip_on_post_take: str = "DESATIVADO"  # DESATIVADO | ATIVO
    max_flips: int = 1

    # Filters
    classic_50_percent: str = "DESATIVADO"

    # Risk management
    initial_capital_usdt: float = 1000.0
    risk_pct: float = 0.01
    max_concurrent_positions: int = 3
    max_concurrent_risk_pct: float = 0.03
    max_leverage: float = 5.0

    # Execution & KuCoin Futures contract specs (SOLUSDTM verified)
    real_trading_enabled: bool = False
    maker_fee_pct: float = 0.0002
    taker_fee_pct: float = 0.0006
    baseline_slippage_pct: float = 0.0001
    half_spread_pct: float = 0.00005
    funding_enabled: bool = True
    contract_size: float = 0.1
    step_size_contracts: float = 1.0
    min_contracts: float = 1.0
    tick_size: float = 0.001
    min_order_notional_usdt: float = 5.0
    maintenance_margin_rate: float = 0.007
    intrabar_resolution: str = "CONSERVATIVE_SL_FIRST"  # CONSERVATIVE_SL_FIRST | OPTIMISTIC_TP_FIRST
    tp_execution_mode: str = "TAKER_CONSERVATIVE"  # TAKER_CONSERVATIVE | MAKER_PENETRATION
    seed: int = 42

    def __post_init__(self) -> None:
        if self.real_trading_enabled:
            raise ValueError("real_trading_enabled must remain False in Phase 1 research.")
        if self.mode not in ("ABERTURA_DIA", "TRES_SESSOES", "PCM"):
            raise ValueError(f"Unsupported mode: {self.mode}")
        if self.breakout_criterion not in ("FECHAMENTO_CANDLE", "TOQUE_NIVEL"):
            raise ValueError(f"Unsupported breakout_criterion: {self.breakout_criterion}")
        if self.initial_target not in ("TP_1", "TP_2"):
            raise ValueError(f"Unsupported initial_target: {self.initial_target}")
        if self.opening_action not in ("RESTART_AFTER_ANOMALOUS_CANDLE",):
            raise ValueError(f"Unsupported opening_action: {self.opening_action}")
        if self.breakout_action not in ("ESPERAR_RETORNO_CAIXA", "CRIAR_NOVO_CANAL", "ABORTAR_CICLO"):
            raise ValueError(f"Unsupported breakout_action: {self.breakout_action}")
        if self.flip_on_stop not in ("DESATIVADO", "ATIVO", "ATIVO_TAKE_1_EMPATE"):
            raise ValueError(f"Unsupported flip_on_stop: {self.flip_on_stop}")
        if self.flip_on_post_take not in ("DESATIVADO", "ATIVO"):
            raise ValueError(f"Unsupported flip_on_post_take: {self.flip_on_post_take}")
        if self.classic_50_percent != "DESATIVADO":
            raise ValueError("classic_50_percent must remain DESATIVADO in Phase 1.")
        if self.mode == "PCM":
            if self.initial_target != "TP_1":
                raise ValueError("PCM mode strictly enforces initial_target == 'TP_1'.")
            if self.flip_on_stop != "DESATIVADO" or self.flip_on_post_take != "DESATIVADO":
                raise ValueError("PCM mode strictly prohibits flips.")
        if self.ca_candles != 4:
            raise ValueError("Canonical CA formation requires ca_candles == 4.")
        if abs(self.c1_height_multiplier - 1.0) > 1e-12 or abs(self.box_height_multiplier - 2.0) > 1e-12:
            raise ValueError("Canonical box geometry requires c1=1.0 and box_height=2.0*H.")
        if len(self.session_anchors_utc) != len(self.session_names):
            raise ValueError("session_anchors_utc and session_names must have equal length.")
        if self.risk_pct <= 0.0 or self.max_concurrent_risk_pct < self.risk_pct:
            raise ValueError("Invalid risk_pct or max_concurrent_risk_pct.")
        if self.max_leverage < 1.0:
            raise ValueError("max_leverage must be >= 1.0.")
        if self.intrabar_resolution not in ("CONSERVATIVE_SL_FIRST", "OPTIMISTIC_TP_FIRST"):
            raise ValueError(f"Unsupported intrabar_resolution: {self.intrabar_resolution}")
        if self.tp_execution_mode not in ("TAKER_CONSERVATIVE", "MAKER_PENETRATION"):
            raise ValueError(f"Unsupported tp_execution_mode: {self.tp_execution_mode}")

    def to_manifest_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["session_anchors_utc"] = list(self.session_anchors_utc)
        d["session_names"] = list(self.session_names)
        return d

    def config_hash(self) -> str:
        payload = json.dumps(self.to_manifest_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def compute_causal_atr(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    period: int = 14,
) -> np.ndarray:
    """Compute rolling simple ATR(period); bar t uses only bars <= t, so Kid Bengala at bar t reads atr[t-1]."""
    n = len(highs)
    if n == 0:
        return np.array([], dtype=np.float64)
    prev_close = np.empty(n, dtype=np.float64)
    prev_close[0] = closes[0]
    prev_close[1:] = closes[:-1]
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - prev_close), np.abs(lows - prev_close)),
    )
    tr[0] = highs[0] - lows[0]
    return pd.Series(tr).rolling(window=period, min_periods=period).mean().to_numpy(dtype=np.float64)


@dataclass(frozen=True)
class Candle:
    bar_idx: int
    timestamp: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    volume: float

    def is_valid(self) -> bool:
        vals = (self.open, self.high, self.low, self.close, self.volume)
        if not all(math.isfinite(v) for v in vals):
            return False
        if self.high < self.low:
            return False
        if self.high < max(self.open, self.close) - 1e-12:
            return False
        if self.low > min(self.open, self.close) + 1e-12:
            return False
        if self.volume < 0.0:
            return False
        return True

    @property
    def range(self) -> float:
        return self.high - self.low


@dataclass(frozen=True)
class ChannelBox:
    ca_high: float
    ca_low: float
    h: float
    c1_dir: str  # UP | DOWN
    c1_bar_idx: int
    c1_ts: pd.Timestamp
    box_top: float
    box_bottom: float
    box_height: float
    ca_start_ts: pd.Timestamp
    ca_end_ts: pd.Timestamp
    atr_at_c1: Optional[float]


@dataclass(frozen=True)
class PendingOrder:
    session_id: str
    cycle_id: int
    side: str  # LONG | SHORT
    signal_bar_idx: int
    signal_ts: pd.Timestamp
    sl_price: float
    tp1_price: float
    tp2_price: float
    target_mode: str  # TP_1 | TP_2
    box: Optional[ChannelBox]
    is_continuity: Optional[bool]
    extension_frac: float
    is_flip: bool = False
    flip_mode: str = "DESATIVADO"


class FimatheCycleMachine:
    """Canonical Fimathe CA+C1 finite-state machine shared across ABERTURA_DIA, TRES_SESSOES, and PCM."""

    def __init__(self, cfg: FimatheConfig, session_id: str = "MAIN") -> None:
        self.cfg = cfg
        self.session_id = session_id
        self.state: CycleState = CycleState.AGUARDANDO_GATILHO_INICIAL
        self.cycle_id: int = 0
        self.flips_used: int = 0

        self.trigger_ts: Optional[pd.Timestamp] = None
        self.ca_buffer: List[Candle] = []
        self.ca_high: Optional[float] = None
        self.ca_low: Optional[float] = None
        self.h: Optional[float] = None
        self.box: Optional[ChannelBox] = None
        self.pending_order: Optional[PendingOrder] = None

        # Structural counters
        self.canais_formados: int = 0
        self.canais_invalidos: int = 0
        self.c1_superior: int = 0
        self.c1_inferior: int = 0
        self.rompimento_continuidade: int = 0
        self.rompimento_contrario: int = 0
        self.ciclos_sem_entrada: int = 0
        self.retornos_caixa: int = 0
        self.kid_bengala_formacao: int = 0
        self.kid_bengala_entrada: int = 0
        self.bars_to_c1_list: List[int] = []
        self.bars_to_entry_list: List[int] = []
        self.ca_h_list: List[float] = []
        self.ca_h_pct_list: List[float] = []
        self._ca_done_bar_idx: Optional[int] = None

    def _reset_cycle_geometry(self) -> None:
        self.ca_buffer = []
        self.ca_high = None
        self.ca_low = None
        self.h = None
        self.box = None
        self.pending_order = None
        self.flips_used = 0
        self._ca_done_bar_idx = None

    def on_trigger(self, bar_idx: int, ts: pd.Timestamp) -> bool:
        """Start a new operational cycle on a temporal trigger (day or session open).

        Does NOT arbitrarily close an active position or pending order.
        """
        if self.state in (CycleState.POSICIONADO, CycleState.ORDEM_PENDENTE_ENTRADA):
            return False

        if self.state in (
            CycleState.FORMANDO_CA,
            CycleState.AGUARDANDO_C1,
            CycleState.AGUARDANDO_ENTRADA,
            CycleState.AGUARDANDO_RETORNO_CAIXA,
        ):
            if not self.cfg.expire_unentered_on_next_trigger:
                return False
            self.ciclos_sem_entrada += 1

        self.cycle_id += 1
        self.trigger_ts = ts
        self._reset_cycle_geometry()
        self.state = CycleState.FORMANDO_CA
        return True

    def _is_atr_anomalous(self, candle: Candle, atr_prev: Optional[float]) -> bool:
        if not self.cfg.kid_bengala_enabled:
            return False
        if atr_prev is None or not math.isfinite(atr_prev) or atr_prev <= 0.0:
            return False
        return candle.range > self.cfg.max_candle_atr_mult * atr_prev

    def _compute_sl_tp(self, side: str, box: ChannelBox) -> Tuple[float, float, float]:
        h = box.h
        box_h = box.box_height
        sl_buffer = self.cfg.sl_buffer_h_fraction * h
        tp_shrink = self.cfg.tp_shrink_box_fraction * box_h
        if side == "LONG":
            sl = box.box_bottom - sl_buffer
            tp1 = box.box_top + 2.0 * h - tp_shrink
            tp2 = box.box_top + 4.0 * h - tp_shrink
        else:
            sl = box.box_top + sl_buffer
            tp1 = box.box_bottom - 2.0 * h + tp_shrink
            tp2 = box.box_bottom - 4.0 * h + tp_shrink
        return sl, tp1, tp2

    def _process_ca_formation(self, candle: Candle, atr_prev: Optional[float]) -> None:
        if not candle.is_valid():
            self.canais_invalidos += 1
            self._reset_cycle_geometry()
            self.state = CycleState.POS_ENCERRAMENTO
            return

        if self._is_atr_anomalous(candle, atr_prev):
            self.kid_bengala_formacao += 1
            if self.cfg.opening_action == "RESTART_AFTER_ANOMALOUS_CANDLE":
                self.ca_buffer = []
                return

        self.ca_buffer.append(candle)
        if len(self.ca_buffer) < self.cfg.ca_candles:
            return

        ca_high = max(c.high for c in self.ca_buffer)
        ca_low = min(c.low for c in self.ca_buffer)
        h = ca_high - ca_low
        if not math.isfinite(h) or h <= 0.0 or ca_low <= 0.0:
            self.canais_invalidos += 1
            self._reset_cycle_geometry()
            self.state = CycleState.POS_ENCERRAMENTO
            return

        self.ca_high = ca_high
        self.ca_low = ca_low
        self.h = h
        self._ca_done_bar_idx = candle.bar_idx
        self.canais_formados += 1
        self.ca_h_list.append(h)
        mid = 0.5 * (ca_high + ca_low)
        self.ca_h_pct_list.append((h / mid) * 100.0 if mid > 0 else 0.0)
        self.state = CycleState.AGUARDANDO_C1

    def on_bar_close(self, candle: Candle, atr_prev: Optional[float]) -> Optional[PendingOrder]:
        """Advance state machine strictly at bar close using completed OHLCV and causal ATR[t-1]."""
        if self.state in (
            CycleState.AGUARDANDO_GATILHO_INICIAL,
            CycleState.POS_ENCERRAMENTO,
            CycleState.POSICIONADO,
            CycleState.ORDEM_PENDENTE_ENTRADA,
        ):
            return None

        if self.state == CycleState.FORMANDO_CA:
            self._process_ca_formation(candle, atr_prev)
            return None

        if not candle.is_valid():
            return None

        if self.state == CycleState.AGUARDANDO_C1:
            assert self.ca_high is not None and self.ca_low is not None and self.h is not None
            c1_dir: Optional[str] = None
            if candle.close > self.ca_high:
                c1_dir = "UP"
                box_top = self.ca_high + self.cfg.c1_height_multiplier * self.h
                box_bottom = self.ca_low
                self.c1_superior += 1
            elif candle.close < self.ca_low:
                c1_dir = "DOWN"
                box_top = self.ca_high
                box_bottom = self.ca_low - self.cfg.c1_height_multiplier * self.h
                self.c1_inferior += 1
            else:
                return None

            box_height = box_top - box_bottom
            if abs(box_height - self.cfg.box_height_multiplier * self.h) > 1e-8:
                raise AssertionError(
                    f"Box height invariant violated: got {box_height}, expected {2.0 * self.h}"
                )

            self.box = ChannelBox(
                ca_high=self.ca_high,
                ca_low=self.ca_low,
                h=self.h,
                c1_dir=c1_dir,
                c1_bar_idx=candle.bar_idx,
                c1_ts=candle.timestamp,
                box_top=box_top,
                box_bottom=box_bottom,
                box_height=box_height,
                ca_start_ts=self.ca_buffer[0].timestamp,
                ca_end_ts=self.ca_buffer[-1].timestamp,
                atr_at_c1=atr_prev if (atr_prev is not None and math.isfinite(atr_prev)) else None,
            )
            if self._ca_done_bar_idx is not None:
                self.bars_to_c1_list.append(candle.bar_idx - self._ca_done_bar_idx)
            self.state = CycleState.AGUARDANDO_ENTRADA
            # Causal convention 5.1: C1 establishment bar cannot also trigger entry.
            return None

        if self.state == CycleState.AGUARDANDO_RETORNO_CAIXA:
            assert self.box is not None
            if self.box.box_bottom <= candle.close <= self.box.box_top:
                self.retornos_caixa += 1
                self.state = CycleState.AGUARDANDO_ENTRADA
            return None

        if self.state == CycleState.AGUARDANDO_ENTRADA:
            assert self.box is not None
            if candle.bar_idx <= self.box.c1_bar_idx:
                return None

            side: Optional[str] = None
            extension_frac = 0.0
            if candle.close > self.box.box_top:
                side = "LONG"
                extension_frac = (candle.close - self.box.box_top) / self.box.box_height
            elif candle.close < self.box.box_bottom:
                side = "SHORT"
                extension_frac = (self.box.box_bottom - candle.close) / self.box.box_height
            else:
                return None

            atr_anom = self._is_atr_anomalous(candle, atr_prev)
            ext_anom = self.cfg.kid_bengala_enabled and (extension_frac > self.cfg.max_breakout_extension)
            if atr_anom or ext_anom:
                self.kid_bengala_entrada += 1
                if self.cfg.breakout_action == "ESPERAR_RETORNO_CAIXA":
                    self.state = CycleState.AGUARDANDO_RETORNO_CAIXA
                elif self.cfg.breakout_action == "CRIAR_NOVO_CANAL":
                    # Section 5.4: anomalous breakout candle IS included as candle 1 of 4
                    self.cycle_id += 1
                    self.trigger_ts = candle.timestamp
                    self._reset_cycle_geometry()
                    self.state = CycleState.FORMANDO_CA
                    self.ca_buffer.append(candle)
                elif self.cfg.breakout_action == "ABORTAR_CICLO":
                    self.ciclos_sem_entrada += 1
                    self._reset_cycle_geometry()
                    self.state = CycleState.POS_ENCERRAMENTO
                return None

            is_cont = (self.box.c1_dir == "UP" and side == "LONG") or (
                self.box.c1_dir == "DOWN" and side == "SHORT"
            )
            if is_cont:
                self.rompimento_continuidade += 1
            else:
                self.rompimento_contrario += 1
            self.bars_to_entry_list.append(candle.bar_idx - self.box.c1_bar_idx)

            sl, tp1, tp2 = self._compute_sl_tp(side, self.box)
            order = PendingOrder(
                session_id=self.session_id,
                cycle_id=self.cycle_id,
                side=side,
                signal_bar_idx=candle.bar_idx,
                signal_ts=candle.timestamp,
                sl_price=sl,
                tp1_price=tp1,
                tp2_price=tp2,
                target_mode=self.cfg.initial_target,
                box=self.box,
                is_continuity=is_cont,
                extension_frac=extension_frac,
                is_flip=False,
                flip_mode="DESATIVADO",
            )
            self.pending_order = order
            self.state = CycleState.ORDEM_PENDENTE_ENTRADA
            return order

        return None

    def on_entry_filled(self) -> None:
        if self.state != CycleState.ORDEM_PENDENTE_ENTRADA:
            raise RuntimeError(f"Cannot fill entry in state {self.state}")
        self.pending_order = None
        self.state = CycleState.POSICIONADO

    def on_entry_rejected(self, bar_candle: Optional[Candle] = None, atr_prev: Optional[float] = None) -> None:
        self.pending_order = None
        if self.cfg.mode == "PCM":
            self.cycle_id += 1
            self._reset_cycle_geometry()
            self.state = CycleState.FORMANDO_CA
            if bar_candle is not None:
                self.trigger_ts = bar_candle.timestamp
                self._process_ca_formation(bar_candle, atr_prev)
        else:
            self._reset_cycle_geometry()
            self.state = CycleState.POS_ENCERRAMENTO

    def on_position_closed(
        self,
        exit_candle: Candle,
        exit_reason: str,
        atr_prev: Optional[float],
    ) -> Optional[PendingOrder]:
        """Handle transition after position exit; enforces PCM causal candle-1 rule and optional flips."""
        if self.cfg.mode == "PCM":
            # Flips prohibited; exit candle closes and becomes candle 1 of 4 for new CA
            self.cycle_id += 1
            self.trigger_ts = exit_candle.timestamp
            self._reset_cycle_geometry()
            self.state = CycleState.FORMANDO_CA
            self._process_ca_formation(exit_candle, atr_prev)
            return None

        should_flip = False
        target_mode = self.cfg.initial_target
        flip_mode = "DESATIVADO"

        if exit_reason == "SL" and self.cfg.flip_on_stop != "DESATIVADO" and self.flips_used < self.cfg.max_flips:
            should_flip = True
            flip_mode = self.cfg.flip_on_stop
            if flip_mode == "ATIVO_TAKE_1_EMPATE":
                target_mode = "TP_1"
        elif exit_reason in ("TP1", "TP2") and self.cfg.flip_on_post_take == "ATIVO" and self.flips_used < self.cfg.max_flips:
            should_flip = True
            flip_mode = "ATIVO"

        if should_flip and self.box is not None:
            # Flip uses opposite side to the closed position; caller passes closed_side or infers from exit_reason.
            # Wait: we pass closed_side via helper or infer? Let's accept closed_side explicitly or store last_side!
            raise RuntimeError("Use on_position_closed_with_side when flips may be active.")

        self._reset_cycle_geometry()
        self.state = CycleState.POS_ENCERRAMENTO
        return None

    def on_position_closed_with_side(
        self,
        closed_side: str,
        exit_candle: Candle,
        exit_reason: str,
        atr_prev: Optional[float],
    ) -> Optional[PendingOrder]:
        """Handle transition after position exit with explicit closed_side for flip construction."""
        if self.cfg.mode == "PCM":
            return self.on_position_closed(exit_candle, exit_reason, atr_prev)

        should_flip = False
        target_mode = self.cfg.initial_target
        flip_mode = "DESATIVADO"

        if exit_reason == "SL" and self.cfg.flip_on_stop != "DESATIVADO" and self.flips_used < self.cfg.max_flips:
            should_flip = True
            flip_mode = self.cfg.flip_on_stop
            if flip_mode == "ATIVO_TAKE_1_EMPATE":
                target_mode = "TP_1"
        elif exit_reason in ("TP1", "TP2") and self.cfg.flip_on_post_take == "ATIVO" and self.flips_used < self.cfg.max_flips:
            should_flip = True
            flip_mode = "ATIVO"

        if should_flip and self.box is not None:
            opp_side = "SHORT" if closed_side == "LONG" else "LONG"
            sl, tp1, tp2 = self._compute_sl_tp(opp_side, self.box)
            self.flips_used += 1
            order = PendingOrder(
                session_id=self.session_id,
                cycle_id=self.cycle_id,
                side=opp_side,
                signal_bar_idx=exit_candle.bar_idx,
                signal_ts=exit_candle.timestamp,
                sl_price=sl,
                tp1_price=tp1,
                tp2_price=tp2,
                target_mode=target_mode,
                box=self.box,
                is_continuity=None,
                extension_frac=0.0,
                is_flip=True,
                flip_mode=flip_mode,
            )
            self.pending_order = order
            self.state = CycleState.ORDEM_PENDENTE_ENTRADA
            return order

        self._reset_cycle_geometry()
        self.state = CycleState.POS_ENCERRAMENTO
        return None
