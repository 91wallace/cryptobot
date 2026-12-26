"""Read-only Pump.fun on-chain instruction, bonding-curve account, and buyer-flow decoder.

Decodes:
1) Pump.fun BondingCurve account binary state (virtual/real SOL and token reserves).
2) Creation transactions (mint, blockTime, creator, curve PDA, initial dev buy).
3) Trade transactions (valid buys/sells, distinct non-creator buyer wallets,
   SOL deltas, creator dumps, and failed/transfer exclusions).
"""
from __future__ import annotations

import base64
import struct
from typing import Any, Iterable, Optional

PUMP_FUN_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
BONDING_CURVE_DISCRIMINATOR = bytes.fromhex("17b7f83760d8ac60")
BONDING_CURVE_MIN_BYTES = 49  # 8-byte discriminator + 5 * uint64 + 1-byte bool
LAMPORTS_PER_SOL = 1_000_000_000.0
GRADUATION_SOL_TARGET = 85.0
SOL_QUOTES = {
    "So11111111111111111111111111111111111111112",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}


def decode_bonding_curve_account(
    raw_data: bytes | str,
    account_lamports: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """Decode a Pump.fun BondingCurve account from raw bytes or base64 string."""
    if isinstance(raw_data, str):
        try:
            raw = base64.b64decode(raw_data)
        except Exception:
            return None
    else:
        raw = raw_data

    if len(raw) < BONDING_CURVE_MIN_BYTES:
        return None
    if raw[:8] != BONDING_CURVE_DISCRIMINATOR:
        return None

    v_tok, v_sol, r_tok, r_sol, total_sup, complete = struct.unpack_from("<QQQQQ?", raw, 8)
    v_sol_f = v_sol / LAMPORTS_PER_SOL
    r_sol_f = r_sol / LAMPORTS_PER_SOL
    if account_lamports is not None:
        # Guard against zero-lamport Mayhem/custom curves where r_sol field != actual SOL held
        max_real_sol = max(0.0, (int(account_lamports) / LAMPORTS_PER_SOL) - 0.002)
        r_sol_f = min(r_sol_f, max_real_sol)
    v_tok_f = v_tok / 1_000_000.0
    r_tok_f = r_tok / 1_000_000.0
    implied_price_sol = (v_sol_f / v_tok_f) if v_tok_f > 0 else 0.0
    progress_pct = min(100.0, (r_sol_f / GRADUATION_SOL_TARGET) * 100.0) if not complete else 100.0

    return {
        "virtual_token_reserves_raw": v_tok,
        "virtual_sol_reserves_raw": v_sol,
        "real_token_reserves_raw": r_tok,
        "real_sol_reserves_raw": r_sol,
        "token_total_supply_raw": total_sup,
        "virtual_token_reserves": v_tok_f,
        "virtual_sol_reserves": round(v_sol_f, 6),
        "real_token_reserves": r_tok_f,
        "real_sol_reserves": round(r_sol_f, 6),
        "account_sol_lamports": account_lamports,
        "implied_price_sol": implied_price_sol,
        "progress_pct": round(progress_pct, 2),
        "complete": bool(complete),
    }


def _extract_account_keys(tx_result: dict[str, Any]) -> list[str]:
    message = (tx_result.get("transaction") or {}).get("message") or {}
    keys = message.get("accountKeys") or []
    out: list[str] = []
    for k in keys:
        if isinstance(k, dict):
            out.append(str(k.get("pubkey") or ""))
        else:
            out.append(str(k or ""))
    loaded = (tx_result.get("meta") or {}).get("loadedAddresses") or {}
    for bucket in ("writable", "readonly"):
        for k in loaded.get(bucket) or []:
            out.append(str(k or ""))
    return out


def _token_balances_by_owner(balances: list[dict[str, Any]], mint: str) -> dict[str, float]:
    totals: dict[str, float] = {}
    for bal in balances:
        if bal.get("mint") != mint:
            continue
        owner = str(bal.get("owner") or "")
        if not owner:
            continue
        ui_amt = (bal.get("uiTokenAmount") or {}).get("uiAmount")
        if ui_amt is None:
            raw_str = (bal.get("uiTokenAmount") or {}).get("amount") or "0"
            decimals = int((bal.get("uiTokenAmount") or {}).get("decimals") or 0)
            try:
                ui_amt = int(raw_str) / (10 ** decimals)
            except ValueError:
                ui_amt = 0.0
        totals[owner] = totals.get(owner, 0.0) + float(ui_amt)
    return totals


def _sol_deltas_by_account(tx_result: dict[str, Any]) -> dict[str, float]:
    meta = tx_result.get("meta") or {}
    keys = _extract_account_keys(tx_result)
    pre = meta.get("preBalances") or []
    post = meta.get("postBalances") or []
    deltas: dict[str, float] = {}
    for key, b_pre, b_post in zip(keys, pre, post):
        if key:
            deltas[key] = (int(b_post) - int(b_pre)) / LAMPORTS_PER_SOL
    return deltas


def decode_pumpfun_create_tx(tx_result: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Decode a confirmed Pump.fun creation transaction into mint, creator, and curve PDA."""
    if not isinstance(tx_result, dict):
        return None
    meta = tx_result.get("meta") or {}
    if meta.get("err") is not None:
        return None

    logs = meta.get("logMessages") or []
    is_create = any(
        line.strip().endswith("Instruction: Create")
        or line.strip().endswith("Instruction: CreateV2")
        for line in logs
    )
    if not is_create:
        return None

    keys = _extract_account_keys(tx_result)
    if not keys:
        return None
    creator = keys[0]

    post_balances = meta.get("postTokenBalances") or []
    mint = ""
    for bal in post_balances:
        cand = str(bal.get("mint") or "")
        if cand and cand not in SOL_QUOTES:
            mint = cand
            break
    if not mint:
        return None

    owner_tokens = _token_balances_by_owner(post_balances, mint)
    curve_pda = ""
    best_amt = -1.0
    for owner, amt in owner_tokens.items():
        if owner != creator and amt > best_amt:
            best_amt = amt
            curve_pda = owner
    if not curve_pda and owner_tokens:
        curve_pda = max(owner_tokens, key=lambda o: owner_tokens[o])

    sol_deltas = _sol_deltas_by_account(tx_result)
    creator_tokens = owner_tokens.get(creator, 0.0) if creator != curve_pda else 0.0
    creator_sol_spent = max(0.0, -sol_deltas.get(creator, 0.0)) if creator_tokens > 0 else 0.0

    return {
        "mint": mint,
        "block_time": tx_result.get("blockTime"),
        "slot": tx_result.get("slot"),
        "creator": creator,
        "curve_pda": curve_pda,
        "creator_initial_tokens": round(creator_tokens, 6),
        "creator_initial_sol_spent": round(creator_sol_spent, 6),
    }


def decode_pumpfun_trade_tx(
    tx_result: dict[str, Any],
    mint: str,
    curve_pda: str = "",
) -> dict[str, Any]:
    """Decode one transaction's balance changes for a given mint & bonding curve.

    Separates Pump.fun Buy/Sell from failed txs and plain token transfers.
    """
    meta = (tx_result or {}).get("meta") or {}
    if meta.get("err") is not None:
        return {"kind": "FAILED", "valid": False, "actor": None, "token_delta": 0.0, "sol_delta": 0.0}

    logs = meta.get("logMessages") or []
    mentions_pump = any(PUMP_FUN_PROGRAM in line for line in logs)
    instr_names = [
        line.split("Instruction:", 1)[1].strip()
        for line in logs
        if "Instruction:" in line
    ]
    has_buy = any(name.startswith("Buy") for name in instr_names)
    has_sell = any(name.startswith("Sell") for name in instr_names)
    has_create = any(name in ("Create", "CreateV2") for name in instr_names)

    pre_tok = _token_balances_by_owner(meta.get("preTokenBalances") or [], mint)
    post_tok = _token_balances_by_owner(meta.get("postTokenBalances") or [], mint)
    sol_deltas = _sol_deltas_by_account(tx_result)
    keys = _extract_account_keys(tx_result)
    fee_payer = keys[0] if keys else None

    curve_tok_delta = (
        post_tok.get(curve_pda, 0.0) - pre_tok.get(curve_pda, 0.0)
        if curve_pda
        else 0.0
    )
    curve_sol_delta = sol_deltas.get(curve_pda, 0.0) if curve_pda else 0.0

    owners = (set(pre_tok) | set(post_tok)) - ({curve_pda} if curve_pda else set())
    tok_deltas = {
        o: post_tok.get(o, 0.0) - pre_tok.get(o, 0.0)
        for o in owners
    }
    non_zero = {o: d for o, d in tok_deltas.items() if abs(d) > 1e-6}
    if not non_zero:
        return {
            "kind": "CREATE_ONLY" if has_create else "NO_TOKEN_CHANGE",
            "valid": True,
            "actor": fee_payer,
            "token_delta": 0.0,
            "sol_delta": round(sol_deltas.get(fee_payer, 0.0), 6) if fee_payer else 0.0,
        }

    # Prefer non-curve owner with largest token delta when routed via aggregator/bot PDA
    if fee_payer and fee_payer in non_zero:
        actor = fee_payer
    else:
        actor = max(non_zero, key=lambda o: abs(non_zero[o]))

    actor_tok = non_zero[actor]
    actor_sol = sol_deltas.get(actor, 0.0)
    # When swapped via WSOL/router, actor native SOL delta may be 0 while curve_pda SOL changed
    effective_sol_delta = (
        -curve_sol_delta
        if abs(actor_sol) < 1e-5 and curve_pda and abs(curve_sol_delta) > 1e-5
        else actor_sol
    )

    if mentions_pump and (
        has_buy
        or (has_create and actor_tok > 0 and effective_sol_delta < -0.004)
        or (curve_pda and curve_tok_delta < -1e-6 and curve_sol_delta > 0.0001)
    ):
        if actor_tok > 0 and effective_sol_delta < 0:
            kind = "CREATE_AND_BUY" if has_create else "BUY"
        elif actor_tok < 0 and effective_sol_delta > 0:
            kind = "SELL"
        else:
            kind = "TRANSFER"
    elif mentions_pump and (
        has_sell or (curve_pda and curve_tok_delta > 1e-6 and curve_sol_delta < -0.0001)
    ) and actor_tok < 0:
        kind = "SELL"
    elif mentions_pump and actor_tok > 0 and effective_sol_delta < -0.0001:
        kind = "BUY"
    elif mentions_pump and actor_tok < 0 and effective_sol_delta > 0:
        kind = "SELL"
    else:
        kind = "TRANSFER"

    return {
        "kind": kind,
        "valid": True,
        "actor": actor,
        "token_delta": round(actor_tok, 6),
        "sol_delta": round(effective_sol_delta, 6),
        "block_time": tx_result.get("blockTime"),
    }


def summarize_mint_cohort(
    create_info: dict[str, Any],
    curve_state: Optional[dict[str, Any]],
    decoded_trades: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Compute point-in-time buyer/seller, creator, and concentration metrics."""
    creator = create_info.get("creator") or ""
    unique_buyers: set[str] = set()
    unique_sellers: set[str] = set()
    buyer_tokens: dict[str, float] = {}
    sol_buy_total = 0.0
    sol_sell_total = 0.0
    creator_sold = False
    failed_count = 0
    valid_trade_count = 0

    for tr in decoded_trades:
        if not tr.get("valid"):
            failed_count += 1
            continue
        kind = tr.get("kind")
        actor = tr.get("actor") or ""
        tok_d = float(tr.get("token_delta") or 0.0)
        sol_d = float(tr.get("sol_delta") or 0.0)

        if kind in ("BUY", "CREATE_AND_BUY"):
            valid_trade_count += 1
            sol_buy_total += max(0.0, -sol_d)
            if actor and actor != creator:
                unique_buyers.add(actor)
                buyer_tokens[actor] = buyer_tokens.get(actor, 0.0) + max(0.0, tok_d)
        elif kind == "SELL":
            valid_trade_count += 1
            sol_sell_total += max(0.0, sol_d)
            if actor:
                unique_sellers.add(actor)
                if actor == creator:
                    creator_sold = True
                if actor in buyer_tokens:
                    buyer_tokens[actor] = max(0.0, buyer_tokens[actor] + tok_d)

    total_buyer_float = sum(buyer_tokens.values())
    top_buyer_share_pct = (
        (max(buyer_tokens.values()) / total_buyer_float) * 100.0
        if total_buyer_float > 0
        else 0.0
    )

    real_sol = (curve_state or {}).get("real_sol_reserves")
    creator_init_sol = float(create_info.get("creator_initial_sol_spent") or 0.0)
    external_sol_inflow = (
        round(max(0.0, float(real_sol) - creator_init_sol), 6)
        if real_sol is not None
        else round(max(0.0, sol_buy_total - sol_sell_total - creator_init_sol), 6)
    )

    return {
        "mint": create_info.get("mint"),
        "creator": creator,
        "curve_pda": create_info.get("curve_pda"),
        "real_sol_reserves": real_sol,
        "external_sol_inflow": external_sol_inflow,
        "complete": (curve_state or {}).get("complete"),
        "unique_buyers": len(unique_buyers),
        "unique_sellers": len(unique_sellers),
        "valid_trade_count": valid_trade_count,
        "failed_tx_count": failed_count,
        "creator_sold": creator_sold,
        "top_buyer_share_pct": round(top_buyer_share_pct, 2),
        "decoded_buy_sol": round(sol_buy_total, 4),
        "decoded_sell_sol": round(sol_sell_total, 4),
    }
