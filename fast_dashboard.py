#!/usr/bin/env python3
"""
Fast Dashboard - CryptoBot Terminal
Micro-servidor assíncrono ultra-leve baseado em aiohttp.
Carrega a página estática instantaneamente (< 20ms) e consome os dados via /api/status.
Zero dependência de Streamlit, Plotly ou Glide Grid.
"""

import os
import sys
import json
import hashlib
import time
import threading
from pathlib import Path
from datetime import datetime
import zoneinfo

from aiohttp import web

BASE_DIR = Path(__file__).resolve().parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies"), str(BASE_DIR / "tui")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from tui.fetcher import BotDataFetcher, BotSnapshot

# Estado em Memória do Robô
class StateManager:
    def __init__(self, base_dir: Path):
        self.fetcher = BotDataFetcher(base_dir)
        self.latest_snapshot = self.fetcher.fetch_snapshot(fetch_network=False)
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _worker(self):
        while True:
            try:
                fresh = self.fetcher.fetch_snapshot(fetch_network=True)
                with self._lock:
                    self.latest_snapshot = fresh
            except Exception:
                pass
            time.sleep(60)

    def get_snapshot(self) -> BotSnapshot:
        with self._lock:
            return self.latest_snapshot


state_mgr = StateManager(BASE_DIR)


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
            font-size: 0.7rem;
            letter-spacing: -0.01em;
            white-space: nowrap;
            text-align: center;
        }

        .capsule-faded.cb-alert {
            color: #fca5a5;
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
            color: #6b7280;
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
            font-size: 0.65rem;
            color: #8b949e;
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
            margin-bottom: 4px;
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
    </style>
</head>
<body>
    <div class="container">
        <!-- 1. Barra Superior Consolidada -->
        <div class="terminal-bar">
            <div class="strategy-brand">
                <div style="display: flex; align-items: center; gap: 4px;">
                    <select id="strat-selector" class="strategy-title-select" onchange="onStrategyChange(this.value)" aria-label="Estratégia ativa">
                        <option value="apex_dinamics" selected>Apex Dinamics (Lite-3.8)</option>
                        <option value="apex_dinamics_grid">Apex Dinamics Grid</option>
                    </select>
                    <span id="strat-arrow" style="font-size: 0.72rem; color: #9ca3af; pointer-events: none;">▾</span>
                </div>
                <div class="pair-container">
                    <span class="pair-badge" id="symbol-badge">SOL/USDT</span>
                    <span class="pill-muted" id="timeframe-badge">5m</span>
                </div>
            </div>
            <div class="uptime-col">
                <div id="active-status-box">
                    <div style="display: flex; align-items: center; gap: 5px; justify-content: flex-end;">
                        <span class="pulse-dot" id="pulse-indicator"></span>
                        <span class="uptime-label" id="uptime-status-label">ATIVO</span>
                    </div>
                    <div class="uptime-display" id="uptime-display">--h --m</div>
                    <div class="sync-time-client">
                        Atualizado: <span id="sync-clock">--:--:--</span>
                    </div>
                </div>
                <button id="start-strat-btn" onclick="startSelectedStrategy()" style="display: none; background: #0ecb81; color: #000; border: none; border-radius: 6px; padding: 6px 16px; font-weight: 700; font-size: 0.78rem; cursor: pointer;">Iniciar</button>
            </div>
        </div>
        <div class="capsule-subbar">
            <div class="capsule-faded" id="capsule-text">Aguardando gatilho de entrada</div>
        </div>

        <!-- 2. Cockpit da Posição (Exibido apenas em operação) -->
        <div class="cockpit-box" id="cockpit-box">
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

        <!-- 3. Gráfico TradingView Streaming em Tempo Real -->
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

        <!-- 4. KPIs em Linha Única -->
        <div class="kpi-row">
            <div class="kpi-item">
                <div class="label-micro">TOTAL USD</div>
                <div class="val-total-highlight">
                    $<span id="bal-total">0,00</span>
                </div>
            </div>
            <div class="kpi-item">
                <div class="label-micro">PnL Hoje</div>
                <div class="val-pct-highlight" id="pnl-today-pct">+0,00%</div>
                <div class="val-real-secondary" id="pnl-today-usdt">+0,00 USDT</div>
            </div>
            <div class="kpi-item">
                <div class="label-micro">PNL 30D</div>
                <div class="val-pct-highlight" id="pnl-30d-pct">+0,00%</div>
                <div class="val-real-secondary" id="pnl-30d-usdt">+0,00 USDT</div>
            </div>
        </div>

        <!-- 5. Performance Cumulativa Livre no Fundo da Página -->
        <div class="perf-section">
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

            if (currentSymbol === tvSym) return;
            currentSymbol = tvSym;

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
            let dayMatch = str.match(/^(\d+)[dD]\s*(\d+):(\d+)$/);
            if (dayMatch) {
                return `${dayMatch[1]}d ${parseInt(dayMatch[2], 10)}h ${dayMatch[3]}m`;
            }
            let timeMatch = str.match(/^(\d+):(\d+)$/);
            if (timeMatch) {
                return `${parseInt(timeMatch[1], 10)}h ${timeMatch[2]}m`;
            }
            return str;
        }

        let currentStrategyId = "apex_dinamics";
        let lastSnapshotData = null;

        function onStrategyChange(stratId) {
            currentStrategyId = stratId;
            fetchStatus();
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

        function updateUI(data) {
            lastSnapshotData = data;

            // Sincronização de Estratégias Registradas
            let strats = data.available_strategies || [
                { id: "apex_dinamics", name: "Apex Dinamics (Lite-3.8)", symbol: data.symbol || "SOL/USDT:USDT", timeframe: data.timeframe || "5m" },
                { id: "apex_dinamics_grid", name: "Apex Dinamics Grid", symbol: data.symbol || "SOL/USDT:USDT", timeframe: data.timeframe || "5m" }
            ];

            let selEl = document.getElementById("strat-selector");
            if (selEl && strats.length > 0) {
                let currentOpts = Array.from(selEl.options).map(o => o.value).join(",");
                let newOpts = strats.map(s => s.id).join(",");
                if (currentOpts !== newOpts) {
                    selEl.innerHTML = strats.map(s => `<option value="${s.id}" ${s.id === currentStrategyId ? 'selected' : ''}>${s.name}</option>`).join("");
                }
                selEl.value = currentStrategyId;
            }

            let activeStrat = strats.find(s => s.id === currentStrategyId) || strats[0];
            let activeSymbol = activeStrat.symbol || data.symbol || "SOL/USDT";
            let activeTimeframe = activeStrat.timeframe || data.timeframe || "5m";

            // 1. Cabeçalho
            let cleanSym = activeSymbol.split(":")[0];
            document.getElementById("symbol-badge").innerText = cleanSym;
            document.getElementById("timeframe-badge").innerText = activeTimeframe;

            let isSelectedActive = (currentStrategyId === (data.strategy_id || "apex_dinamics"));
            let activeBox = document.getElementById("active-status-box");
            let startBtn = document.getElementById("start-strat-btn");
            if (activeBox && startBtn) {
                activeBox.style.display = isSelectedActive ? "block" : "none";
                startBtn.style.display = isSelectedActive ? "none" : "inline-block";
            }

            let isRunning = (data.uptime_str && data.uptime_str !== "Parado" && data.uptime_str !== "N/A");
            let pulseEl = document.getElementById("pulse-indicator");
            let labelEl = document.getElementById("uptime-status-label");
            if (pulseEl) {
                pulseEl.className = isRunning ? "pulse-dot" : "pulse-dot stopped";
            }
            if (labelEl) {
                labelEl.innerText = isRunning ? "ATIVO" : "STATUS";
            }
            document.getElementById("uptime-display").innerText = isRunning ? formatDuration(data.uptime_str) : "PARADO";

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
            if (data.circuit_breaker_active) {
                capEl.className = "capsule-faded cb-alert";
                capEl.innerText = "Cooldown até " + (data.circuit_breaker_until || "liberação");
            } else if (data.open_position) {
                capEl.className = "capsule-faded";
                capEl.innerText = "Operação ativa no mercado";
            } else {
                capEl.className = "capsule-faded";
                capEl.innerText = "Aguardando gatilho de entrada";
            }

            // 2. Cockpit da Posição
            let posBox = document.getElementById("cockpit-box");
            if (data.open_position) {
                posBox.style.display = "block";
                let pos = data.open_position;
                let side = (pos.side || "").toUpperCase();
                let isLong = (side === "BUY" || side === "LONG");
                let badge = document.getElementById("pos-side-badge");
                badge.style.background = isLong ? "#0ecb81" : "#f6465d";
                badge.innerText = (isLong ? "LONG" : "SHORT") + " 5X";

                let openTime = (pos.aberta_em || "").slice(11, 19);
                document.getElementById("pos-since").innerText = `Desde ${openTime} UTC`;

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
                posBox.style.display = "none";
                updateOrdersOverlay(null, 0);
            }

            // 3. Inicializa Gráfico da estratégia selecionada
            initTradingView(activeSymbol, activeTimeframe);

            // 4. KPIs
            let bal = data.balance_total !== null && data.balance_total !== undefined ? data.balance_total : (data.balance || 0);
            document.getElementById("bal-total").innerText = fmtPt(bal, 2);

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
            ptEl.innerText = `${ptSign}${fmtPt(ptPct, 2)}%`;
            document.getElementById("pnl-today-usdt").innerText = `${ptSign}${fmtPt(ptU, 2)} USDT`;

            let p30El = document.getElementById("pnl-30d-pct");
            p30El.className = "val-pct-highlight " + (p30U > 0 ? "val-pnl-pos" : (p30U < 0 ? "val-pnl-neg" : "val-pnl-zero"));
            p30El.innerText = `${p30Sign}${fmtPt(p30Pct, 2)}%`;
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
            }
        }

        // Executa imediatamente e agenda polling a cada 1 minuto (60s)
        fetchStatus();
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
        headers={"ETag": INDEX_ETAG, "Cache-Control": "no-cache"},
    )
    resp.enable_compression()
    return resp


async def handle_status(request):
    snap = state_mgr.get_snapshot()
    data = snap.__dict__.copy()
    req_strat = request.query.get("strategy", "").strip().lower()
    if req_strat:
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
        body = await request.json()
        strat_id = str(body.get("strategy_id", "")).strip().lower()
        if strat_id not in ("apex_dinamics", "apex_dinamics_grid", "news_action"):
            return web.json_response({"ok": False, "error": "Estratégia inválida"}, status=400)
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
        subprocess.Popen(["bash", "-c", f"cd {BASE_DIR} && ./stop_bot.sh; ./start_bot.sh"])
        return web.json_response({"ok": True, "strategy_id": strat_id})
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


def create_app():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/health", handle_health)
    app.router.add_post("/api/start_strategy", handle_start_strategy)
    return app


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--host", type=str, default="0.0.0.0")
    args = parser.parse_args()

    print(f"Iniciando Fast Dashboard em http://{args.host}:{args.port}")
    app = create_app()
    web.run_app(app, host=args.host, port=args.port, print=print)
