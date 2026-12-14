"""One-shot five-minute Solana launch observation and bounded read-only quotes."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from urllib.request import Request, urlopen

from research.quant_lab.defi.sources import JsonHttpClient, JupiterQuote

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "research/quant_lab/artifacts/defi"
USDC = JupiterQuote.USDC
USDC_DECIMALS = 6
CAPTURE_SECONDS = 300
POLL_SECONDS = 30
MAX_POLLS = 11
MAX_CANDIDATES = 10


def _fetch(cursor: int) -> Dict[str, Any]:
    url = "https://pumpdata.fun/launches/since.json?t={}".format(cursor)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "CryptoBot-QuantLab-Research/0.1"})
    with urlopen(request, timeout=30) as response:
        return {"payload": json.loads(response.read().decode("utf-8")),
                "http_status": response.status, "data_as_of": response.headers.get("X-Data-As-Of"),
                "live_as_of": response.headers.get("X-Live-As-Of")}


def _quote(api: JupiterQuote, input_mint: str, output_mint: str, amount: int) -> Dict[str, Any]:
    started = time.perf_counter()
    try:
        data = api.quote_v1(input_mint, output_mint, amount)
        return {"response": data, "client_latency_ms": round((time.perf_counter() - started) * 1000, 2)}
    except Exception as exc:  # Preserve a single failure; do not retry.
        return {"error": "{}: {}".format(type(exc).__name__, str(exc)),
                "client_latency_ms": round((time.perf_counter() - started) * 1000, 2)}


def run() -> Dict[str, Any]:
    ART.mkdir(parents=True, exist_ok=True)
    started_utc = datetime.now(timezone.utc)
    deadline = time.monotonic() + CAPTURE_SECONDS
    cursor = int(time.time())
    seen = set()
    candidates: List[Dict[str, Any]] = []
    calls = []
    provider_error = None
    while time.monotonic() < deadline and len(calls) < MAX_POLLS:
        call_started = time.monotonic()
        try:
            result = _fetch(cursor)
        except Exception as exc:
            provider_error = "{}: {}".format(type(exc).__name__, str(exc))
            break
        payload = result["payload"]
        columns = payload.get("columns") or []
        rows = [dict(zip(columns, values)) for values in (payload.get("launches") or [])]
        event_new = 0
        for row in rows:
            mint = row.get("mint")
            if not mint or mint in seen:
                continue
            seen.add(mint)
            row["first_observed_utc"] = datetime.now(timezone.utc).isoformat()
            if len(candidates) < MAX_CANDIDATES:
                candidates.append(row)
            event_new += 1
        calls.append({"requested_cursor": cursor, "next_since": payload.get("next_since"),
                      "received_rows": len(rows), "new_unique_mints": event_new,
                      "http_status": result["http_status"], "x_data_as_of": result["data_as_of"],
                      "x_live_as_of": result["live_as_of"],
                      "response_complete_to": payload.get("complete_to")})
        if payload.get("next_since") is not None:
            cursor = int(payload["next_since"])
        remaining = deadline - time.monotonic()
        elapsed = time.monotonic() - call_started
        if remaining > 0:
            time.sleep(min(max(0.0, POLL_SECONDS - elapsed), remaining))

    client = JsonHttpClient(min_interval_seconds=2.1, cache_ttl_seconds=0.0, timeout=12.0)
    api = JupiterQuote(client)
    quote_rows = []
    for token in candidates:
        mint = token["mint"]
        buy = _quote(api, USDC, mint, 5 * (10 ** USDC_DECIMALS))
        b = buy.get("response", {})
        buy_expected = int(b.get("outAmount", 0) or 0)
        buy_min = int(b.get("otherAmountThreshold", buy_expected) or buy_expected)
        sell = _quote(api, mint, USDC, buy_min) if buy_min else {"error": "NO_ENTRY_QUOTE"}
        s = sell.get("response", {})
        sell_expected = int(s.get("outAmount", 0) or 0)
        sell_min = int(s.get("otherAmountThreshold", sell_expected) or sell_expected)
        quote_rows.append({
            "mint": mint, "created": token.get("created"), "source": token.get("source"),
            "buyers_first_10s": token.get("buyers_first_10s"),
            "bundle_supply_share": token.get("bundle_supply_share"),
            "migrated_at": token.get("migrated_at"),
            "buy": buy, "buy_expected_raw": buy_expected or None, "buy_min_raw": buy_min or None,
            "sell": sell, "sell_expected_usdc_raw": sell_expected or None,
            "sell_min_usdc_raw": sell_min or None,
            "gross_pnl_at_sell_threshold_usd": round((sell_min - 5 * 10**USDC_DECIMALS) / 10**USDC_DECIMALS, 8) if sell_min else None,
            "network_cost_usd": None, "confirmed_fill": False,
            "classification": "ROUTE_QUOTED_ONLY" if sell_min else ("BUY_ROUTE_ONLY" if buy_expected else "NO_BUY_ROUTE"),
        })
    result = {
        "pilot_id": "D02-PROSPECTIVE-SOLANA-QUOTE-001",
        "started_at_utc": started_utc.isoformat(), "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "capture_duration_seconds": round(CAPTURE_SECONDS - max(0.0, deadline - time.monotonic()), 2),
        "poll_limit": MAX_POLLS, "polls_completed": len(calls), "calls": calls,
        "provider_error": provider_error, "unique_mints_seen": len(seen),
        "selected_by_frozen_rule": len(candidates), "quote_capital_usd": 5,
        "selected_candidates_and_quote_cycles": quote_rows,
        "positive_conservative_sequential_quotes": sum((r.get("gross_pnl_at_sell_threshold_usd") or 0) > 0 for r in quote_rows),
        "atomic_execution": False, "signed_or_broadcast_transactions": 0,
        "limitations": ["Provider event-feed latency and completeness are not independently verified.",
                        "USDC input is $5 quote notional; output threshold quote is not an actual fill.",
                        "Network costs, failed inclusion, and future exit liquidity are not simulated.",
                        "No persistent service remains running after this process exits."],
    }
    path = ART / "d02_solana_prospective_quotes.jsonl"
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
