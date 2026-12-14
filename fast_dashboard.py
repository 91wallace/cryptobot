#!/usr/bin/env python3
"""
Fast Dashboard - CryptoBot Terminal
Micro-servidor assíncrono ultra-leve baseado em aiohttp.
Carrega a página estática instantaneamente (< 20ms) e consome os dados via /api/status.
Zero dependência de Streamlit, Plotly ou Glide Grid.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import logging
import os
import signal
import sys
import json
import hashlib
import time
import threading
from pathlib import Path
from datetime import datetime, timezone
import zoneinfo

from aiohttp import web

log = logging.getLogger("fast_dashboard")

BASE_DIR = Path(__file__).resolve().parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies"), str(BASE_DIR / "tui")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from tui.fetcher import BotDataFetcher, BotSnapshot

# Estado em Memória do Robô
class StateManager:
    def __init__(self, base_dir: Path, fetch_network: bool = True):
        self.fetcher = BotDataFetcher(base_dir)
        self.fetch_network = fetch_network
        self.latest_snapshot = self.fetcher.fetch_snapshot(fetch_network=False)
        self._lock = threading.Lock()
        self.last_error: str | None = None
        self.last_success_ts: float = time.time()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _worker(self):
        while True:
            try:
                fresh = self.fetcher.fetch_snapshot(fetch_network=self.fetch_network)
                with self._lock:
                    self.latest_snapshot = fresh
                    self.last_error = None
                    self.last_success_ts = time.time()
            except Exception as exc:  # surfaced to the UI instead of being swallowed
                with self._lock:
                    self.last_error = f"{type(exc).__name__}: {exc}"[:300]
            time.sleep(60)

    def get_snapshot(self) -> BotSnapshot:
        with self._lock:
            return self.latest_snapshot

    def get_freshness(self) -> dict:
        with self._lock:
            age = round(time.time() - self.last_success_ts, 1)
            return {"fetch_error": self.last_error, "snapshot_age_sec": age}


_state_mgr = None  # Optional[StateManager], created lazily
_DASHBOARD_FEED = None
_SETTINGS: dict = {}


def configure_runtime(settings: dict | None = None, feed=None) -> None:
    """Wire optional IPC feed and security settings (used by the dashboard worker)."""
    global _DASHBOARD_FEED, _SETTINGS, _state_mgr
    _DASHBOARD_FEED = feed
    _SETTINGS = dict(settings or {})
    _state_mgr = None


def get_state_manager() -> StateManager:
    """Lazy singleton so importing the module (e.g. in tests) starts no worker."""
    global _state_mgr
    if _state_mgr is None:
        # With an IPC feed the dashboard must not call the exchange itself.
        _state_mgr = StateManager(BASE_DIR, fetch_network=_DASHBOARD_FEED is None)
    return _state_mgr


PAPER_STATE_PATH = BASE_DIR / "data" / "grid_paper_shadows_state.json"
_PAPER_CACHE: dict = {"key": None, "payload": None}


def _heartbeat_age_sec(heartbeat: object) -> float | None:
    if not heartbeat:
        return None
    try:
        ts = datetime.fromisoformat(str(heartbeat).replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds())


def load_paper_strategies(path: Path | None = None, stale_after_sec: float = 180.0) -> dict:
    """Read-only consolidation of grid paper runner shadows. Never raises."""
    path = Path(path) if path is not None else PAPER_STATE_PATH
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {"runner": {"status": "not_running"}, "strategies": []}
    cache_key = (str(path.resolve()), mtime)
    if _PAPER_CACHE["key"] == cache_key and _PAPER_CACHE["payload"] is not None:
        return _PAPER_CACHE["payload"]
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"runner": {"status": "error", "error": type(exc).__name__}, "strategies": []}

    age = _heartbeat_age_sec(state.get("heartbeat_utc"))
    stale = age is None or age > stale_after_sec
    symbol = state.get("symbol") or "SOL/USDT:USDT"
    strategies = []
    for key, sh in sorted((state.get("shadows") or {}).items()):
        equity = float(sh.get("equity_mtm") or 0.0)
        capital = float(sh.get("capital_initial") or 0.0)
        strategies.append({
            "id": f"paper_{key}",
            "name": sh.get("name") or key,
            "symbol": symbol,
            "timeframe": "15m",
            "mode": "paper",
            "status": "stale" if stale else "running",
            "direction": sh.get("active_dir") or "FLAT",
            "draining": bool(sh.get("draining")),
            "config_hash": sh.get("config_hash"),
            "equity_usdt": round(equity, 4),
            "capital_initial_usdt": round(capital, 4),
            "net_pct": round((equity / capital - 1.0) * 100.0, 4) if capital else None,
            "realized_pnl_usdt": round(float(sh.get("realized_pnl") or 0.0), 6),
            "unrealized_pnl_usdt": round(float(sh.get("unrealized_pnl") or 0.0), 6),
            "fees_usdt": round(float(sh.get("fees_paid") or 0.0), 6),
            "funding_usdt": round(float(sh.get("funding_net") or 0.0), 6),
            "cycles": int(sh.get("completed_cycles") or 0),
            "stop_outs": int(sh.get("stop_outs") or 0),
            "maker_fills": int(sh.get("maker_fills") or 0),
            "taker_fills": int(sh.get("taker_fills") or 0),
            "post_only_rejections": int(sh.get("post_only_rejections") or 0),
            "max_drawdown_pct": sh.get("max_drawdown_pct"),
            "open_slots": len(sh.get("open_slots") or {}),
            "pending_orders": len(sh.get("pending_orders") or {}),
            "circuit_breaker_tripped": bool(sh.get("circuit_breaker_tripped")),
            "started_at_utc": sh.get("started_at_utc"),
        })
    payload = {
        "runner": {
            "status": "stale" if stale else "running",
            "version": state.get("version"),
            "symbol": symbol,
            "exchange": state.get("exchange"),
            "heartbeat_utc": state.get("heartbeat_utc"),
            "age_sec": round(age, 1) if age is not None else None,
            "observation_cycles": state.get("observation_cycles"),
            "execution_model_version": state.get("execution_model_version"),
        },
        "strategies": strategies,
    }
    _PAPER_CACHE.update(key=cache_key, payload=payload)
    return payload


# ---------------------------------------------------------------------- #
# Segurança, IPC e resiliência do servidor web
# ---------------------------------------------------------------------- #
COOKIE_NAME = "cryptobot_token"


def _settings_from_env() -> dict:
    return {
        "api_token": os.getenv("DASHBOARD_API_TOKEN", "").strip(),
        "basic_user": os.getenv("DASHBOARD_USER", "").strip(),
        "basic_password": os.getenv("DASHBOARD_PASSWORD", ""),
        "ws_max_clients": int(os.getenv("DASHBOARD_WS_MAX_CLIENTS", "8")),
        "ws_max_hz": float(os.getenv("DASHBOARD_WS_MAX_HZ", "2")),
        "dashboard_host": os.getenv("DASHBOARD_HOST", "127.0.0.1"),
        "dashboard_port": int(os.getenv("DASHBOARD_PORT", os.getenv("PORT", "8501"))),
    }


def _auth_config() -> tuple[str, str, str]:
    return (
        str(_SETTINGS.get("api_token") or ""),
        str(_SETTINGS.get("basic_user") or ""),
        str(_SETTINGS.get("basic_password") or ""),
    )


def _auth_enabled() -> bool:
    token, user, password = _auth_config()
    return bool(token or (user and password))


def _authorized(request: web.Request) -> bool:
    token, user, password = _auth_config()
    header = request.headers.get("Authorization", "")
    if token and header.startswith("Bearer "):
        if hmac.compare_digest(header[7:].strip(), token):
            return True
    if user and password and header.startswith("Basic "):
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
        except Exception:
            decoded = ""
        req_user, _, req_pass = decoded.partition(":")
        if hmac.compare_digest(req_user, user) and hmac.compare_digest(req_pass, password):
            return True
    if token:
        cookie = request.cookies.get(COOKIE_NAME, "")
        if cookie and hmac.compare_digest(cookie, token):
            return True
    return False


@web.middleware
async def error_middleware(request: web.Request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception:
        log.exception("Erro não tratado em %s %s", request.method, request.path)
        return web.json_response({"ok": False, "error": "internal_error"}, status=500)


@web.middleware
async def auth_middleware(request: web.Request, handler):
    if not _auth_enabled() or request.path == "/health" or _authorized(request):
        return await handler(request)
    token, _, _ = _auth_config()
    query_token = request.query.get("token", "")
    if token and query_token and hmac.compare_digest(query_token, token):
        if request.path == "/":
            response = await handler(request)
            response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="Lax")
            return response
        if request.path.startswith("/ws"):  # WS de JS não permite header Authorization
            return await handler(request)
    if request.path.startswith("/api/") or request.path.startswith("/ws"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    return web.Response(status=401, text="Unauthorized", headers={"WWW-Authenticate": 'Basic realm="CryptoBot"'})


class LiveWebSocketHub:
    """Bounded WebSocket broadcaster: max clients, per-client throttle, auto cleanup."""

    def __init__(self, feed=None, stop_event=None, max_clients: int = 8, max_hz: float = 2.0) -> None:
        self.feed = feed
        self.stop_event = stop_event
        self.max_clients = max(1, int(max_clients))
        self.min_interval = 1.0 / max(0.1, float(max_hz))
        self.clients: set = set()

    async def handler(self, request: web.Request):
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=4096)
        if len(self.clients) >= self.max_clients:
            return web.json_response({"ok": False, "error": "too_many_clients"}, status=503)
        await ws.prepare(request)
        self.clients.add(ws)
        last_sent = 0.0
        last_heartbeat = None
        try:
            while not ws.closed:
                if self.stop_event is not None and self.stop_event.is_set():
                    await ws.close(code=1001, message=b"server shutdown")
                    break
                await asyncio.sleep(self.min_interval)
                if ws.closed:
                    break
                live = self.feed.latest() if self.feed is not None else None
                heartbeat = live.get("heartbeat_epoch") if live else None
                now = time.monotonic()
                if heartbeat == last_heartbeat and (now - last_sent) < 5.0:
                    continue
                if (now - last_sent) < self.min_interval:
                    continue
                payload = {
                    "type": "tick",
                    "heartbeat": heartbeat,
                    "age_sec": live.get("_feed_age_sec") if live else None,
                    "bot_running": bool(live.get("bot_running")) if live else False,
                }
                await asyncio.wait_for(ws.send_json(payload), timeout=2.0)
                last_heartbeat = heartbeat
                last_sent = now
        except asyncio.TimeoutError:
            await ws.close(code=1011, message=b"slow client")
        except (ConnectionResetError, RuntimeError):
            pass
        finally:
            self.clients.discard(ws)
        return ws


def _format_uptime(started_at_epoch) -> str:
    if not started_at_epoch:
        return "N/A"
    total = max(0, int(time.time() - float(started_at_epoch)))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    return f"{days}d {hours:02d}:{minutes:02d}" if days else f"{hours:02d}:{minutes:02d}"


def _apply_live_snapshot(data: dict, live: dict | None) -> None:
    """Merge the trading process snapshot into the dashboard payload."""
    if not live:
        data["bot_running"] = False
        data["live_source"] = "ipc"
        data["fetch_error"] = data.get("fetch_error") or "Sem snapshot do motor de trading via IPC."
        return
    age = live.get("_feed_age_sec")
    data["bot_running"] = bool(live.get("bot_running"))
    data["pid"] = live.get("pid")
    data["uptime_str"] = _format_uptime(live.get("started_at_epoch"))
    data["live_source"] = "ipc"
    data["live_feed_age_sec"] = age
    for key in ("symbol", "timeframe", "strategy_id", "strategy_name", "market_type"):
        if live.get(key):
            data[key] = live[key]
    if live.get("price") is not None:
        data["price"] = live["price"]
    if live.get("balance") is not None:
        data["balance"] = live["balance"]
        data["balance_total"] = live["balance"]
    data["open_position"] = live.get("open_position")
    if live.get("pnl_today") is not None:
        data["pnl_today"] = live["pnl_today"]
    data["pending_entry"] = bool(live.get("pending_entry"))
    data["circuit_breaker_active"] = bool(live.get("circuit_breaker_active"))
    until = live.get("circuit_breaker_until_epoch")
    data["circuit_breaker_until"] = (
        datetime.fromtimestamp(float(until), tz=timezone.utc).isoformat() if until else None
    )
    pos = data.get("open_position")
    price = data.get("price")
    if pos and price:
        try:
            entry = float(pos.get("entrada") or 0.0)
            qty = float(pos.get("quantidade") or 0.0)
            if entry > 0 and qty > 0:
                diff = (float(price) - entry) if pos.get("side") == "buy" else (entry - float(price))
                data["unrealized_pnl_usdt"] = diff * qty
                data["unrealized_pnl_pct"] = diff / entry * 100.0
        except (TypeError, ValueError):
            pass
    if age is not None and age > 5:
        data["fetch_error"] = f"snapshot do motor com {age:.0f}s de atraso"


async def _serve_async(settings: dict, feed, stop_event, ready_event) -> None:
    configure_runtime(settings, feed)
    hub = LiveWebSocketHub(
        feed, stop_event,
        max_clients=int(settings.get("ws_max_clients", 8)),
        max_hz=float(settings.get("ws_max_hz", 2.0)),
    )
    app = create_app(hub=hub)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    host = settings.get("dashboard_host", "127.0.0.1")
    port = int(settings.get("dashboard_port", 8501))
    await web.TCPSite(runner, host, port).start()
    log.info("Dashboard ouvindo em http://%s:%s (auth=%s)", host, port, _auth_enabled())
    if ready_event is not None:
        try:
            ready_event.set()
        except Exception:
            pass
    local_stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, local_stop.set)
        except (NotImplementedError, RuntimeError, ValueError):
            pass
    try:
        while not local_stop.is_set() and not stop_event.is_set():
            await asyncio.sleep(0.5)
    finally:
        await runner.cleanup()


def serve(settings: dict | None = None, feed=None, stop_event=None, ready_event=None) -> None:
    """Run the dashboard server until ``stop_event`` (or a signal) is set."""
    merged = _settings_from_env()
    merged.update(settings or {})
    asyncio.run(_serve_async(merged, feed, stop_event or threading.Event(), ready_event))


INDEX_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>CryptoBot Terminal</title>
    <link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220%22><text y=%2226%22 font-size=%2226%22>⚡</text></svg>">
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        body {
            background-color: #080a0e;
            color: #d1d5db;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
            -webkit-font-smoothing: antialiased;
        }

        .container {
            max-width: 680px;
            margin: 0 auto;
            padding: 0.5rem 0.8rem 2rem 0.8rem;
        }

        /* Barra Superior Consolidada */
        .terminal-bar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: #262730;
            border: 1px solid #363945;
            border-radius: 8px 8px 0 0;
            padding: 10px 14px;
            gap: 12px;
            position: relative;
            z-index: 2;
        }

        .strategy-brand {
            display: flex;
            flex-direction: column;
            gap: 2px;
        }

        .strategy-title {
            font-family: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-size: 0.95rem;
            font-weight: 700;
            color: #f3f4f6;
            letter-spacing: -0.01em;
            line-height: 1.1;
        }

        .strategy-title-select {
            font-family: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-size: 0.95rem;
            font-weight: 700;
            color: #f3f4f6;
            letter-spacing: -0.01em;
            line-height: 1.1;
            background: transparent;
            border: none;
            padding: 0;
            margin: 0;
            outline: none;
            cursor: pointer;
            -webkit-appearance: none;
            -moz-appearance: none;
            appearance: none;
        }

        .strategy-title-select option {
            background-color: #111827;
            color: #f3f4f6;
            font-size: 0.85rem;
            padding: 6px 10px;
        }

        .pair-container {
            display: flex;
            align-items: center;
            gap: 6px;
        }

        .pair-badge {
            font-family: "SF Mono", "Geist Mono", "Roboto Mono", monospace;
            font-weight: 600;
            font-size: 0.72rem;
            color: #d1d5db;
            letter-spacing: -0.01em;
        }

        .pill-muted {
            font-size: 0.65rem;
            background: rgba(14, 17, 23, 0.45);
            border: 1px solid #4b5563;
            color: #d1d5db;
            padding: 1px 5px;
            border-radius: 4px;
            font-family: monospace;
        }

        /* Card Cápsula Sobreposto */
        .capsule-subbar {
            display: flex;
            align-items: center;
            justify-content: center;
            background: rgba(38, 39, 48, 0.75);
            border: 1px solid #363945;
            border-top: none;
            border-radius: 0 0 8px 8px;
            padding: 3px 10px;
            margin-bottom: 10px;
            backdrop-filter: blur(8px);
            -webkit-backdrop-filter: blur(8px);
        }

        .capsule-faded {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            color: #9ca3af;
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.75rem;
            letter-spacing: -0.01em;
            white-space: nowrap;
            text-align: center;
        }

        .capsule-faded.cb-alert {
            color: #fca5a5;
        }

        .data-banner {
            display: flex;
            align-items: center;
            gap: 6px;
            background: rgba(246, 70, 93, 0.12);
            border: 1px solid rgba(246, 70, 93, 0.45);
            color: #fca5a5;
            border-radius: 6px;
            padding: 6px 10px;
            margin-bottom: 8px;
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.75rem;
            line-height: 1.3;
        }

        .data-banner.warn {
            background: rgba(234, 179, 8, 0.12);
            border-color: rgba(234, 179, 8, 0.45);
            color: #fde68a;
        }

        .uptime-col {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            justify-content: center;
            gap: 2px;
        }

        .uptime-label {
            font-family: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-size: 0.62rem;
            font-weight: 700;
            color: #8b949e;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            line-height: 1;
        }

        .pulse-dot {
            width: 6px;
            height: 6px;
            background-color: #0ecb81;
            border-radius: 50%;
            display: inline-block;
            box-shadow: 0 0 6px rgba(14, 203, 129, 0.8);
            animation: pulseGlow 2s infinite ease-in-out;
        }

        .pulse-dot.stopped {
            background-color: #f6465d;
            box-shadow: none;
            animation: none;
        }

        @keyframes pulseGlow {
            0% {
                transform: scale(0.9);
                opacity: 0.7;
            }
            50% {
                transform: scale(1.15);
                opacity: 1;
                box-shadow: 0 0 8px rgba(14, 203, 129, 0.9);
            }
            100% {
                transform: scale(0.9);
                opacity: 0.7;
            }
        }

        .uptime-display {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 1.05rem;
            font-weight: 700;
            color: #f3f4f6;
            letter-spacing: -0.02em;
            line-height: 1.1;
            text-align: right;
        }

        .sync-time-client {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.65rem;
            color: #9ca3af;
            letter-spacing: -0.01em;
            text-align: right;
            line-height: 1;
        }

        /* Cockpit da Posição */
        .cockpit-box {
            background: #0d1117;
            border: 1px solid #1f2937;
            border-radius: 6px;
            padding: 12px;
            margin-bottom: 8px;
            display: none;
        }

        .cockpit-pnl {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 1.65rem;
            font-weight: 700;
            letter-spacing: -0.03em;
            line-height: 1.1;
            margin: 4px 0 10px 0;
        }

        .grid-data-strip {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 6px;
            border-top: 1px solid #161b22;
            padding-top: 8px;
            text-align: center;
        }

        @media (max-width: 500px) {
            .grid-data-strip {
                grid-template-columns: 1fr 1fr;
                text-align: left;
                row-gap: 8px;
            }
        }

        .label-micro {
            font-size: 0.7rem;
            color: #9ca3af;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            margin-bottom: 2px;
        }

        .val-mono {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.85rem;
            font-weight: 600;
            color: #f3f4f6;
        }

        /* Gráfico TradingView integrado ao fundo sem traços delimitadores */
        .chart-box {
            height: 290px;
            width: 100%;
            overflow: hidden;
            border: 0 !important;
            outline: none !important;
            box-shadow: none !important;
            margin-bottom: 8px;
            background: #080a0e;
            position: relative;
        }

        #tradingview_chart {
            width: calc(100% + 6px) !important;
            height: 335px !important;
            position: relative;
            top: -3px;
            left: -3px;
            border: 0 !important;
            outline: none !important;
            pointer-events: none !important;
            user-select: none !important;
            touch-action: none !important;
        }

        #tradingview_chart iframe {
            width: 100% !important;
            height: 100% !important;
            border: 0 !important;
            border-width: 0 !important;
            outline: none !important;
            box-shadow: none !important;
            display: block;
            pointer-events: none !important;
            user-select: none !important;
        }

        /* Máscara anti-logo do TradingView perfeitamente integrada ao fundo */
        .tv-bottom-mask {
            position: absolute;
            bottom: 0;
            left: 0;
            width: 170px;
            height: 48px;
            background: #080a0e;
            z-index: 10;
        }

        /* Overlay de Ordens Ativas sobre o TradingView */
        .orders-overlay {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            pointer-events: none;
            z-index: 15;
            overflow: hidden;
        }

        .order-line {
            position: absolute;
            left: 0;
            width: 100%;
            height: 1px;
            display: flex;
            align-items: center;
            justify-content: flex-end;
            transition: top 0.35s ease-out;
        }

        .line-target {
            border-top: 1.5px dashed #0ecb81;
            box-shadow: 0 0 8px rgba(14, 203, 129, 0.45);
        }

        .line-entry {
            border-top: 1.5px solid #3b82f6;
            box-shadow: 0 0 8px rgba(59, 130, 246, 0.45);
        }

        .line-stop {
            border-top: 1.5px dashed #f6465d;
            box-shadow: 0 0 8px rgba(246, 70, 93, 0.45);
        }

        .order-line-label {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.68rem;
            font-weight: 700;
            padding: 2px 7px;
            border-radius: 3px;
            margin-right: 12px;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            letter-spacing: -0.01em;
            transform: translateY(-50%);
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.6);
        }

        .label-target {
            background: #0ecb81;
            color: #080a0e;
        }

        .label-entry {
            background: #3b82f6;
            color: #ffffff;
        }

        .label-stop {
            background: #f6465d;
            color: #ffffff;
        }

        .order-label-tag {
            font-size: 0.58rem;
            font-weight: 800;
            opacity: 0.95;
        }

        .tradingview-widget-copyright,
        #tradingview-copyright,
        a[href*="tradingview.com"] {
            display: none !important;
            visibility: hidden !important;
            opacity: 0 !important;
        }

        /* KPIs em Linha Única */
        .kpi-row {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 6px;
            margin-bottom: 8px;
        }

        @media (max-width: 360px) {
            .kpi-row { grid-template-columns: repeat(2, 1fr); }
            .kpi-row .kpi-item:last-child { grid-column: span 2; }
        }

        .kpi-item {
            background: #0d1117;
            border: 1px solid #1f2937;
            border-radius: 6px;
            padding: 8px 10px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
        }

        .val-pct-highlight {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 1.15rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            line-height: 1.15;
            margin-top: 1px;
            margin-bottom: 2px;
        }

        .val-total-highlight {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 1.15rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            line-height: 1.15;
            margin: auto 0;
            color: #f3f4f6;
            display: flex;
            align-items: center;
            justify-content: flex-start;
            text-align: left;
        }

        .val-real-secondary {
            font-family: "SF Mono", "Geist Mono", monospace;
            font-size: 0.75rem;
            font-weight: 500;
            color: #8b949e;
            letter-spacing: -0.01em;
        }

        .val-pnl-pos { color: #0ecb81; }
        .val-pnl-neg { color: #f6465d; }
        .val-pnl-zero { color: #8b949e; }

        /* Seção de Performance Livre no Fundo (Sem Container Quadrado) */
        .perf-section {
            margin-top: 0px;
            padding: 0;
            background: transparent;
            border: none;
        }

        .perf-graph-canvas {
            width: 100%;
            margin-top: 0px;
            margin-bottom: 4px;
            background: transparent;
            cursor: crosshair;
            user-select: none;
            -webkit-user-select: none;
        }

        .history-table-container {
            overflow-x: auto;
            overflow-y: auto;
            max-height: 360px;
            border: 1px solid #161b22;
            border-radius: 6px;
            margin-top: 4px;
        }

        .history-table {
            width: 100%;
            border-collapse: collapse;
            font-family: "SF Mono", "Geist Mono", "Roboto Mono", monospace;
            font-size: 0.72rem;
            background: #080a0e;
        }

        .history-table th {
            position: sticky;
            top: 0;
            z-index: 1;
            background: #161b22;
            color: #8b949e;
            padding: 8px 10px;
            text-align: left;
            font-weight: 600;
            border-bottom: 1px solid #21262d;
            letter-spacing: 0.02em;
            white-space: nowrap;
        }

        .history-table td {
            padding: 7px 10px;
            border-bottom: 1px solid #161b22;
            white-space: nowrap;
        }

        .history-table tr:last-child td {
            border-bottom: none;
        }

        /* Animações estilo Remotion para a Onda de Performance */
        @keyframes waveStrokeAnim {
            0% {
                stroke-dashoffset: 1400;
                opacity: 0;
            }
            10% {
                opacity: 1;
            }
            100% {
                stroke-dashoffset: 0;
                opacity: 1;
            }
        }

        @keyframes waveAreaFade {
            0% {
                opacity: 0;
                transform: translateY(6px);
            }
            100% {
                opacity: 1;
                transform: translateY(0);
            }
        }

        @keyframes waveDotPop {
            0% {
                opacity: 0;
                transform: scale(0);
            }
            60% {
                opacity: 1;
                transform: scale(1.35);
            }
            100% {
                opacity: 1;
                transform: scale(1);
            }
        }

        .wave-line {
            stroke-dasharray: 1400;
            stroke-dashoffset: 1400;
            animation: waveStrokeAnim 1.4s cubic-bezier(0.16, 1, 0.3, 1) forwards;
        }

        .wave-area {
            opacity: 0;
            animation: waveAreaFade 1.2s cubic-bezier(0.16, 1, 0.3, 1) 0.3s forwards;
        }

        .wave-dot {
            opacity: 0;
            transform-box: fill-box;
            transform-origin: center;
            animation: waveDotPop 0.5s cubic-bezier(0.34, 1.56, 0.64, 1) forwards;
            transition: r 0.2s ease, filter 0.2s ease;
            cursor: pointer;
        }

        .wave-dot:hover {
            r: 6;
            filter: drop-shadow(0 0 6px rgba(14, 203, 129, 0.8));
        }

        .wave-tag {
            opacity: 0;
            animation: waveAreaFade 0.7s ease 0.6s forwards;
        }

        /* Faixa horizontal de estrategias em execucao (live + paper) */
        .strategy-strip-wrap {
            display: flex;
            align-items: stretch;
            gap: 4px;
            margin-bottom: 10px;
        }

        .strategy-strip {
            display: flex;
            gap: 6px;
            flex: 1 1 auto;
            min-width: 0;
            overflow-x: auto;
            scroll-snap-type: x proximity;
            scroll-behavior: smooth;
            padding: 2px 10px 6px 10px;
            scroll-padding-left: 10px;
            scrollbar-width: thin;
            scrollbar-color: #363945 transparent;
        }

        .strategy-strip::-webkit-scrollbar { height: 4px; }
        .strategy-strip::-webkit-scrollbar-thumb { background: #363945; border-radius: 2px; }

        .strip-nav {
            flex: 0 0 auto;
            width: 22px;
            border: 1px solid #363945;
            background: #1b1c24;
            color: #9ca3af;
            border-radius: 6px;
            font-size: 1rem;
            line-height: 1;
            cursor: pointer;
            padding: 0;
        }

        .strip-nav:hover { color: #f3f4f6; border-color: #4b5563; }

        .strat-card {
            scroll-snap-align: start;
            flex: 0 0 auto;
            width: 152px;
            display: flex;
            flex-direction: column;
            gap: 3px;
            text-align: left;
            background: #15161d;
            border: 1px solid #2a2c36;
            border-radius: 7px;
            padding: 7px 9px;
            color: #d1d5db;
            font-family: inherit;
            cursor: pointer;
            transition: border-color .15s ease, background .15s ease;
        }

        .strat-card:hover { border-color: #4b5563; background: #1b1c24; }
        .strat-card.active { border-color: #0ecb81; background: rgba(14, 203, 129, 0.08); }
        .strat-card.paper.active { border-color: #3b82f6; background: rgba(59, 130, 246, 0.10); }
        .strat-card.stale { opacity: .55; }

        .strat-card-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }

        .mode-badge {
            font-size: .75rem;
            font-weight: 800;
            letter-spacing: .06em;
            padding: 1px 5px;
            border-radius: 3px;
            font-family: "SF Mono", "Geist Mono", monospace;
        }

        .mode-badge.live { background: rgba(14, 203, 129, .15); color: #0ecb81; border: 1px solid rgba(14, 203, 129, .35); }
        .mode-badge.paper { background: rgba(59, 130, 246, .15); color: #60a5fa; border: 1px solid rgba(59, 130, 246, .35); }

        .dir-dot { width: 7px; height: 7px; border-radius: 50%; background: #6b7280; }
        .dir-dot.long { background: #0ecb81; }
        .dir-dot.short { background: #f6465d; }

        .strat-card-name { font-size: .75rem; font-weight: 700; color: #f3f4f6; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .strat-card-sub { font-size: .7rem; color: #8b949e; font-family: "SF Mono", monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .strat-card-pct { font-size: .75rem; font-weight: 700; font-family: "SF Mono", monospace; color: #8b949e; }
        .strat-card-pct.pos { color: #0ecb81; }
        .strat-card-pct.neg { color: #f6465d; }

        /* Painel de paper trading */
        .paper-panel {
            background: #11131a;
            border: 1px solid #2a2c36;
            border-radius: 8px;
            padding: 12px 14px;
            margin-bottom: 10px;
        }

        .paper-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
        .paper-name { flex: 1 1 auto; font-weight: 700; color: #f3f4f6; font-size: .85rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .paper-dir { font-family: "SF Mono", monospace; font-size: .65rem; font-weight: 800; padding: 2px 7px; border-radius: 4px; background: #262730; color: #9ca3af; }
        .paper-dir.long { color: #0ecb81; }
        .paper-dir.short { color: #f6465d; }

        .paper-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px 12px; }
        .paper-grid .val-mono { font-size: .78rem; }

        @media (max-width: 560px) {
            .paper-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        }

        /* Movimento: tokens, entradas escalonadas e feedback */
        :root {
            --ease-out: cubic-bezier(.16, 1, .3, 1);
            --motion-fast: 140ms;
            --motion-base: 240ms;
        }

        .val-mono, .val-pct-highlight, .val-total-highlight, .val-real-secondary,
        .strat-card-pct, .uptime-display, .cockpit-pnl, .paper-grid .val-mono {
            font-variant-numeric: tabular-nums;
        }

        @keyframes revealUp {
            from { opacity: 0; transform: translateY(8px); }
            to { opacity: 1; transform: none; }
        }

        @keyframes valuePop {
            0% { opacity: .35; transform: translateY(2px); }
            100% { opacity: 1; transform: none; }
        }

        .kpi-flash { animation: valuePop var(--motion-base) var(--ease-out); }

        .panel-anim {
            opacity: 0;
            transform: translateY(-4px);
            transition: opacity var(--motion-base) var(--ease-out), transform var(--motion-base) var(--ease-out);
        }

        .panel-anim.is-visible { opacity: 1; transform: none; }

        .history-table tbody tr { transition: background-color var(--motion-fast) linear; }
        .history-table tbody tr:hover { background: #0d1117; }

        .strat-card:active { transform: scale(.98); }
        .strip-nav:active:not(:disabled) { transform: scale(.94); }
        .strip-nav:disabled { opacity: .35; cursor: default; }

        .strat-card:focus-visible, .strip-nav:focus-visible, #start-strat-btn:focus-visible {
            outline: 2px solid #0ecb81;
            outline-offset: 2px;
        }
        .strat-card.paper:focus-visible { outline-color: #60a5fa; }

        #start-strat-btn {
            transition: transform var(--motion-fast) var(--ease-out), filter var(--motion-fast) var(--ease-out);
        }
        #start-strat-btn:hover { filter: brightness(1.08); }
        #start-strat-btn:active { transform: scale(.97); }
        #start-strat-btn:disabled { opacity: .6; cursor: wait; }

        @media (prefers-reduced-motion: no-preference) {
            .reveal { animation: revealUp .5s var(--ease-out) both; animation-delay: calc(var(--i, 0) * 60ms); }
        }

        @media (prefers-reduced-motion: reduce) {
            *, *::before, *::after {
                animation-duration: .001ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: .001ms !important;
                scroll-behavior: auto !important;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <!-- 1. Barra Superior Consolidada -->
        <div class="terminal-bar reveal" style="--i: 0;">
            <div class="strategy-brand">
                <div class="strategy-title" id="active-strategy-name">Apex Dinamics (Lite-3.8)</div>
                <div class="pair-container">
                    <span class="pair-badge" id="symbol-badge">SOL/USDT</span>
                    <span class="pill-muted" id="timeframe-badge">5m</span>
                </div>
            </div>
            <div class="uptime-col">
                <div id="active-status-box">
                    <div style="display: flex; align-items: center; gap: 5px; justify-content: flex-end;">
                        <span class="pulse-dot stopped" id="pulse-indicator"></span>
                        <span class="uptime-label" id="uptime-status-label">SYNC</span>
                    </div>
                    <div class="uptime-display" id="uptime-display">--h --m</div>
                    <div class="sync-time-client">
                        Atualizado: <span id="sync-clock">--:--:--</span>
                    </div>
                </div>
                <button id="start-strat-btn" onclick="startSelectedStrategy()" style="display: none; background: #0ecb81; color: #000; border: none; border-radius: 6px; padding: 6px 16px; font-weight: 700; font-size: 0.78rem; cursor: pointer;">Iniciar</button>
            </div>
        </div>
        <div class="capsule-subbar reveal" style="--i: 1;">
            <div class="capsule-faded" id="capsule-text">Aguardando gatilho de entrada</div>
        </div>

        <div class="data-banner panel-anim" id="data-banner" role="status" aria-live="polite" style="display: none;"></div>

        <!-- Faixa horizontal de estratégias em execução (live + paper) -->
        <div class="strategy-strip-wrap reveal" style="--i: 2;">
            <button type="button" class="strip-nav" onclick="scrollStrategyStrip(-1)" aria-label="Estratégias anteriores">‹</button>
            <div class="strategy-strip" id="strategy-strip" role="listbox" aria-label="Estratégias em execução" onscroll="updateStripNav()"></div>
            <button type="button" class="strip-nav" onclick="scrollStrategyStrip(1)" aria-label="Próximas estratégias">›</button>
        </div>

        <!-- 2. Cockpit da Posição (Exibido apenas em operação) -->
        <div class="cockpit-box panel-anim" id="cockpit-box">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div style="display: flex; align-items: center; gap: 6px;">
                    <span id="pos-side-badge" style="background: #0ecb81; color: #000; font-weight: 800; font-size: 0.68rem; padding: 2px 6px; border-radius: 3px; font-family: monospace;">
                        LONG 5X
                    </span>
                    <span id="pos-since" style="font-size: 0.7rem; color: #8b949e; font-family: monospace;">Desde --:--:-- UTC</span>
                </div>
                <div class="label-micro">PnL Não Realizado (ROE)</div>
            </div>
            <div class="cockpit-pnl" id="cockpit-pnl">
                +0,0000 USDT <span style="font-size: 1rem; font-weight: 500;">(+0,00%)</span>
            </div>
            <div class="grid-data-strip">
                <div>
                    <div class="label-micro">Entrada</div>
                    <div class="val-mono" id="pos-entry">$0,00</div>
                </div>
                <div>
                    <div class="label-micro">Atual</div>
                    <div class="val-mono" id="pos-current">$0,00</div>
                </div>
                <div>
                    <div class="label-micro">Stop Loss</div>
                    <div class="val-mono" id="pos-stop" style="color: #f6465d;">$0,00</div>
                </div>
                <div>
                    <div class="label-micro">Take Profit</div>
                    <div class="val-mono" id="pos-target" style="color: #0ecb81;">$0,00</div>
                </div>
            </div>
        </div>

        <!-- 2b. Painel de Paper Trading (substitui o cockpit quando selecionado) -->
        <div class="paper-panel panel-anim" id="paper-panel" style="display: none;">
            <div class="paper-head">
                <span class="mode-badge paper">PAPER</span>
                <span class="paper-name" id="paper-name">--</span>
                <span class="paper-dir flat" id="paper-dir">--</span>
            </div>
            <div class="paper-grid">
                <div><div class="label-micro">Equity MTM</div><div class="val-mono" id="paper-equity">--</div></div>
                <div><div class="label-micro">Retorno</div><div class="val-mono" id="paper-net">--</div></div>
                <div><div class="label-micro">Realizado</div><div class="val-mono" id="paper-realized">--</div></div>
                <div><div class="label-micro">Não realizado</div><div class="val-mono" id="paper-unrealized">--</div></div>
                <div><div class="label-micro">Fees</div><div class="val-mono" id="paper-fees">--</div></div>
                <div><div class="label-micro">Funding</div><div class="val-mono" id="paper-funding">--</div></div>
                <div><div class="label-micro">Ciclos</div><div class="val-mono" id="paper-cycles">--</div></div>
                <div><div class="label-micro">Fills M/T</div><div class="val-mono" id="paper-fills">--</div></div>
                <div><div class="label-micro">Max DD</div><div class="val-mono" id="paper-dd">--</div></div>
                <div><div class="label-micro">Post-only rej.</div><div class="val-mono" id="paper-po">--</div></div>
                <div><div class="label-micro">Slots / Pend.</div><div class="val-mono" id="paper-slots">--</div></div>
                <div><div class="label-micro">Config hash</div><div class="val-mono" id="paper-hash">--</div></div>
            </div>
        </div>

        <!-- 3. KPIs em Linha Única (antes do gráfico: PnL primeiro no mobile) -->
        <div class="kpi-row reveal" style="--i: 3;">
            <div class="kpi-item">
                <div class="label-micro" id="kpi-label-total" title="Patrimônio total: saldo em conta + posição aberta (ou equity da shadow selecionada)">Patrimônio</div>
                <div class="val-total-highlight">
                    $<span id="bal-total">0,00</span>
                </div>
            </div>
            <div class="kpi-item">
                <div class="label-micro" id="kpi-label-today" title="Resultado de hoje (USDT e % sobre o capital) ou PnL realizado da shadow">PnL Hoje</div>
                <div class="val-pct-highlight" id="pnl-today-pct">+0,00%</div>
                <div class="val-real-secondary" id="pnl-today-usdt">+0,00 USDT</div>
            </div>
            <div class="kpi-item">
                <div class="label-micro" id="kpi-label-30d" title="PnL acumulado dos últimos 30 dias com trades fechados ou retorno líquido da shadow">PNL 30D</div>
                <div class="val-pct-highlight" id="pnl-30d-pct">+0,00%</div>
                <div class="val-real-secondary" id="pnl-30d-usdt">+0,00 USDT</div>
            </div>
        </div>

        <!-- 4. Gráfico TradingView Streaming em Tempo Real -->
        <div class="chart-box">
            <div id="tradingview_chart"></div>
            <div class="tv-bottom-mask"></div>
            <!-- Linhas de Ordens Ativas sobre o Gráfico (Entrada, Stop, Alvo) -->
            <div id="orders-overlay" class="orders-overlay" style="display: none;">
                <div id="line-stop" class="order-line line-stop">
                    <span class="order-line-label label-stop">
                        <span class="order-label-tag">SL</span>
                        <span id="label-val-stop">$0,00</span>
                    </span>
                </div>
                <div id="line-entry" class="order-line line-entry">
                    <span class="order-line-label label-entry">
                        <span class="order-label-tag" id="label-tag-entry">ENTRADA</span>
                        <span id="label-val-entry">$0,00</span>
                    </span>
                </div>
                <div id="line-target" class="order-line line-target">
                    <span class="order-line-label label-target">
                        <span class="order-label-tag">TP</span>
                        <span id="label-val-target">$0,00</span>
                    </span>
                </div>
            </div>
        </div>

        <!-- 5. Performance Cumulativa Livre no Fundo da Página -->
        <div class="perf-section reveal" id="perf-section" style="--i: 4;">
            <!-- Gráfico Expandido Livre no Fundo (Sem Container Quadrado) -->
            <div class="perf-graph-canvas" id="history-svg-box">
                <!-- SVG cumulativo de onda gerado dinamicamente -->
            </div>

            <!-- Tabela Histórica Aberta -->
            <div class="history-table-container">
                <table class="history-table">
                    <thead>
                        <tr>
                            <th>DATA</th>
                            <th style="text-align: right;">PNL</th>
                            <th style="text-align: right;">ACUMULADO</th>
                            <th style="text-align: right;">SALDO</th>
                        </tr>
                    </thead>
                    <tbody id="history-table-body">
                        <!-- Linhas geradas dinamicamente -->
                    </tbody>
                </table>
            </div>
        </div>
    </div>

    <!-- Scripts Leves (TradingView + Poller Nativo de 40 Linhas) -->
    <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
    <script>
        let tvWidget = null;
        let currentSymbol = "";

        function initTradingView(symbolStr, timeframe) {
            let clean = (symbolStr || "SOL/USDT").split("/")[0].toUpperCase();
            let tvSym = "KUCOIN:" + clean + "USDT.P";
            let tfMap = {"1m":"1", "3m":"3", "5m":"5", "15m":"15", "30m":"30", "1h":"60", "2h":"120", "4h":"240", "1d":"D"};
            let interval = tfMap[timeframe] || "5";

            let chartKey = tvSym + ":" + interval;
            if (currentSymbol === chartKey) return;
            currentSymbol = chartKey;

            document.getElementById("tradingview_chart").innerHTML = "";
            tvWidget = new TradingView.widget({
                "autosize": true,
                "symbol": tvSym,
                "interval": interval,
                "timezone": "America/Sao_Paulo",
                "theme": "dark",
                "style": "1",
                "locale": "pt",
                "enable_publishing": false,
                "allow_symbol_change": false,
                "container_id": "tradingview_chart",
                "hide_side_toolbar": true,
                "hide_top_toolbar": true,
                "hide_legend": true,
                "save_image": false,
                "noLogoOverlay": true,
                "backgroundColor": "#080a0e",
                "gridColor": "rgba(22, 27, 34, 0.35)",
                "toolbar_bg": "#080a0e",
                "withdateranges": false,
                "details": false,
                "hotlist": false,
                "calendar": false,
                "hide_volume": true,
                "disabled_features": [
                    "widget_logo",
                    "timeframes_toolbar",
                    "time_scale",
                    "scales_date_format",
                    "scales_time_hours_format",
                    "pane_context_menu",
                    "chart_zoom",
                    "chart_scroll"
                ],
                "overrides": {
                    "paneProperties.background": "#080a0e",
                    "paneProperties.backgroundType": "solid",
                    "paneProperties.horzGridProperties.color": "rgba(22, 27, 34, 0.35)",
                    "paneProperties.vertGridProperties.color": "rgba(22, 27, 34, 0.35)",
                    "scalesProperties.showTimeScale": false,
                    "scalesProperties.lineColor": "transparent",
                    "scalesProperties.textColor": "#8b949e",
                    "scalesProperties.backgroundColor": "#080a0e",
                    "timeScale.visible": false,
                    "timeScale.borderVisible": false,
                    "mainSeriesProperties.candleStyle.borderColor": "#080a0e"
                }
            });
        }

        function fmtPt(val, dec = 2) {
            if (val === null || val === undefined || isNaN(val)) return "0," + "0".repeat(dec);
            return Number(val).toFixed(dec).replace(".", ",");
        }

        function buildContinuousCumulative(history) {
            if (!history || history.length === 0) return [];
            let byDay = {};
            history.forEach(x => { byDay[x.day] = x; });

            let todayStr = new Date().toISOString().slice(0, 10);
            let days = Object.keys(byDay).sort();
            if (!byDay[todayStr]) {
                days.push(todayStr);
            }

            let continuous = [];
            let cum = 0;
            let lastEndBal = byDay[days[0]] ? (byDay[days[0]].init_balance || 0) : 0;

            days.forEach(dayStr => {
                let parts = dayStr.split("-");
                let y = parts[0], m = parts[1], d = parts[2];
                let yy = String(y).slice(-2);
                let dayFormatted = `${d}/${m}/${yy}`;

                if (byDay[dayStr]) {
                    let item = byDay[dayStr];
                    cum += Number(item.pnl_usdt || 0);
                    lastEndBal = item.end_balance || lastEndBal;
                    continuous.push({
                        day: dayStr,
                        dayFormatted: dayFormatted,
                        dayLabel: `${d}/${m}`,
                        fullDay: `${d}/${m}/${y}`,
                        pnl_day: Number(item.pnl_usdt || 0),
                        pnl_cum: cum,
                        balance: lastEndBal,
                        has_trade: true
                    });
                } else {
                    // Dia atual sem trade: adiciona apenas o ponto de hoje ao cálculo
                    continuous.push({
                        day: dayStr,
                        dayFormatted: dayFormatted,
                        dayLabel: `${d}/${m}`,
                        fullDay: `${d}/${m}/${y}`,
                        pnl_day: 0,
                        pnl_cum: cum,
                        balance: lastEndBal,
                        has_trade: false
                    });
                }
            });
            return continuous;
        }

        let currentWavePts = [];
        let currentBaseBalance = 35.0;

        function calcWaveCumPct(val) {
            return currentBaseBalance > 0 ? (val / currentBaseBalance) * 100 : 0;
        }

        function renderSvgChart(history) {
            if (!history || history.length === 0) return "";
            let continuous = buildContinuousCumulative(history);
            if (continuous.length === 0) return "";

            let n = continuous.length;
            let w = 580, h = 290;
            let padX = 14, padTop = 60, padBottom = 52;
            let usableW = w - 2 * padX;
            let usableH = h - padTop - padBottom;

            // Determinar capital base inicial da série para cálculo percentual
            if (continuous.length > 0) {
                if (continuous[0].init_balance && continuous[0].init_balance > 0) {
                    currentBaseBalance = continuous[0].init_balance;
                } else if (continuous[0].balance) {
                    currentBaseBalance = Math.max(1, continuous[0].balance - continuous[0].pnl_cum);
                }
            }

            let allVals = continuous.map(x => x.pnl_cum);
            let minVal = Math.min(...allVals);
            let maxVal = Math.max(...allVals);

            // Bounds com respiro para as tags flutuantes de Máx e Mín
            let rangeMin = Math.min(minVal, 0);
            let rangeMax = Math.max(maxVal, 0.01);
            let marginY = (rangeMax - rangeMin) * 0.15 || 0.06;
            rangeMax += marginY;
            rangeMin -= marginY;
            let range = rangeMax - rangeMin;

            let yZero = padTop + ((rangeMax - 0) / range) * usableH;
            let step = usableW / Math.max(n - 1, 1);

            let pts = [];
            continuous.forEach((item, i) => {
                let cx = padX + (n > 1 ? i * step : usableW / 2);
                let cy = padTop + ((rangeMax - item.pnl_cum) / range) * usableH;
                pts.push({
                    cx,
                    cy,
                    pnl_cum: item.pnl_cum,
                    pnl_day: item.pnl_day,
                    day: item.day,
                    dayFormatted: item.dayFormatted,
                    dayLabel: item.dayLabel,
                    fullDay: item.fullDay,
                    has_trade: item.has_trade,
                    balance: item.balance
                });
            });

            currentWavePts = pts;

            // Identificar Máxima e Mínima
            let maxPt = pts.reduce((prev, curr) => curr.pnl_cum > prev.pnl_cum ? curr : prev);
            let minPt = pts.reduce((prev, curr) => curr.pnl_cum < prev.pnl_cum ? curr : prev);

            let maxPct = calcWaveCumPct(maxPt.pnl_cum);
            let sMaxPct = maxPct > 0 ? "+" : "";
            let sMaxUsdt = maxPt.pnl_cum > 0 ? "+" : "";
            let maxPctStr = `${sMaxPct}${fmtPt(maxPct, 2)}%`;
            let maxUsdtStr = `${sMaxUsdt}${fmtPt(maxPt.pnl_cum, 2)} USDT`;

            let minPct = calcWaveCumPct(minPt.pnl_cum);
            let sMinPct = minPct > 0 ? "+" : "";
            let sMinUsdt = minPt.pnl_cum > 0 ? "+" : "";
            let minPctStr = `${sMinPct}${fmtPt(minPct, 2)}%`;
            let minUsdtStr = `${sMinUsdt}${fmtPt(minPt.pnl_cum, 2)} USDT`;

            // Caminho Bézier fluido (Spline tipo onda)
            let pathLine = `M ${pts[0].cx.toFixed(1)},${pts[0].cy.toFixed(1)}`;
            let pathArea = `M ${pts[0].cx.toFixed(1)},${yZero.toFixed(1)} L ${pts[0].cx.toFixed(1)},${pts[0].cy.toFixed(1)}`;

            for (let i = 1; i < pts.length; i++) {
                let p0 = pts[i - 1];
                let p1 = pts[i];
                let cpx = (p0.cx + p1.cx) / 2;
                let seg = ` C ${cpx.toFixed(1)},${p0.cy.toFixed(1)} ${cpx.toFixed(1)},${p1.cy.toFixed(1)} ${p1.cx.toFixed(1)},${p1.cy.toFixed(1)}`;
                pathLine += seg;
                pathArea += seg;
            }
            pathArea += ` L ${pts[pts.length - 1].cx.toFixed(1)},${yZero.toFixed(1)} Z`;

            let zeroPct = Math.max(0, Math.min(100, ((yZero / h) * 100))).toFixed(1);

            let svg = `<svg id="perf-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMin meet" style="width: 100%; height: auto; display: block; overflow: visible; margin: 0; padding: 0;">`;
            svg += `<defs>
                <linearGradient id="waveAreaGrad" x1="0" y1="0" x2="0" y2="100%">
                    <stop offset="0%" stop-color="#0ecb81" stop-opacity="0.32" />
                    <stop offset="${zeroPct}%" stop-color="#0ecb81" stop-opacity="0.03" />
                    <stop offset="${zeroPct}%" stop-color="#f6465d" stop-opacity="0.03" />
                    <stop offset="100%" stop-color="#f6465d" stop-opacity="0.32" />
                </linearGradient>
                <linearGradient id="waveStrokeGrad" x1="0" y1="0" x2="0" y2="100%">
                    <stop offset="0%" stop-color="#0ecb81" />
                    <stop offset="${zeroPct}%" stop-color="#0ecb81" />
                    <stop offset="${zeroPct}%" stop-color="#f6465d" />
                    <stop offset="100%" stop-color="#f6465d" />
                </linearGradient>
            </defs>`;

            // Linha zero tracejada sutil
            svg += `<line x1="${padX}" y1="${yZero.toFixed(1)}" x2="${w - padX}" y2="${yZero.toFixed(1)}" stroke="#21262d" stroke-width="1.2" stroke-dasharray="3,3" />`;

            // Área preenchida tipo onda
            svg += `<path d="${pathArea}" fill="url(#waveAreaGrad)" class="wave-area" />`;

            // Linha suave animada
            svg += `<path d="${pathLine}" fill="none" stroke="url(#waveStrokeGrad)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" class="wave-line" />`;

            // Linha vertical guia para interação (oculta inicialmente)
            svg += `<line id="svg-crosshair" x1="0" y1="${padTop - 6}" x2="0" y2="${h - padBottom + 6}" stroke="#4b5563" stroke-width="1.2" stroke-dasharray="3,3" style="opacity:0; transition:all 0.15s ease;" />`;
            // Ponto flutuante de seleção
            svg += `<circle id="svg-hover-dot" cx="0" cy="0" r="5" fill="#0ecb81" stroke="#ffffff" stroke-width="2" style="opacity:0; transition:all 0.15s ease;" />`;

            // Textos minimalistas nas extremidades da linha guia (sem modal flutuante)
            svg += `<text id="svg-crosshair-pnl" x="0" y="16" fill="#e5e7eb" font-size="11.5" font-family="monospace" font-weight="600" text-anchor="middle" style="opacity:0; pointer-events:none; transition:opacity 0.15s ease;">--</text>`;
            svg += `<text id="svg-crosshair-date" x="0" y="${h - 10}" fill="#d1d5db" font-size="11.5" font-family="monospace" font-weight="500" text-anchor="middle" style="opacity:0; pointer-events:none; transition:opacity 0.15s ease;">--</text>`;

            // Marcadores de pico e vale na curva (círculos discretos com anel externo)
            svg += `<circle cx="${maxPt.cx.toFixed(1)}" cy="${maxPt.cy.toFixed(1)}" r="5.5" fill="#0ecb81" stroke="#080a0e" stroke-width="2.5" class="wave-dot" />`;
            svg += `<circle cx="${minPt.cx.toFixed(1)}" cy="${minPt.cy.toFixed(1)}" r="5.5" fill="#f6465d" stroke="#080a0e" stroke-width="2.5" class="wave-dot" />`;

            // Cards Flutuantes de Grande Porte para Máxima e Mínima (com %)
            let tagW = 166;
            let tagH = 38;

            // Card Flutuante MÁXIMO acima da bolinha verde
            let maxTagX = Math.max(padX + tagW / 2 + 2, Math.min(w - padX - tagW / 2 - 2, maxPt.cx));
            let maxTagY = Math.max(3, maxPt.cy - tagH - 6);

            svg += `<g class="chart-tag chart-tag-max" style="pointer-events: none; filter: drop-shadow(0px 3px 6px rgba(0,0,0,0.6));">
                <line x1="${maxPt.cx.toFixed(1)}" y1="${(maxPt.cy - 6).toFixed(1)}" x2="${maxTagX.toFixed(1)}" y2="${(maxTagY + tagH).toFixed(1)}" stroke="rgba(14,203,129,0.55)" stroke-width="1.5" stroke-dasharray="2,2" />
                <rect x="${(maxTagX - tagW / 2).toFixed(1)}" y="${maxTagY.toFixed(1)}" width="${tagW}" height="${tagH}" rx="7" fill="#07140e" stroke="#0ecb81" stroke-width="1.8" />
                <text x="${maxTagX.toFixed(1)}" y="${(maxTagY + 16).toFixed(1)}" fill="#0ecb81" font-size="13" font-family="'SF Mono', 'Geist Mono', monospace" font-weight="800" text-anchor="middle">▲ MÁX: ${maxPctStr}</text>
                <text x="${maxTagX.toFixed(1)}" y="${(maxTagY + 30).toFixed(1)}" fill="#9ca3af" font-size="10.5" font-family="'SF Mono', 'Geist Mono', monospace" font-weight="600" text-anchor="middle">${maxUsdtStr} (${maxPt.dayFormatted})</text>
            </g>`;

            // Card Flutuante MÍNIMO abaixo da bolinha vermelha
            let minTagX = Math.max(padX + tagW / 2 + 2, Math.min(w - padX - tagW / 2 - 2, minPt.cx));
            let minTagY = Math.min(h - tagH - 6, minPt.cy + 10);

            svg += `<g class="chart-tag chart-tag-min" style="pointer-events: none; filter: drop-shadow(0px 3px 6px rgba(0,0,0,0.6));">
                <line x1="${minPt.cx.toFixed(1)}" y1="${(minPt.cy + 6).toFixed(1)}" x2="${minTagX.toFixed(1)}" y2="${(minTagY).toFixed(1)}" stroke="rgba(246,70,93,0.55)" stroke-width="1.5" stroke-dasharray="2,2" />
                <rect x="${(minTagX - tagW / 2).toFixed(1)}" y="${minTagY.toFixed(1)}" width="${tagW}" height="${tagH}" rx="7" fill="#18090d" stroke="#f6465d" stroke-width="1.8" />
                <text x="${minTagX.toFixed(1)}" y="${(minTagY + 16).toFixed(1)}" fill="#f6465d" font-size="13" font-family="'SF Mono', 'Geist Mono', monospace" font-weight="800" text-anchor="middle">▼ MÍN: ${minPctStr}</text>
                <text x="${minTagX.toFixed(1)}" y="${(minTagY + 30).toFixed(1)}" fill="#fda4af" font-size="10.5" font-family="'SF Mono', 'Geist Mono', monospace" font-weight="600" text-anchor="middle">${minUsdtStr} (${minPt.dayFormatted})</text>
            </g>`;

            svg += "</svg>";

            // Agenda acoplamento de eventos de toque/clique no SVG
            setTimeout(bindGraphEvents, 60);

            return svg;
        }

        function bindGraphEvents() {
            let svgEl = document.getElementById("perf-svg");
            if (!svgEl || !currentWavePts || currentWavePts.length === 0) return;

            function onInteract(e) {
                let rect = svgEl.getBoundingClientRect();
                let clientX = e.touches ? e.touches[0].clientX : e.clientX;
                let svgX = (clientX - rect.left) * (580 / rect.width);

                let closest = currentWavePts.reduce((prev, curr) => Math.abs(curr.cx - svgX) < Math.abs(prev.cx - svgX) ? curr : prev);

                let cross = document.getElementById("svg-crosshair");
                let dot = document.getElementById("svg-hover-dot");
                let crossPnl = document.getElementById("svg-crosshair-pnl");
                let crossDate = document.getElementById("svg-crosshair-date");

                if (cross) {
                    cross.setAttribute("x1", closest.cx.toFixed(1));
                    cross.setAttribute("x2", closest.cx.toFixed(1));
                    cross.style.opacity = "1";
                }
                if (dot) {
                    dot.setAttribute("cx", closest.cx.toFixed(1));
                    dot.setAttribute("cy", closest.cy.toFixed(1));
                    dot.setAttribute("fill", closest.pnl_cum >= 0 ? "#0ecb81" : "#f6465d");
                    dot.style.opacity = "1";
                }
                if (crossPnl) {
                    let sCum = closest.pnl_cum > 0 ? "+" : "";
                    let curPct = calcWaveCumPct(closest.pnl_cum);
                    let sCurPct = curPct > 0 ? "+" : "";
                    let topX = Math.max(75, Math.min(505, closest.cx));
                    crossPnl.setAttribute("x", topX.toFixed(1));
                    crossPnl.textContent = `${sCurPct}${fmtPt(curPct, 2)}%  ${sCum}${fmtPt(closest.pnl_cum, 2)} USDT`;
                    crossPnl.style.opacity = "1";
                }
                if (crossDate) {
                    let botX = Math.max(36, Math.min(544, closest.cx));
                    crossDate.setAttribute("x", botX.toFixed(1));
                    crossDate.textContent = closest.dayFormatted;
                    crossDate.style.opacity = "1";
                }
            }

            svgEl.onclick = onInteract;
            svgEl.ontouchstart = onInteract;
            svgEl.ontouchmove = onInteract;
        }

        function formatDuration(str) {
            if (!str || str === "N/A" || str === "Parado") return "Parado";
            str = str.trim();
            if (str.includes("h") || str.includes("m")) return str;
            let dayMatch = str.match(/^(\\d+)[dD]\\s*(\\d+):(\\d+)$/);
            if (dayMatch) {
                return `${dayMatch[1]}d ${parseInt(dayMatch[2], 10)}h ${dayMatch[3]}m`;
            }
            let timeMatch = str.match(/^(\\d+):(\\d+)$/);
            if (timeMatch) {
                return `${parseInt(timeMatch[1], 10)}h ${timeMatch[2]}m`;
            }
            return str;
        }

        let currentStrategyId = "apex_dinamics";
        let lastSnapshotData = null;
        let paperRunner = null;

        // Mostra com transição; esconde imediatamente (painéis informativos).
        function reveal(el, show, display = "block") {
            if (!el) return;
            if (show) {
                el.style.display = display;
                requestAnimationFrame(() => el.classList.add("is-visible"));
            } else {
                el.classList.remove("is-visible");
                el.style.display = "none";
            }
        }

        function flashIfChanged(el, text) {
            if (!el || el.innerText === text) return;
            el.innerText = text;
            el.classList.remove("kpi-flash");
            void el.offsetWidth;
            el.classList.add("kpi-flash");
        }

        function updateStripNav() {
            let strip = document.getElementById("strategy-strip");
            let navs = document.querySelectorAll(".strip-nav");
            if (!strip || navs.length < 2) return;
            navs[0].disabled = strip.scrollLeft <= 2;
            navs[1].disabled = strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 2;
        }

        function onStrategyChange(stratId) {
            currentStrategyId = stratId;
            markActiveCard();
            fetchStatus();
        }

        function buildStrategyEntries(data) {
            let live = (data.available_strategies || []).map(s => ({ ...s, mode: "live" }));
            let paper = (data.paper_strategies || []).map(s => ({ ...s, mode: "paper" }));
            return live.concat(paper);
        }

        function renderStrategyStrip(entries) {
            let strip = document.getElementById("strategy-strip");
            if (!strip) return;
            let signature = entries.map(e => [
                e.id, e.mode, e.name, e.symbol, e.timeframe, e.direction, e.status,
                e.net_pct === undefined ? "" : e.net_pct,
                e.equity_usdt === undefined ? "" : e.equity_usdt
            ].join(":")).join("|");
            if (strip.dataset.signature !== signature) {
                strip.dataset.signature = signature;
                strip.innerHTML = entries.map(e => {
                    let isPaper = e.mode === "paper";
                    let pct = isPaper ? e.net_pct : null;
                    let hasPct = pct !== null && pct !== undefined;
                    let pctText = hasPct ? `${pct > 0 ? "+" : ""}${Number(pct).toFixed(2)}%` : "";
                    let pctCls = hasPct ? (pct > 0 ? "pos" : (pct < 0 ? "neg" : "")) : "";
                    let dir = (e.direction || "").toUpperCase();
                    let dirCls = dir === "LONG" ? "long" : (dir === "SHORT" ? "short" : "flat");
                    let statusCls = e.status === "stale" ? "stale" : "";
                    let cleanSym = (e.symbol || "").split(":")[0];
                    return `<button type="button" class="strat-card ${isPaper ? "paper" : "live"} ${statusCls}" data-id="${e.id}" onclick="onStrategyChange('${e.id}')" role="option">
                        <span class="strat-card-top">
                            <span class="mode-badge ${isPaper ? "paper" : "live"}">${isPaper ? "PAPER" : "LIVE"}</span>
                            <span class="dir-dot ${dirCls}" title="${dir || "FLAT"}"></span>
                        </span>
                        <span class="strat-card-name">${e.name || e.id}</span>
                        <span class="strat-card-sub">${cleanSym} · ${e.timeframe || ""}</span>
                        <span class="strat-card-pct ${pctCls}">${pctText}</span>
                    </button>`;
                }).join("");
            }
            markActiveCard();
            requestAnimationFrame(updateStripNav);
        }

        function markActiveCard() {
            document.querySelectorAll(".strat-card").forEach(c => {
                c.classList.toggle("active", c.dataset.id === currentStrategyId);
            });
        }

        function scrollStrategyStrip(dir) {
            let strip = document.getElementById("strategy-strip");
            if (strip) strip.scrollBy({ left: dir * Math.max(180, strip.clientWidth * 0.7), behavior: "smooth" });
        }

        function paperAgeLabel() {
            if (!paperRunner || paperRunner.status === "not_running") return "OFFLINE";
            if (paperRunner.status === "stale") return "STALE";
            let age = Number(paperRunner.age_sec);
            return isFinite(age) ? `hb ${Math.max(0, Math.round(age))}s` : "ONLINE";
        }

        function renderPaperPanel(s) {
            let panel = document.getElementById("paper-panel");
            if (!panel) return;
            if (!s) {
                reveal(panel, false);
                return;
            }
            reveal(panel, true);
            document.getElementById("paper-name").innerText = s.name || s.id;
            let dirEl = document.getElementById("paper-dir");
            let dir = (s.direction || "FLAT").toUpperCase();
            dirEl.innerText = s.draining ? dir + " · DRENANDO" : dir;
            dirEl.className = "paper-dir " + (dir === "LONG" ? "long" : (dir === "SHORT" ? "short" : ""));

            let signCls = v => (v > 0 ? "val-pnl-pos" : (v < 0 ? "val-pnl-neg" : "val-pnl-zero"));
            let set = (id, text, cls) => {
                let el = document.getElementById(id);
                if (!el) return;
                let changed = el.innerText !== text;
                el.innerText = text;
                if (cls !== undefined) el.className = "val-mono " + cls;
                if (changed) {
                    el.classList.remove("kpi-flash");
                    void el.offsetWidth;
                    el.classList.add("kpi-flash");
                }
            };
            set("paper-equity", "$" + fmtPt(s.equity_usdt || 0, 4), signCls(s.net_pct || 0));
            set("paper-net", `${(s.net_pct || 0) > 0 ? "+" : ""}${fmtPt(s.net_pct || 0, 2)}%`, signCls(s.net_pct));
            set("paper-realized", fmtPt(s.realized_pnl_usdt || 0, 4), signCls(s.realized_pnl_usdt));
            set("paper-unrealized", fmtPt(s.unrealized_pnl_usdt || 0, 4), signCls(s.unrealized_pnl_usdt));
            set("paper-fees", fmtPt(s.fees_usdt || 0, 4), "val-pnl-neg");
            set("paper-funding", fmtPt(s.funding_usdt || 0, 4), signCls(s.funding_usdt));
            set("paper-cycles", String(s.cycles || 0));
            set("paper-fills", `${s.maker_fills || 0}/${s.taker_fills || 0}`);
            set("paper-dd", (s.max_drawdown_pct === null || s.max_drawdown_pct === undefined) ? "--" : fmtPt(s.max_drawdown_pct, 2) + "%", "val-pnl-neg");
            set("paper-po", String(s.post_only_rejections || 0));
            set("paper-slots", `${s.open_slots || 0} / ${s.pending_orders || 0}`);
            set("paper-hash", s.config_hash || "--");
        }

        function updateOrdersOverlay(pos, currentPrice) {
            let overlayEl = document.getElementById("orders-overlay");
            if (!overlayEl) return;

            if (!pos || !pos.entrada || !pos.stop) {
                overlayEl.style.display = "none";
                return;
            }

            overlayEl.style.display = "block";

            let entry = parseFloat(pos.entrada) || 0;
            let stop = parseFloat(pos.stop) || 0;
            let target = parseFloat(pos.alvo) || 0;
            let curr = parseFloat(currentPrice) || entry;
            let isLong = (pos.side || "").toLowerCase() === "buy";

            // Se alvo não foi definido ou é 0, projeta pela amplitude ou 2x o risco
            if (!target || target <= 0) {
                let diff = Math.abs(entry - stop);
                target = isLong ? (entry + diff * 2) : (entry - diff * 2);
            }

            let all = [entry, stop, target, curr].filter(v => v > 0);
            let minP = Math.min(...all);
            let maxP = Math.max(...all);
            let span = maxP - minP;
            if (span <= 0) span = entry * 0.01;

            let padMin = minP - span * 0.22;
            let padMax = maxP + span * 0.22;
            let padSpan = padMax - padMin;

            // Altura total útil da área do gráfico (~290px)
            let chartHeight = 290;
            let topOffset = 24;
            let usableHeight = chartHeight - 52;

            function calcY(price) {
                let ratio = (padMax - price) / padSpan;
                ratio = Math.max(0.04, Math.min(0.96, ratio));
                return topOffset + (ratio * usableHeight);
            }

            let yTarget = calcY(target);
            let yEntry = calcY(entry);
            let yStop = calcY(stop);

            let elTarget = document.getElementById("line-target");
            let elEntry = document.getElementById("line-entry");
            let elStop = document.getElementById("line-stop");

            if (elTarget) elTarget.style.top = `${yTarget.toFixed(1)}px`;
            if (elEntry) elEntry.style.top = `${yEntry.toFixed(1)}px`;
            if (elStop) elStop.style.top = `${yStop.toFixed(1)}px`;

            let valTargetEl = document.getElementById("label-val-target");
            let valEntryEl = document.getElementById("label-val-entry");
            let valStopEl = document.getElementById("label-val-stop");
            let tagEntryEl = document.getElementById("label-tag-entry");

            if (valTargetEl) valTargetEl.innerText = "$" + fmtPt(target, 3);
            if (valEntryEl) valEntryEl.innerText = "$" + fmtPt(entry, 3);
            if (valStopEl) valStopEl.innerText = "$" + fmtPt(stop, 3);
            if (tagEntryEl) tagEntryEl.innerText = `ENTRADA (${isLong ? 'BUY' : 'SELL'})`;
        }

        function fmtHmUtc(raw) {
            if (!raw) return "--:--";
            let d = new Date(raw);
            if (isNaN(d.getTime())) {
                let m = String(raw).match(/(\\d{2}):(\\d{2})/);
                return m ? `${m[1]}:${m[2]}` : "--:--";
            }
            let hh = String(d.getUTCHours()).padStart(2, "0");
            let mm = String(d.getUTCMinutes()).padStart(2, "0");
            return `${hh}:${mm}`;
        }

        function renderDataBanner(data) {
            let el = document.getElementById("data-banner");
            if (!el) return;
            let msg = "";
            let warn = false;
            let age = data.snapshot_age_sec;
            if (data.fetch_error) {
                msg = `Falha ao atualizar dados: ${data.fetch_error}`;
            } else if (age !== null && age !== undefined && age > 180) {
                msg = `Dados com ${Math.round(age)}s de atraso; exibindo o último estado conhecido.`;
                warn = true;
            }
            if (!msg) {
                reveal(el, false);
                return;
            }
            let signature = (warn ? "warn:" : "err:") + msg;
            if (el.dataset.signature === signature && el.classList.contains("is-visible")) return;
            el.dataset.signature = signature;
            el.className = "data-banner panel-anim" + (warn ? " warn" : "");
            el.innerText = msg;
            reveal(el, true, "flex");
        }

        function updateUI(data) {
            lastSnapshotData = data;
            renderDataBanner(data);

            // Faixa de estratégias: live + paper trading
            let entries = buildStrategyEntries(data);
            paperRunner = data.paper_runner || paperRunner;
            if (!entries.some(e => e.id === currentStrategyId)) {
                currentStrategyId = (data.strategy_id && entries.some(e => e.id === data.strategy_id))
                    ? data.strategy_id : (entries[0] ? entries[0].id : "apex_dinamics");
            }
            renderStrategyStrip(entries);

            let activeStrat = entries.find(s => s.id === currentStrategyId) || entries[0] ||
                { id: "apex_dinamics", name: "Apex Dinamics (Lite-3.8)", symbol: data.symbol, timeframe: data.timeframe, mode: "live" };
            let isPaper = activeStrat.mode === "paper";
            let activeSymbol = activeStrat.symbol || data.symbol || "SOL/USDT:USDT";
            let activeTimeframe = activeStrat.timeframe || data.timeframe || "5m";

            // 1. Cabeçalho
            let cleanSym = activeSymbol.split(":")[0];
            document.getElementById("symbol-badge").innerText = cleanSym;
            document.getElementById("timeframe-badge").innerText = activeTimeframe;
            document.getElementById("active-strategy-name").innerText = activeStrat.name || activeStrat.id;

            let isSelectedActive = (currentStrategyId === (data.strategy_id || "apex_dinamics"));
            let activeBox = document.getElementById("active-status-box");
            let startBtn = document.getElementById("start-strat-btn");
            if (activeBox && startBtn) {
                activeBox.style.display = (isSelectedActive || isPaper) ? "block" : "none";
                startBtn.style.display = (!isPaper && !isSelectedActive) ? "inline-block" : "none";
            }

            let isRunning = isPaper
                ? (activeStrat.status === "running")
                : (data.uptime_str && data.uptime_str !== "Parado" && data.uptime_str !== "N/A");
            let pulseEl = document.getElementById("pulse-indicator");
            let labelEl = document.getElementById("uptime-status-label");
            if (pulseEl) {
                pulseEl.className = isRunning ? "pulse-dot" : "pulse-dot stopped";
            }
            if (labelEl) {
                labelEl.innerText = isPaper ? "PAPER" : (isRunning ? "ATIVO" : "STATUS");
            }
            document.getElementById("uptime-display").innerText = isPaper
                ? paperAgeLabel()
                : (isRunning ? formatDuration(data.uptime_str) : "PARADO");

            // Última atualização em fuso local
            if (data.last_updated) {
                try {
                    let d = new Date(data.last_updated);
                    let h = String(d.getHours()).padStart(2, "0");
                    let m = String(d.getMinutes()).padStart(2, "0");
                    let s = String(d.getSeconds()).padStart(2, "0");
                    document.getElementById("sync-clock").innerText = `${h}:${m}:${s}`;
                } catch(e) {}
            }

            // Cápsula de Status
            let capEl = document.getElementById("capsule-text");
            if (isPaper) {
                capEl.className = "capsule-faded";
                capEl.innerText = `${(activeStrat.direction || "FLAT").toUpperCase()} · ${activeStrat.cycles || 0} ciclos · ${activeStrat.draining ? "drenando" : "operando"} · ${activeStrat.config_hash || "sem hash"}`;
            } else if (data.circuit_breaker_active) {
                capEl.className = "capsule-faded cb-alert";
                capEl.innerText = "Pausa até " + (data.circuit_breaker_until || "liberação");
            } else if (data.open_position) {
                capEl.className = "capsule-faded";
                capEl.innerText = "Operação ativa no mercado";
            } else {
                capEl.className = "capsule-faded";
                capEl.innerText = "Aguardando gatilho de entrada";
            }

            // 2. Cockpit da Posição (somente estratégias live)
            let posBox = document.getElementById("cockpit-box");
            if (!isPaper && data.open_position) {
                reveal(posBox, true);
                let pos = data.open_position;
                let side = (pos.side || "").toUpperCase();
                let isLong = (side === "BUY" || side === "LONG");
                let badge = document.getElementById("pos-side-badge");
                badge.style.background = isLong ? "#0ecb81" : "#f6465d";
                badge.innerText = (isLong ? "LONG" : "SHORT") + " 5X";

                document.getElementById("pos-since").innerText = `Desde ${fmtHmUtc(pos.aberta_em)} UTC`;

                let uPnl = data.unrealized_pnl_usdt || 0;
                let uPct = data.unrealized_pnl_pct || 0;
                let pnlSign = uPnl > 0 ? "+" : "";
                let pnlEl = document.getElementById("cockpit-pnl");
                pnlEl.className = "cockpit-pnl " + (uPnl >= 0 ? "val-pnl-pos" : "val-pnl-neg");
                pnlEl.innerHTML = `${pnlSign}${fmtPt(uPnl, 4)} USDT <span style="font-size: 1rem; font-weight: 500;">(${pnlSign}${fmtPt(uPct, 2)}%)</span>`;

                document.getElementById("pos-entry").innerText = "$" + fmtPt(pos.entrada || 0, 3);
                document.getElementById("pos-current").innerText = "$" + fmtPt(data.price || pos.entrada || 0, 3);
                document.getElementById("pos-stop").innerText = "$" + fmtPt(pos.stop || 0, 3);
                document.getElementById("pos-target").innerText = "$" + fmtPt(pos.alvo || 0, 3);

                updateOrdersOverlay(pos, data.price);
            } else {
                reveal(posBox, false);
                updateOrdersOverlay(null, 0);
            }
            renderPaperPanel(isPaper ? activeStrat : null);

            // 3. Inicializa Gráfico da estratégia selecionada
            initTradingView(activeSymbol, activeTimeframe);

            // 4. KPIs
            let bal = data.balance_total !== null && data.balance_total !== undefined ? data.balance_total : (data.balance || 0);
            flashIfChanged(document.getElementById("bal-total"), fmtPt(bal, 2));

            let p30U = data.pnl_30d_usdt || 0;
            let p30Pct = data.pnl_30d_pct || 0;
            let p30Sign = p30U > 0 ? "+" : "";

            let balSubEl = document.getElementById("bal-30d-sub");
            if (balSubEl) {
                let colorCls = p30U > 0 ? "val-pnl-pos" : (p30U < 0 ? "val-pnl-neg" : "val-pnl-zero");
                balSubEl.className = "val-real-secondary " + colorCls;
                balSubEl.innerText = `${p30Sign}${fmtPt(p30Pct, 2)}% 30D`;
            }

            let ptU = data.pnl_today || 0;
            let ptPct = data.pnl_today_pct || 0;
            let ptSign = ptU > 0 ? "+" : "";
            let ptEl = document.getElementById("pnl-today-pct");
            ptEl.className = "val-pct-highlight " + (ptU > 0 ? "val-pnl-pos" : (ptU < 0 ? "val-pnl-neg" : "val-pnl-zero"));
            flashIfChanged(ptEl, `${ptSign}${fmtPt(ptPct, 2)}%`);
            document.getElementById("pnl-today-usdt").innerText = `${ptSign}${fmtPt(ptU, 2)} USDT`;

            let p30El = document.getElementById("pnl-30d-pct");
            p30El.className = "val-pct-highlight " + (p30U > 0 ? "val-pnl-pos" : (p30U < 0 ? "val-pnl-neg" : "val-pnl-zero"));
            flashIfChanged(p30El, `${p30Sign}${fmtPt(p30Pct, 2)}%`);
            document.getElementById("pnl-30d-usdt").innerText = `${p30Sign}${fmtPt(p30U, 2)} USDT`;

            // 5. Histórico Diário Cumulativo
            if (data.daily_pnl_history) {
                document.getElementById("history-svg-box").innerHTML = renderSvgChart(data.daily_pnl_history);
                let cont = buildContinuousCumulative(data.daily_pnl_history);
                let rowsHtml = "";
                let rev = [...cont].reverse();
                rev.forEach(item => {
                    if (!item.has_trade) return;
                    let uDay = item.pnl_day || 0;
                    let uCum = item.pnl_cum || 0;
                    let sDay = uDay > 0 ? "+" : "";
                    let sCum = uCum > 0 ? "+" : "";
                    let cDay = uDay > 0 ? "#0ecb81" : (uDay < 0 ? "#f6465d" : "#8b949e");
                    let cCum = uCum >= 0 ? "#0ecb81" : "#f6465d";
                    let dayText = item.has_trade ? `${sDay}${fmtPt(uDay, 2)}` : `<span style="color:#6b7280;">0,00</span>`;

                    rowsHtml += `
                        <tr>
                            <td style="color: #c9d1d9; white-space: nowrap;">${item.dayFormatted}</td>
                            <td style="text-align: right; color: ${cDay}; font-weight: 600; white-space: nowrap;">${dayText}</td>
                            <td style="text-align: right; color: ${cCum}; font-weight: 700; white-space: nowrap;">${sCum}${fmtPt(uCum, 2)} USDT</td>
                            <td style="text-align: right; color: #8b949e; white-space: nowrap;">$${fmtPt(item.balance || 0, 2)}</td>
                        </tr>
                    `;
                });
                document.getElementById("history-table-body").innerHTML = rowsHtml;
            }

            // 6. Modo paper: sobrescreve KPIs e oculta o histórico do bot live
            let perfEl = document.getElementById("perf-section");
            if (isPaper) {
                if (perfEl) perfEl.style.display = "none";
                document.getElementById("kpi-label-total").innerText = "EQUITY MTM";
                flashIfChanged(document.getElementById("bal-total"), fmtPt(activeStrat.equity_usdt || 0, 2));
                document.getElementById("kpi-label-today").innerText = "Realizado";
                let rp = activeStrat.realized_pnl_usdt || 0;
                let rpEl = document.getElementById("pnl-today-pct");
                rpEl.className = "val-pct-highlight " + (rp > 0 ? "val-pnl-pos" : (rp < 0 ? "val-pnl-neg" : "val-pnl-zero"));
                rpEl.innerText = `${rp > 0 ? "+" : ""}${fmtPt(rp, 2)} USDT`;
                document.getElementById("pnl-today-usdt").innerText = `não realiz. ${fmtPt(activeStrat.unrealized_pnl_usdt || 0, 2)} USDT`;
                document.getElementById("kpi-label-30d").innerText = "Retorno";
                let npct = activeStrat.net_pct;
                let npEl = document.getElementById("pnl-30d-pct");
                npEl.className = "val-pct-highlight " + (npct > 0 ? "val-pnl-pos" : (npct < 0 ? "val-pnl-neg" : "val-pnl-zero"));
                npEl.innerText = `${npct > 0 ? "+" : ""}${fmtPt(npct || 0, 2)}%`;
                document.getElementById("pnl-30d-usdt").innerText = `fees ${fmtPt(activeStrat.fees_usdt || 0, 2)} USDT`;
            } else {
                if (perfEl) perfEl.style.display = "";
                document.getElementById("kpi-label-total").innerText = "Patrimônio";
                document.getElementById("kpi-label-today").innerText = "PnL Hoje";
                document.getElementById("kpi-label-30d").innerText = "PNL 30D";
            }
        }

        async function startSelectedStrategy() {
            let btn = document.getElementById("start-strat-btn");
            if (btn) { btn.disabled = true; btn.innerText = "Iniciando..."; }
            try {
                let res = await fetch("/api/start_strategy", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ strategy_id: currentStrategyId })
                });
                if (res.ok) {
                    setTimeout(fetchStatus, 1500);
                }
            } catch (e) {
                console.error("Erro ao iniciar estrategia:", e);
            } finally {
                if (btn) { btn.disabled = false; btn.innerText = "Iniciar"; }
            }
        }

        async function fetchStatus() {
            try {
                let res = await fetch("/api/status?strategy=" + encodeURIComponent(currentStrategyId));
                if (res.ok) {
                    let data = await res.json();
                    updateUI(data);
                }
            } catch(e) {
                console.error("Erro ao sincronizar status:", e);
                let el = document.getElementById("data-banner");
                if (el) {
                    el.className = "data-banner panel-anim";
                    el.innerText = "Sem conexão com o dashboard; exibindo o último estado conhecido.";
                    reveal(el, true, "flex");
                }
            }
        }

        // Roda a faixa de estratégias com a roda do mouse (eixo vertical -> horizontal)
        document.addEventListener("DOMContentLoaded", () => {
            let strip = document.getElementById("strategy-strip");
            if (!strip) return;
            strip.addEventListener("wheel", (ev) => {
                if (Math.abs(ev.deltaY) > Math.abs(ev.deltaX)) {
                    ev.preventDefault();
                    strip.scrollLeft += ev.deltaY;
                }
            }, { passive: false });
            strip.addEventListener("keydown", (ev) => {
                if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
                let cards = Array.from(strip.querySelectorAll(".strat-card"));
                let idx = cards.indexOf(document.activeElement);
                if (idx < 0) return;
                ev.preventDefault();
                let next = cards[Math.max(0, Math.min(cards.length - 1, idx + (ev.key === "ArrowRight" ? 1 : -1)))];
                next.focus();
                next.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
            });
            window.addEventListener("resize", updateStripNav);
        });

        // WebSocket opcional: baixa latência; o polling de 60s continua como fallback.
        let liveSocket = null;
        let lastLiveFetch = 0;

        function connectLiveSocket() {
            if (liveSocket || !("WebSocket" in window)) return;
            try {
                let proto = location.protocol === "https:" ? "wss" : "ws";
                liveSocket = new WebSocket(`${proto}://${location.host}/ws/status`);
                liveSocket.onmessage = () => {
                    let now = Date.now();
                    if (now - lastLiveFetch >= 1000) {
                        lastLiveFetch = now;
                        fetchStatus();
                    }
                };
                liveSocket.onclose = () => {
                    liveSocket = null;
                    setTimeout(connectLiveSocket, 15000);
                };
                liveSocket.onerror = () => {
                    if (liveSocket) liveSocket.close();
                };
            } catch (e) {
                liveSocket = null;
            }
        }

        // Executa imediatamente e agenda polling a cada 1 minuto (60s)
        fetchStatus();
        connectLiveSocket();
        setInterval(fetchStatus, 60000);
    </script>
</body>
</html>
"""

