"""Phase 14.4: Conservative Order Queue Simulation & Counterfactual Models (No FIFO Assumption)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MODEL_NAMES = (
    "penetration",
    "sufficient_volume",
    "volume_ahead",
    "adverse_queue",
)


def _visible_depth_at_price(
    book_side: Optional[Dict[float, float]],
    price: float,
    tol: float = 0.00051,
) -> float:
    if not book_side:
        return 0.0
    if price in book_side:
        return float(book_side[price])
    total = 0.0
    for px, sz in book_side.items():
        if abs(float(px) - price) <= tol:
            total += float(sz)
    return total


def _init_model_state(capital_usdt: float) -> Dict[str, Any]:
    return {
        "capital_initial": capital_usdt,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "equity_mtm": capital_usdt,
        "fees_paid": 0.0,
        "open_slots": {},
        "pending_orders": {},
        "completed_cycles": 0,
        "fills_total": 0,
        "partial_fills": 0,
        "maker_fills": 0,
        "taker_fills": 0,
        "orders_eligible": 0,
        "orders_canceled": 0,
        "post_only_rejected": 0,
        "qty_filled": 0.0,
        "pending_markouts": [],
        "elapsed_markout_5m_pct": [],
        "fill_latencies_ms": [],
        "active_plan_id": None,
    }


class CounterfactualShadowTracker:
    """
    Maintains strictly isolated states for 4 conservative queue/fill models per Shadow:
      1) penetration       : strict price penetration beyond limit price (no touch fills)
      2) sufficient_volume : cumulative trade volume >= order qty at/through price (allows partials)
      3) volume_ahead      : tracks conservative queue_ahead = visible L2 depth at creation, decremented
                           by traded volume & depth shrinkage (never assumes FIFO priority)
      4) adverse_queue     : requires 1.5x queue_ahead + strict price penetration for passive fills
    Also enforces:
      - Causal timestamp check (`tr_ts_ms > order.created_ts_ms`).
      - Single consumption of each trade's quantity across orders within the same model.
    """

    def __init__(self, adverse_mult: float = 1.5) -> None:
        self.adverse_mult = adverse_mult

    @staticmethod
    def ensure_models(sh: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        models = sh.setdefault("counterfactual_models", {})
        cap = float(sh.get("capital_initial", 100.0))
        for mname in MODEL_NAMES:
            if mname not in models:
                models[mname] = _init_model_state(cap)
        return models

    def sync_and_evaluate(
        self,
        sh: Dict[str, Any],
        *,
        active_dir: Optional[str],
        active_plan: Optional[Dict[str, Any]],
        draining: bool,
        trades: List[Dict[str, Any]],
        now_ts_ms: int,
        mark_px: float,
        best_bid: Optional[float],
        best_ask: Optional[float],
        bids_book: Optional[Dict[float, float]],
        asks_book: Optional[Dict[float, float]],
        contract_size: float,
        min_contracts: float,
        min_order_notional_usdt: float,
        maker_fee: float,
        taker_fee: float,
        quantize_fn: Any,
        hard_stop_triggered: bool = False,
        hard_stop_px: Optional[float] = None,
        suspend_depth_models: bool = False,
    ) -> Dict[str, Any]:
        """Update all 4 isolated counterfactual models on the exact same market events."""
        models = self.ensure_models(sh)
        sorted_trades = sorted(trades, key=lambda t: (int(t.get("timestamp", 0)), str(t.get("id", ""))))

        summary: Dict[str, Any] = {}
        for mname in MODEL_NAMES:
            mst = models[mname]
            for k_def, v_def in (("orders_eligible", 0), ("orders_canceled", 0), ("post_only_rejected", 0), ("qty_filled", 0.0)):
                mst.setdefault(k_def, v_def)
            mst.setdefault("pending_markouts", [])
            mst.setdefault("elapsed_markout_5m_pct", [])

            # Evaluate strictly causal elapsed 5m markouts
            rem_mo = []
            for m_item in mst["pending_markouts"]:
                if now_ts_ms >= int(m_item["entry_ts_ms"]) + 300_000 and mark_px > 0:
                    ep = float(m_item["price"])
                    ret = ((mark_px - ep) / ep * 100.0) if m_item["dir"] == "LONG" else ((ep - mark_px) / ep * 100.0)
                    mst["elapsed_markout_5m_pct"].append(round(ret, 4))
                    if len(mst["elapsed_markout_5m_pct"]) > 200:
                        mst["elapsed_markout_5m_pct"] = mst["elapsed_markout_5m_pct"][-200:]
                else:
                    rem_mo.append(m_item)
            mst["pending_markouts"] = rem_mo

            if active_plan is None or active_dir is None:
                mst["orders_canceled"] = int(mst.get("orders_canceled", 0)) + len(mst.get("pending_orders", {}))
                mst["pending_orders"] = {}
                mst["open_slots"] = {}
                mst["active_plan_id"] = None
                mst["unrealized_pnl"] = 0.0
                mst["equity_mtm"] = round(mst["capital_initial"] + mst["realized_pnl"], 4)
                summary[mname] = self._summarize_model(mst)
                continue

            plan_id = f"{active_dir}_{active_plan.get('lower_price')}_{active_plan.get('upper_price')}_{active_plan.get('num_levels')}"
            if hard_stop_triggered and hard_stop_px is not None:
                for pos in mst["open_slots"].values():
                    q = float(pos["qty"])
                    epx = float(pos["entry_price"])
                    gross = q * (hard_stop_px - epx) if active_dir == "LONG" else q * (epx - hard_stop_px)
                    fee = q * hard_stop_px * taker_fee
                    mst["realized_pnl"] += gross - fee
                    mst["fees_paid"] += fee
                    mst["taker_fills"] += 1
                    mst["fills_total"] += 1
                    mst["qty_filled"] = round(float(mst.get("qty_filled", 0.0)) + q, 8)
                mst["orders_canceled"] = int(mst.get("orders_canceled", 0)) + len(mst.get("pending_orders", {}))
                mst["open_slots"] = {}
                mst["pending_orders"] = {}
                mst["unrealized_pnl"] = 0.0
                mst["equity_mtm"] = round(mst["capital_initial"] + mst["realized_pnl"], 4)
                summary[mname] = self._summarize_model(mst)
                continue

            if mst.get("active_plan_id") != plan_id and not mst["open_slots"]:
                mst["active_plan_id"] = plan_id
                mst["orders_canceled"] = int(mst.get("orders_canceled", 0)) + len(mst.get("pending_orders", {}))
                mst["pending_orders"] = {}

            if suspend_depth_models and mname in ("volume_ahead", "adverse_queue"):
                # Book inconsistent: suspend depth-dependent simulation while preserving MTM & stops
                unr = 0.0
                for pos in mst["open_slots"].values():
                    q = float(pos["qty"])
                    epx = float(pos["entry_price"])
                    unr += q * (mark_px - epx) if active_dir == "LONG" else q * (epx - mark_px)
                mst["unrealized_pnl"] = round(unr, 4)
                mst["equity_mtm"] = round(mst["capital_initial"] + mst["realized_pnl"] + unr, 4)
                summary[mname] = self._summarize_model(mst)
                summary[mname]["suspended_book_inconsistent"] = True
                continue

            self._sync_model_orders(
                mst,
                mname=mname,
                active_dir=active_dir,
                active_plan=active_plan,
                draining=draining,
                now_ts_ms=now_ts_ms,
                best_bid=best_bid,
                best_ask=best_ask,
                bids_book=bids_book,
                asks_book=asks_book,
                contract_size=contract_size,
                min_contracts=min_contracts,
                min_order_notional_usdt=min_order_notional_usdt,
                quantize_fn=quantize_fn,
            )

            self._process_trades_for_model(
                mst,
                mname=mname,
                active_dir=active_dir,
                sorted_trades=sorted_trades,
                bids_book=bids_book,
                asks_book=asks_book,
                contract_size=contract_size,
                min_contracts=min_contracts,
                maker_fee=maker_fee,
            )

            self._sync_model_orders(
                mst,
                mname=mname,
                active_dir=active_dir,
                active_plan=active_plan,
                draining=draining,
                now_ts_ms=now_ts_ms,
                best_bid=best_bid,
                best_ask=best_ask,
                bids_book=bids_book,
                asks_book=asks_book,
                contract_size=contract_size,
                min_contracts=min_contracts,
                min_order_notional_usdt=min_order_notional_usdt,
                quantize_fn=quantize_fn,
            )

            unr = 0.0
            for pos in mst["open_slots"].values():
                q = float(pos["qty"])
                epx = float(pos["entry_price"])
                unr += q * (mark_px - epx) if active_dir == "LONG" else q * (epx - mark_px)
            mst["unrealized_pnl"] = round(unr, 4)
            mst["equity_mtm"] = round(mst["capital_initial"] + mst["realized_pnl"] + unr, 4)
            summary[mname] = self._summarize_model(mst)

        return summary

    def _sync_model_orders(
        self,
        mst: Dict[str, Any],
        *,
        mname: str,
        active_dir: str,
        active_plan: Dict[str, Any],
        draining: bool,
        now_ts_ms: int,
        best_bid: Optional[float],
        best_ask: Optional[float],
        bids_book: Optional[Dict[float, float]],
        asks_book: Optional[Dict[float, float]],
        contract_size: float,
        min_contracts: float,
        min_order_notional_usdt: float,
        quantize_fn: Any,
    ) -> None:
        levels = active_plan["levels"]
        notional_slot = float(active_plan["notional_per_grid_usdt"])
        slots_map = mst["open_slots"]
        pending = mst["pending_orders"]
        desired = set()

        def _init_queue(side: str, px: float) -> float:
            book_side = bids_book if side == "buy" else asks_book
            vis_contracts = _visible_depth_at_price(book_side, px)
            vis_qty = max(0.0, vis_contracts * contract_size)
            return vis_qty * self.adverse_mult if mname == "adverse_queue" else vis_qty

        for skey, pos in slots_map.items():
            idx = int(skey)
            okey = f"out_{idx}"
            desired.add(okey)
            if okey not in pending:
                exit_px = float(levels[idx + 1]) if active_dir == "LONG" else float(levels[idx])
                side = "sell" if active_dir == "LONG" else "buy"
                crosses = (side == "sell" and best_bid is not None and exit_px <= best_bid) or (
                    side == "buy" and best_ask is not None and exit_px >= best_ask
                )
                if crosses:
                    mst["post_only_rejected"] = int(mst.get("post_only_rejected", 0)) + 1
                    continue  # Simulated post-only policy: do not submit crossing passive order
                mst["orders_eligible"] = int(mst.get("orders_eligible", 0)) + 1
                pending[okey] = {
                    "order_id": okey,
                    "action": "exit",
                    "slot": idx,
                    "side": side,
                    "price": exit_px,
                    "qty": float(pos["qty"]),
                    "filled_qty": 0.0,
                    "created_ts_ms": int(pos.get("entry_ts_ms", now_ts_ms)),
                    "queue_ahead": _init_queue(side, exit_px),
                    "last_book_depth": _visible_depth_at_price(bids_book if side == "buy" else asks_book, exit_px) * contract_size,
                }

        if not draining:
            for i in range(len(levels) - 1):
                skey = str(i)
                if skey in slots_map:
                    continue
                in_px = float(levels[i]) if active_dir == "LONG" else float(levels[i + 1])
                side = "buy" if active_dir == "LONG" else "sell"
                crosses = (side == "buy" and best_ask is not None and in_px >= best_ask) or (
                    side == "sell" and best_bid is not None and in_px <= best_bid
                )
                if crosses:
                    mst["post_only_rejected"] = int(mst.get("post_only_rejected", 0)) + 1
                    continue  # Simulated post-only guard for grid initialization/entry
                qty = quantize_fn(notional_slot, in_px, contract_size, min_contracts, min_order_notional_usdt)
                if qty <= 0.0:
                    continue
                okey = f"in_{i}"
                desired.add(okey)
                if okey not in pending:
                    mst["orders_eligible"] = int(mst.get("orders_eligible", 0)) + 1
                    pending[okey] = {
                        "order_id": okey,
                        "action": "entry",
                        "slot": i,
                        "side": side,
                        "price": in_px,
                        "qty": qty,
                        "filled_qty": 0.0,
                        "created_ts_ms": now_ts_ms,
                        "queue_ahead": _init_queue(side, in_px),
                        "last_book_depth": _visible_depth_at_price(bids_book if side == "buy" else asks_book, in_px) * contract_size,
                    }

        for old_k in list(pending.keys()):
            if old_k not in desired:
                pending.pop(old_k, None)
                mst["orders_canceled"] = int(mst.get("orders_canceled", 0)) + 1

    def _process_trades_for_model(
        self,
        mst: Dict[str, Any],
        *,
        mname: str,
        active_dir: str,
        sorted_trades: List[Dict[str, Any]],
        bids_book: Optional[Dict[float, float]],
        asks_book: Optional[Dict[float, float]],
        contract_size: float,
        min_contracts: float,
        maker_fee: float,
    ) -> None:
        pending = mst["pending_orders"]
        slots_map = mst["open_slots"]
        min_step_qty = min_contracts * contract_size

        # Adjust queue_ahead from observed L2 depth reductions (conservative upper bound)
        if mname in ("volume_ahead", "adverse_queue") and (bids_book or asks_book):
            for order in pending.values():
                side = order["side"]
                opx = float(order["price"])
                curr_depth_qty = _visible_depth_at_price(bids_book if side == "buy" else asks_book, opx) * contract_size
                prev_depth_qty = float(order.get("last_book_depth", curr_depth_qty))
                if curr_depth_qty < prev_depth_qty and order["queue_ahead"] > 0.0:
                    shrink = prev_depth_qty - curr_depth_qty
                    order["queue_ahead"] = max(0.0, float(order["queue_ahead"]) - shrink * 0.5)
                order["last_book_depth"] = curr_depth_qty

        # Single-consumption pool per market trade within this model
        trade_rem = [
            max(min_step_qty, float(tr.get("amount", 0.0)) * contract_size)
            for tr in sorted_trades
        ]

        for okey in list(pending.keys()):
            order = pending.get(okey)
            if order is None:
                continue
            created_ms = int(order["created_ts_ms"])
            opx = float(order["price"])
            side = order["side"]
            action = order["action"]
            skey = str(order["slot"])
            req_qty = float(order["qty"])

            for t_idx, tr in enumerate(sorted_trades):
                avail_qty = trade_rem[t_idx]
                if avail_qty <= 1e-12:
                    continue
                tr_ms = int(tr.get("timestamp", 0))
                if tr_ms <= created_ms:
                    continue
                tr_px = float(tr.get("price", 0.0))
                strict_pen = (tr_px < opx) if side == "buy" else (tr_px > opx)
                touched = abs(tr_px - opx) <= 1e-9

                if mname == "penetration":
                    if not strict_pen:
                        continue
                    fill_cap = avail_qty
                elif mname == "sufficient_volume":
                    if not (strict_pen or touched):
                        continue
                    fill_cap = avail_qty
                elif mname == "volume_ahead":
                    if strict_pen:
                        order["queue_ahead"] = 0.0
                        fill_cap = avail_qty
                    elif touched:
                        q_ahead = float(order.get("queue_ahead", 0.0))
                        if q_ahead >= avail_qty:
                            order["queue_ahead"] = q_ahead - avail_qty
                            trade_rem[t_idx] = 0.0
                            continue
                        fill_cap = avail_qty - q_ahead
                        order["queue_ahead"] = 0.0
                    else:
                        continue
                else:  # adverse_queue
                    if strict_pen:
                        q_ahead = float(order.get("queue_ahead", 0.0))
                        if q_ahead > 0.0:
                            consume = min(q_ahead, avail_qty)
                            order["queue_ahead"] = q_ahead - consume
                            fill_cap = avail_qty - consume
                            if fill_cap <= 1e-12:
                                trade_rem[t_idx] = 0.0
                                continue
                        else:
                            fill_cap = avail_qty
                    else:
                        # Touch at limit price in adverse model only chips queue, no fill
                        if touched:
                            order["queue_ahead"] = max(0.0, float(order.get("queue_ahead", 0.0)) - avail_qty * 0.5)
                            trade_rem[t_idx] = 0.0
                        continue

                rem_order = max(0.0, req_qty - float(order.get("filled_qty", 0.0)))
                if rem_order <= 1e-12:
                    break
                fill_delta = min(rem_order, fill_cap)
                if fill_delta < min_step_qty - 1e-12:
                    continue
                # Round fill_delta down to integer contracts
                fill_contracts = int(fill_delta / contract_size + 1e-9)
                if fill_contracts <= 0:
                    continue
                fill_delta = round(fill_contracts * contract_size, 8)
                if fill_delta > rem_order + 1e-9:
                    fill_delta = rem_order

                trade_rem[t_idx] = max(0.0, avail_qty - fill_delta)
                is_partial = fill_delta < rem_order - 1e-9
                fee = fill_delta * opx * maker_fee

                order["filled_qty"] = round(float(order.get("filled_qty", 0.0)) + fill_delta, 8)
                mst["fees_paid"] += fee
                mst["fills_total"] += 1
                mst["maker_fills"] += 1
                mst["qty_filled"] = round(float(mst.get("qty_filled", 0.0)) + fill_delta, 8)
                if is_partial:
                    mst["partial_fills"] += 1
                mst["fill_latencies_ms"].append(max(0, tr_ms - created_ms))
                if len(mst["fill_latencies_ms"]) > 500:
                    mst["fill_latencies_ms"] = mst["fill_latencies_ms"][-500:]

                if action == "entry":
                    mst["realized_pnl"] -= fee
                    mst.setdefault("pending_markouts", []).append({"dir": active_dir, "price": opx, "entry_ts_ms": tr_ms})
                    if skey in slots_map:
                        pq = float(slots_map[skey]["qty"])
                        ppx = float(slots_map[skey]["entry_price"])
                        nq = pq + fill_delta
                        slots_map[skey]["qty"] = round(nq, 8)
                        slots_map[skey]["entry_price"] = round((pq * ppx + fill_delta * opx) / nq, 6)
                    else:
                        slots_map[skey] = {"qty": fill_delta, "entry_price": opx, "entry_ts_ms": tr_ms}
                else:
                    pos = slots_map.get(skey)
                    if pos is not None:
                        epx = float(pos["entry_price"])
                        cq = min(float(pos["qty"]), fill_delta)
                        gross = cq * (opx - epx) if active_dir == "LONG" else cq * (epx - opx)
                        mst["realized_pnl"] += gross - fee
                        rem_pos = round(float(pos["qty"]) - cq, 8)
                        if rem_pos <= 1e-9:
                            slots_map.pop(skey, None)
                            mst["completed_cycles"] += 1
                        else:
                            pos["qty"] = rem_pos

                if float(order["filled_qty"]) >= req_qty - 1e-9:
                    pending.pop(okey, None)
                    break

    @staticmethod
    def _summarize_model(mst: Dict[str, Any]) -> Dict[str, Any]:
        lats = mst.get("fill_latencies_ms", [])
        avg_lat = round(sum(lats) / len(lats), 1) if lats else None
        mo5 = mst.get("elapsed_markout_5m_pct", [])
        return {
            "equity_mtm": mst["equity_mtm"],
            "realized_pnl": round(mst["realized_pnl"], 4),
            "fees_paid": round(mst["fees_paid"], 4),
            "orders_eligible": mst.get("orders_eligible", 0),
            "fills_total": mst["fills_total"],
            "partial_fills": mst["partial_fills"],
            "orders_canceled": mst.get("orders_canceled", 0),
            "post_only_rejected": mst.get("post_only_rejected", 0),
            "qty_filled": round(float(mst.get("qty_filled", 0.0)), 6),
            "maker_fills": mst["maker_fills"],
            "taker_fills": mst["taker_fills"],
            "completed_cycles": mst["completed_cycles"],
            "open_slots_count": len(mst["open_slots"]),
            "avg_time_to_fill_ms": avg_lat,
            "avg_markout_5m_pct": round(sum(mo5) / len(mo5), 4) if mo5 else None,
        }


def replay_queue_models_on_capture(capture_dir: Path) -> Dict[str, Any]:
    """Run deterministic counterfactual comparison across real 2-minute KuCoin capture."""
    import json
    import sys
    import numpy as np
    import polars as pl

    ge_dir = Path(__file__).resolve().parent.parent / "backtests" / "grid_expert"
    if str(ge_dir) not in sys.path:
        sys.path.insert(0, str(ge_dir))
    from engine import GridBacktestConfig, _build_fast_grid_plan, _quantize_qty

    meta = json.loads((capture_dir / "metadata.json").read_text(encoding="utf-8"))
    bbo_df = pl.read_parquet(meta["files"]["bbo_parquet"])
    trades_df = pl.read_parquet(meta["files"]["trades_parquet"])
    snap_npz = np.load(meta["files"]["snapshot_npz"])["data"]

    bids_book: Dict[float, float] = {}
    asks_book: Dict[float, float] = {}
    for row in snap_npz:
        px, qty = float(row["px"]), float(row["qty"])
        if qty <= 0:
            continue
        if (int(row["ev"]) & (1 << 29)) != 0:  # BUY_EVENT
            bids_book[px] = qty
        else:
            asks_book[px] = qty

    bbo_rows = bbo_df.to_dicts()
    trade_rows = trades_df.to_dicts()
    open_mid = float((bbo_rows[0]["bid_px"] + bbo_rows[0]["ask_px"]) / 2.0)
    close_mid = float((bbo_rows[-1]["bid_px"] + bbo_rows[-1]["ask_px"]) / 2.0)
    high_mid = max(float(r["ask_px"]) for r in bbo_rows)
    low_mid = min(float(r["bid_px"]) for r in bbo_rows)

    cfg = GridBacktestConfig(
        capital_usdt=100.0,
        leverage=3.0,
        range_atr_mult=6.0,
        step_atr_mult=1.0,
        min_step_pct=0.35,
        max_levels=10,
        stop_mode="atr_2.0",
    )
    # Build realistic grid plan around open_mid with ATR ~0.25% of price so slots span capture window
    plan = _build_fast_grid_plan(open_mid, open_mid * 0.0025, 100.0, cfg)
    assert plan is not None
    # Adjust levels slightly tight around open_mid if range is wide so 2m window touches grid levels
    start_ts_ms = int(bbo_rows[0]["ts_ns"] // 1_000_000)

    trades_formatted = [
        {
            "id": f"cap_{i}",
            "timestamp": int(tr["ts_ns"] // 1_000_000),
            "price": float(tr["px"]),
            "amount": float(tr["qty"]),
            "side": str(tr["side"]),
        }
        for i, tr in enumerate(trade_rows)
    ]

    # Run counterfactual tracker over 15s slices across the 2m window
    tracker = CounterfactualShadowTracker()
    sh_state: Dict[str, Any] = {"capital_initial": 100.0}
    end_ts_ms = int(bbo_rows[-1]["ts_ns"] // 1_000_000)
    slice_ms = 15_000
    t_cursor = start_ts_ms
    tr_idx = 0

    while t_cursor <= end_ts_ms:
        t_next = t_cursor + slice_ms
        slice_trades = []
        while tr_idx < len(trades_formatted) and trades_formatted[tr_idx]["timestamp"] <= t_next:
            slice_trades.append(trades_formatted[tr_idx])
            tr_idx += 1
        # Closest BBO at slice boundary
        bbo_slice = [r for r in bbo_rows if int(r["ts_ns"] // 1_000_000) <= t_next]
        last_bbo = bbo_slice[-1] if bbo_slice else bbo_rows[0]
        bb = float(last_bbo["bid_px"])
        ba = float(last_bbo["ask_px"])
        bids_book[bb] = float(last_bbo["bid_qty"])
        asks_book[ba] = float(last_bbo["ask_qty"])
        mid_now = 0.5 * (bb + ba)

        summary = tracker.sync_and_evaluate(
            sh_state,
            active_dir="LONG",
            active_plan=plan,
            draining=False,
            trades=slice_trades,
            now_ts_ms=t_cursor,
            mark_px=mid_now,
            best_bid=bb,
            best_ask=ba,
            bids_book=bids_book,
            asks_book=asks_book,
            contract_size=0.1,
            min_contracts=1.0,
            min_order_notional_usdt=5.0,
            maker_fee=0.0002,
            taker_fee=0.0006,
            quantize_fn=_quantize_qty,
        )
        t_cursor = t_next

    # Also compute candle-penetration fill count on the same 2m window
    candle_entries = 0
    for i in range(len(plan["levels"]) - 1):
        lvl_low = float(plan["levels"][i])
        if low_mid < lvl_low <= open_mid:
            candle_entries += 1

    return {
        "capture_window_s": meta["stream_duration_s"],
        "trades_in_capture": len(trades_formatted),
        "grid_open_mid": open_mid,
        "grid_close_mid": close_mid,
        "capture_low": low_mid,
        "capture_high": high_mid,
        "candle_penetration_entries": candle_entries,
        "counterfactual_models": summary,
    }