INDEX_ETAG = hashlib.md5(INDEX_HTML.encode("utf-8")).hexdigest()


async def handle_index(request):
    if request.headers.get("If-None-Match") == INDEX_ETAG:
        return web.Response(status=304)
    resp = web.Response(
        text=INDEX_HTML,
        content_type="text/html",
        headers={
            "ETag": INDEX_ETAG,
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )
    resp.enable_compression()
    return resp


async def handle_status(request):
    manager = get_state_manager()
    snap = manager.get_snapshot()
    data = snap.__dict__.copy()
    data.update(manager.get_freshness())
    paper = load_paper_strategies()
    data["paper_runner"] = paper["runner"]
    data["paper_strategies"] = paper["strategies"]
    req_strat = request.query.get("strategy", "").strip().lower()
    if _DASHBOARD_FEED is not None and not req_strat.startswith("paper_"):
        _apply_live_snapshot(data, _DASHBOARD_FEED.latest())
    if req_strat.startswith("paper_"):
        selected = next((s for s in paper["strategies"] if s["id"] == req_strat), None)
        if selected:
            data["strategy_id"] = selected["id"]
            data["symbol"] = selected["symbol"]
            data["timeframe"] = selected["timeframe"]
            data["selected_paper"] = selected
    elif req_strat:
        import sqlite3
        from datetime import datetime, timezone
        closed_days = set()
        db_path = BASE_DIR / "data" / "bot.db"
        if db_path.exists():
            try:
                conn = sqlite3.connect(str(db_path))
                rows = conn.execute(
                    "SELECT DISTINCT substr(ts, 1, 10) FROM ordens WHERE strategy = ? "
                    "AND papel IN ('alvo', 'stop_executado', 'stop_manual', 'stop_trailing', 'grid_tp', 'trailing_stop', 'stop')",
                    (req_strat,),
                ).fetchall()
                conn.close()
                closed_days = {r[0] for r in rows if r and r[0]}
            except Exception:
                closed_days = set()
        filtered_hist = [h for h in (data.get("daily_pnl_history") or []) if h.get("day") in closed_days]
        today_str = datetime.now(timezone.utc).date().isoformat()
        today_entry = next((h for h in filtered_hist if h.get("day") == today_str), None)
        total_30d = sum(float(h.get("pnl_usdt") or 0.0) for h in filtered_hist)
        init_bal = float(filtered_hist[0].get("init_balance") or 0.0) if filtered_hist else 0.0
        total_30d_pct = (total_30d / init_bal * 100.0) if init_bal > 0 else 0.0
        data["daily_pnl_history"] = filtered_hist
        data["pnl_30d_usdt"] = round(total_30d, 4)
        data["pnl_30d_pct"] = round(total_30d_pct, 2)
        data["pnl_today_usdt"] = round(float(today_entry.get("pnl_usdt") or 0.0), 4) if today_entry else 0.0
        data["pnl_today_pct"] = round(float(today_entry.get("pnl_pct") or 0.0), 2) if today_entry else 0.0
        data["recent_trades"] = [t for t in (data.get("recent_trades") or []) if (t.get("strategy") or "").lower() == req_strat]
    resp = web.json_response(data, dumps=lambda x: json.dumps(x, default=str))
    resp.enable_compression()
    return resp


async def handle_health(request):
    return web.json_response({"status": "ok", "time": time.time()})


async def handle_start_strategy(request):
    try:
        if request.content_type != "application/json":
            return web.json_response({"ok": False, "error": "Content-Type deve ser application/json"}, status=415)
        raw = await request.text()
        if len(raw.encode("utf-8")) > 1024:
            return web.json_response({"ok": False, "error": "Payload muito grande"}, status=413)
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "Payload deve ser um objeto"}, status=400)
        strat_id = body.get("strategy_id")
        if not isinstance(strat_id, str):
            return web.json_response({"ok": False, "error": "strategy_id ausente"}, status=400)
        strat_id = strat_id.strip().lower()
        if strat_id not in ("apex_dinamics", "news_action"):
            return web.json_response({"ok": False, "error": "Estratégia inválida"}, status=400)
        if os.getenv("CRYPTOBOT_SUPERVISED") == "1":
            return web.json_response(
                {"ok": False, "error": "Bot gerenciado pelo systemd; use systemctl restart cryptobot.service"},
                status=409,
            )
        env_path = BASE_DIR / ".env"
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()
            updated = False
            for i, line in enumerate(lines):
                if line.startswith("ESTRATEGIA="):
                    lines[i] = f"ESTRATEGIA={strat_id}"
                    updated = True
                    break
            if not updated:
                lines.append(f"ESTRATEGIA={strat_id}")
            env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.environ["ESTRATEGIA"] = strat_id
        import subprocess
        # strat_id é allowlisted e BASE_DIR é fixo: nada do request entra no shell.
        subprocess.Popen(["/bin/bash", "-lc", "./stop_bot.sh; ./start_bot.sh"], cwd=str(BASE_DIR))
        return web.json_response({"ok": True, "strategy_id": strat_id})
    except Exception:
        log.exception("Falha ao iniciar estratégia")
        return web.json_response({"ok": False, "error": "internal_error"}, status=500)


def create_app(hub: LiveWebSocketHub | None = None):
    hub = hub or LiveWebSocketHub(
        _DASHBOARD_FEED, None,
        max_clients=int(_SETTINGS.get("ws_max_clients", 8)),
        max_hz=float(_SETTINGS.get("ws_max_hz", 2.0)),
    )
    app = web.Application(middlewares=[error_middleware, auth_middleware])
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/ws/status", hub.handler)
    app.router.add_post("/api/start_strategy", handle_start_strategy)
    return app


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--host", type=str, default="0.0.0.0")
    args = parser.parse_args()

    configure_runtime({"dashboard_host": args.host, "dashboard_port": args.port}, None)
    print(f"Iniciando Fast Dashboard em http://{args.host}:{args.port}")
    app = create_app()
    web.run_app(app, host=args.host, port=args.port, print=print)
