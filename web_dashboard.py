import os
import sys
import json
import time
import threading
import zoneinfo
from pathlib import Path
from datetime import datetime, timezone
import textwrap

import streamlit as st
import pandas as pd
import streamlit.components.v1 as components

# Diretório base
BASE_DIR = Path(__file__).resolve().parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies"), str(BASE_DIR / "tui")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from tui.fetcher import BotDataFetcher, BotSnapshot

# Configuração da página - Layout Minimalista e Focado
st.set_page_config(
    page_title="CryptoBot Terminal",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Injeção de CSS com estética Dark Tech / Precision Terminal
# VARIANCE: 3 | MOTION: 2 | DENSITY: 8 (Sem poluição de cards soltos ou gradientes genéricos)
st.markdown("""
<style>
    /* Reset & Container */
    .block-container {
        padding-top: 0.5rem;
        padding-bottom: 2rem;
        padding-left: 0.8rem;
        padding-right: 0.8rem;
        max-width: 680px;
        margin: 0 auto;
    }
    
    header, #MainMenu, footer, .stDeployButton { visibility: hidden; display: none; }

    /* Ocultar apenas o botão nativo de tela cheia do Streamlit */
    button[title="View fullscreen"] {
        display: none !important;
    }

    /* Paleta & Tipografia Monospace Tabular para Dados Numéricos */
    body {
        background-color: #080a0e;
        color: #d1d5db;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
    }

    /* Barra Superior de Estado Consolidada */
    .terminal-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        background: #262730;
        border: 1px solid #363945;
        border-radius: 8px 8px 0 0;
        padding: 10px 14px;
        margin-bottom: 0;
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

    /* Card Cápsula Sobreposto / Anexado Abaixo */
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

    .pulse-dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        display: inline-block;
    }
    .pulse-dot.green { background: #0ecb81; box-shadow: 0 0 6px #0ecb81; }
    .pulse-dot.red { background: #f6465d; }

    /* Cockpit da Posição Aberta */
    .cockpit-box {
        background: #0d1117;
        border: 1px solid #1f2937;
        border-radius: 6px;
        padding: 12px;
        margin-bottom: 8px;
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

    /* KPIs Focados (Inline Grid) */
    .kpi-row {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 6px;
        margin-bottom: 8px;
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

    /* Abas & Controles */
    .stTabs [data-baseweb="tab-list"] {
        gap: 2px;
        background-color: #0d1117;
        padding: 2px;
        border-radius: 6px;
        border: 1px solid #1f2937;
    }

    .stTabs [data-baseweb="tab"] {
        height: 32px;
        padding: 0 10px;
        font-size: 0.75rem;
        font-weight: 500;
        border-radius: 4px;
        color: #8b949e;
        border: none;
    }

    .stTabs [aria-selected="true"] {
        background-color: #1f2937 !important;
        color: #f9fafb !important;
    }

    .log-terminal {
        background: #080a0e;
        border: 1px solid #1f2937;
        border-radius: 4px;
        padding: 8px;
        font-family: "SF Mono", monospace;
        font-size: 0.68rem;
        color: #9ca3af;
        height: 280px;
        overflow-y: auto;
        white-space: pre-wrap;
    }

    /* Histórico de Performance Nativo (Ultra Leve) */
    .history-card {
        background: #0d1117;
        border: 1px solid #1f2937;
        border-radius: 6px;
        padding: 12px;
        margin-top: 14px;
    }

    .history-card-header {
        font-family: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 0.75rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #8b949e;
        margin-bottom: 8px;
    }

    .history-chart-box {
        background: #080a0e;
        border: 1px solid #161b22;
        border-radius: 6px;
        padding: 8px 6px;
        margin-bottom: 10px;
    }

    .history-table-container {
        overflow-x: auto;
        border: 1px solid #161b22;
        border-radius: 6px;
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
    }

    .history-table td {
        padding: 7px 10px;
        border-bottom: 1px solid #161b22;
    }

    .history-table tr:last-child td {
        border-bottom: none;
    }
</style>
""", unsafe_allow_html=True)


class DashboardStateManager:
    """
    Mantém os dados do bot sempre aquecidos em memória (RAM) sincronizados em segundo plano.
    A renderização do dashboard NUNCA bloqueia esperando chamadas de rede da exchange.
    """
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.fetcher = BotDataFetcher(base_dir)
        self.latest_snapshot = self.fetcher.fetch_snapshot(fetch_network=False)
        self._lock = threading.Lock()
        self._worker_thread = threading.Thread(target=self._background_poller, daemon=True)
        self._worker_thread.start()

    def _background_poller(self):
        while True:
            try:
                # Sincroniza periodicamente com a KuCoin e banco de forma assíncrona
                fresh_snap = self.fetcher.fetch_snapshot(fetch_network=True)
                with self._lock:
                    self.latest_snapshot = fresh_snap
            except Exception:
                pass
            time.sleep(3)

    def get_snapshot(self) -> BotSnapshot:
        with self._lock:
            return self.latest_snapshot


def fmt_pt(val: float, dec: int = 2) -> str:
    """Formata valor numérico com vírgula como separador decimal."""
    if val is None:
        return f"0,{ '0' * dec }"
    return f"{val:.{dec}f}".replace(".", ",")


def get_client_display_time(iso_str: str) -> str:
    """Converte ISO timestamp UTC para o fuso local do cliente (América/São Paulo)."""
    if not iso_str:
        return "--:--:--"
    try:
        dt = datetime.fromisoformat(iso_str)
        tz_br = zoneinfo.ZoneInfo("America/Sao_Paulo")
        dt_local = dt.astimezone(tz_br)
        return dt_local.strftime("%H:%M:%S")
    except Exception:
        # Fallback para string simples se não for iso válida
        return str(iso_str)[:8]


@st.cache_resource
def get_state_manager():
    return DashboardStateManager(BASE_DIR)


def get_fetcher():
    return get_state_manager().fetcher


def render_tradingview_widget(symbol_raw: str, timeframe: str):
    """
    Gráfico em tempo real streaming da KuCoin diretamente pelo widget TradingView.
    Atualiza candles e ticks segundo a segundo no navegador sem onerar o servidor.
    """
    clean_sym = symbol_raw.split("/")[0].upper() if "/" in symbol_raw else symbol_raw.split(":")[0].upper()
    tv_symbol = f"KUCOIN:{clean_sym}USDT.P"

    tf_map = {
        "1m": "1",
        "3m": "3",
        "5m": "5",
        "15m": "15",
        "30m": "30",
        "1h": "60",
        "2h": "120",
        "4h": "240",
        "1d": "D",
        "1w": "W"
    }
    interval = tf_map.get(timeframe, "5")

    tv_html = f"""
    <div style="height: 290px; width: 100%; overflow: hidden; border: none; background: #080a0e; position: relative;">
      <div id="tradingview_chart" style="width: calc(100% + 6px); height: 335px; position: relative; top: -3px; left: -3px; pointer-events: none !important; user-select: none !important; touch-action: none !important;"></div>
      <div style="position: absolute; bottom: 0; left: 0; width: 170px; height: 48px; background: #080a0e; z-index: 10;"></div>
      <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
      <script type="text/javascript">
      new TradingView.widget({{
        "autosize": true,
        "symbol": "{tv_symbol}",
        "interval": "{interval}",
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
        "overrides": {{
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
        }}
      }});
      </script>
    </div>
    """
    components.html(tv_html, height=345)


def render_daily_pnl_native(history: list):
    """
    Renderiza o histórico diário de PnL (gráfico de barras e tabela) 100% em SVG e HTML/CSS nativos.
    Elimina a dependência da biblioteca pesada Plotly.js (3.3MB) e Glide Grid, garantindo carregamento instantâneo.
    """
    if not history:
        st.caption("Sem histórico diário computado.")
        return

    n = len(history)
    w_total = 500
    h_total = 140
    pad_x = 35
    pad_bottom = 26
    pad_top = 26
    usable_w = w_total - 2 * pad_x
    usable_h = h_total - pad_top - pad_bottom

    max_val = max([abs(x.get('pnl_usdt', 0.0)) for x in history] + [0.01])

    has_pos = any(x.get('pnl_usdt', 0.0) > 0 for x in history)
    has_neg = any(x.get('pnl_usdt', 0.0) < 0 for x in history)
    if has_pos and has_neg:
        y_zero = pad_top + usable_h * 0.58
        h_pos = usable_h * 0.52
        h_neg = usable_h * 0.40
    elif has_pos:
        y_zero = h_total - pad_bottom - 5
        h_pos = usable_h * 0.85
        h_neg = 0
    else:
        y_zero = pad_top + 10
        h_pos = 0
        h_neg = usable_h * 0.85

    n = len(history)
    step = usable_w / max(n - 1, 1)

    pts = []
    for i, item in enumerate(history):
        cx = pad_x + (i * step if n > 1 else usable_w / 2)
        pnl = item.get('pnl_usdt', 0.0)
        cy = y_zero - (pnl / max_val) * h_pos if pnl >= 0 else y_zero + (abs(pnl) / max_val) * h_neg
        pts.append({"cx": cx, "cy": cy, "pnl": pnl, "day": item.get('day', '')})

    path_line = f"M {pts[0]['cx']:.1f},{pts[0]['cy']:.1f}"
    path_area = f"M {pts[0]['cx']:.1f},{y_zero:.1f} L {pts[0]['cx']:.1f},{pts[0]['cy']:.1f}"

    for i in range(1, len(pts)):
        p0 = pts[i - 1]
        p1 = pts[i]
        cpx = (p0['cx'] + p1['cx']) / 2
        seg = f" C {cpx:.1f},{p0['cy']:.1f} {cpx:.1f},{p1['cy']:.1f} {p1['cx']:.1f},{p1['cy']:.1f}"
        path_line += seg
        path_area += seg
    path_area += f" L {pts[-1]['cx']:.1f},{y_zero:.1f} Z"

    zero_pct = f"{(y_zero / h_total) * 100:.1f}"

    svg_elements = [
        f"""<defs>
            <linearGradient id="waveAreaGrad" x1="0" y1="0" x2="0" y2="100%">
                <stop offset="0%" stop-color="#0ecb81" stop-opacity="0.38" />
                <stop offset="{zero_pct}%" stop-color="#0ecb81" stop-opacity="0.04" />
                <stop offset="{zero_pct}%" stop-color="#f6465d" stop-opacity="0.04" />
                <stop offset="100%" stop-color="#f6465d" stop-opacity="0.38" />
            </linearGradient>
            <linearGradient id="waveStrokeGrad" x1="0" y1="0" x2="0" y2="100%">
                <stop offset="0%" stop-color="#0ecb81" />
                <stop offset="{zero_pct}%" stop-color="#0ecb81" />
                <stop offset="{zero_pct}%" stop-color="#f6465d" />
                <stop offset="100%" stop-color="#f6465d" />
            </linearGradient>
        </defs>""",
        f'<line x1="{pad_x}" y1="{y_zero:.1f}" x2="{w_total - pad_x}" y2="{y_zero:.1f}" stroke="#21262d" stroke-width="1" stroke-dasharray="2,2" />',
        f'<path d="{path_area}" fill="url(#waveAreaGrad)" class="wave-area" />',
        f'<path d="{path_line}" fill="none" stroke="url(#waveStrokeGrad)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" class="wave-line" />'
    ]

    for i, pt in enumerate(pts):
        day_raw = pt["day"]
        day_label = f"{day_raw[8:10]}/{day_raw[5:7]}" if len(day_raw) >= 10 else day_raw
        color = "#0ecb81" if pt["pnl"] >= 0 else "#f6465d"
        sign = "+" if pt["pnl"] > 0 else ""
        txt_y = pt["cy"] - 7 if pt["pnl"] >= 0 else pt["cy"] + 14
        delay = f"{0.35 + i * 0.12:.2f}"
        val_str = f"{sign}{fmt_pt(pt['pnl'], 2)}"

        svg_elements.append(f'<circle cx="{pt["cx"]:.1f}" cy="{pt["cy"]:.1f}" r="4.2" fill="{color}" stroke="#080a0e" stroke-width="2" class="wave-dot" style="animation-delay: {delay}s;" />')
        svg_elements.append(f'<text x="{pt["cx"]:.1f}" y="{txt_y:.1f}" fill="{color}" font-size="8.5" font-family="monospace" font-weight="600" text-anchor="middle" class="wave-tag">{val_str}</text>')
        svg_elements.append(f'<text x="{pt["cx"]:.1f}" y="{h_total - 6}" fill="#8b949e" font-size="8.5" font-family="monospace" text-anchor="middle">{day_label}</text>')

    svg_body = "\n".join(svg_elements)
    svg_chart = f'<div class="history-chart-box"><svg viewBox="0 0 {w_total} {h_total}" width="100%" height="140" style="overflow:visible; display:block;">\n{svg_body}\n</svg></div>'

    table_rows = []
    for item in reversed(history):
        p_u = item.get("pnl_usdt", 0.0)
        p_pct = item.get("pnl_pct", 0.0)
        sign = "+" if p_u > 0 else ""
        color = "#0ecb81" if p_u >= 0 else "#f6465d"
        pu_fmt = fmt_pt(p_u, 2)
        pct_fmt = fmt_pt(p_pct, 2)
        bal_val = item.get('end_balance') or 0.0
        bal_fmt = fmt_pt(bal_val, 2)

        day_raw = str(item.get('day', ''))
        if len(day_raw) >= 10:
            day_str = f"{day_raw[8:10]}/{day_raw[5:7]}/{day_raw[2:4]}"
        else:
            day_str = day_raw

        table_rows.append(f"""
        <tr>
            <td style="color: #c9d1d9; white-space: nowrap;">{day_str}</td>
            <td style="text-align: right; color: {color}; font-weight: 600; white-space: nowrap;">{sign}{pu_fmt}</td>
            <td style="text-align: right; color: {color}; white-space: nowrap;">{sign}{pct_fmt}%</td>
            <td style="text-align: right; color: #8b949e; white-space: nowrap;">${bal_fmt}</td>
        </tr>
        """)

    rows_html = "".join(table_rows)
    table_html = f"""
    <div class="history-table-container">
        <table class="history-table">
            <thead>
                <tr>
                    <th>DATA</th>
                    <th style="text-align: right;">PNL</th>
                    <th style="text-align: right;">VARIAÇÃO (%)</th>
                    <th style="text-align: right;">SALDO</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </div>
    """

    st.markdown(f"""
    <div class="history-card">
        <div class="history-card-header">Histórico de Performance Diária</div>
        {svg_chart}
        {table_html}
    </div>
    """, unsafe_allow_html=True)


def main():
    state_mgr = get_state_manager()
    fetcher = state_mgr.fetcher
    snapshot: BotSnapshot = state_mgr.get_snapshot()

    # 1. BARRA SUPERIOR CONSOLIDADA + CARD CÁPSULA SUBJACENTE (SOBREPOSTO)
    symbol_display = snapshot.symbol.split(":")[0]
    strat_profile = "Lite-3.8" if (snapshot.strategy_name or "").lower() == "lite-3.8" else (snapshot.strategy_name or "Lite-3.8")
    strat_display = f"Apex Dinamics ({strat_profile})"
    uptime_fmt = snapshot.uptime_str if snapshot.uptime_str and snapshot.uptime_str != "N/A" else "00:00"

    # Estado da Cápsula Esmaecida: Cooldown do Circuit Breaker ou Aguardando gatilho de entrada
    if snapshot.circuit_breaker_active:
        capsule_cls = "capsule-faded cb-alert"
        capsule_text = f"Cooldown até {snapshot.circuit_breaker_until or 'liberação'}"
    else:
        capsule_cls = "capsule-faded"
        capsule_text = "Aguardando gatilho de entrada"

    display_sync_time = get_client_display_time(snapshot.last_updated)

    st.markdown(textwrap.dedent(f"""
    <div>
        <div class="terminal-bar">
            <div class="strategy-brand">
                <span class="strategy-title">{strat_display}</span>
                <div style="display: flex; align-items: center; gap: 6px;">
                    <span class="pair-badge">{symbol_display}</span>
                    <span class="pill-muted">{snapshot.timeframe}</span>
                </div>
            </div>
            <div class="uptime-col">
                <div style="display: flex; align-items: center; gap: 5px;">
                    <span class="pulse-dot"></span>
                    <span class="uptime-label">ATIVO</span>
                </div>
                <div class="uptime-display">
                    {uptime_fmt}
                </div>
                <div class="sync-time-client">
                    Atualizado: <span id="sync-clock">{display_sync_time}</span>
                </div>
            </div>
        </div>
        <div class="capsule-subbar">
            <div class="{capsule_cls}">
                {capsule_text}
            </div>
        </div>
    </div>

    <script>
    (function() {{
        try {{
            var isoStr = "{snapshot.last_updated}";
            if (isoStr) {{
                var d = new Date(isoStr);
                if (!isNaN(d.getTime())) {{
                    var h = String(d.getHours()).padStart(2, '0');
                    var m = String(d.getMinutes()).padStart(2, '0');
                    var s = String(d.getSeconds()).padStart(2, '0');
                    var el = document.getElementById("sync-clock");
                    if (el) {{
                        el.innerText = h + ":" + m + ":" + s;
                    }}
                }}
            }}
        }} catch(e) {{}}
    }})();
    </script>
    """), unsafe_allow_html=True)

    # 2. ÁREA DE FOCO OPERACIONAL: COCKPIT DA POSIÇÃO (Apenas quando houver posição aberta)
    pos = snapshot.open_position
    if pos:
        side = (pos.get("side") or "").upper()
        is_long = side in ("BUY", "LONG")
        side_badge_bg = "#0ecb81" if is_long else "#f6465d"
        side_text = "LONG" if is_long else "SHORT"

        entry_px = float(pos.get("entrada", 0.0))
        stop_px = float(pos.get("stop", 0.0))
        target_px = float(pos.get("alvo", 0.0))
        curr_px = snapshot.price or 0.0

        unrealized_u = snapshot.unrealized_pnl_usdt or 0.0
        unrealized_pct = snapshot.unrealized_pnl_pct or 0.0
        pnl_cls = "val-pnl-pos" if unrealized_u >= 0 else "val-pnl-neg"
        pnl_sign = "+" if unrealized_u > 0 else ""

        open_time = pos.get('aberta_em', '')[11:19]

        st.markdown(f"""
        <div class="cockpit-box">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div style="display: flex; align-items: center; gap: 6px;">
                    <span style="background: {side_badge_bg}; color: #000; font-weight: 800; font-size: 0.68rem; padding: 2px 6px; border-radius: 3px; font-family: monospace;">
                        {side_text} 5X
                    </span>
                    <span style="font-size: 0.7rem; color: #8b949e; font-family: monospace;">Desde {open_time} UTC</span>
                </div>
                <div class="label-micro">PnL Não Realizado (ROE)</div>
            </div>
            <div class="cockpit-pnl {pnl_cls}">
                {pnl_sign}{unrealized_u:.4f} USDT <span style="font-size: 1rem; font-weight: 500;">({pnl_sign}{unrealized_pct:.2f}%)</span>
            </div>
            <div class="grid-data-strip">
                <div>
                    <div class="label-micro">Entrada</div>
                    <div class="val-mono">${entry_px:.3f}</div>
                </div>
                <div>
                    <div class="label-micro">Atual</div>
                    <div class="val-mono">${curr_px:.3f}</div>
                </div>
                <div>
                    <div class="label-micro">Stop Loss</div>
                    <div class="val-mono" style="color: #f6465d;">${stop_px:.3f}</div>
                </div>
                <div>
                    <div class="label-micro">Take Profit</div>
                    <div class="val-mono" style="color: #0ecb81;">${target_px:.3f}</div>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)

    # 3. GRÁFICO EM TEMPO REAL (TRADINGVIEW)
    render_tradingview_widget(snapshot.symbol, snapshot.timeframe)

    # 4. KPIS EM LINHA ÚNICA (SEM RUÍDO)
    pnl_today_cls = "val-pnl-pos" if snapshot.pnl_today > 0 else ("val-pnl-neg" if snapshot.pnl_today < 0 else "val-pnl-zero")
    pnl_today_sign = "+" if snapshot.pnl_today > 0 else ""

    pnl_30d_cls = "val-pnl-pos" if snapshot.pnl_30d_usdt > 0 else ("val-pnl-neg" if snapshot.pnl_30d_usdt < 0 else "val-pnl-zero")
    pnl_30d_sign = "+" if snapshot.pnl_30d_usdt > 0 else ""

    bal_val = snapshot.balance_total if snapshot.balance_total is not None else (snapshot.balance or 0.0)
    bal_formatted = fmt_pt(bal_val, 2)
    pnl_today_pct_fmt = fmt_pt(snapshot.pnl_today_pct, 2)
    pnl_today_usdt_fmt = fmt_pt(snapshot.pnl_today, 2)
    pnl_30d_pct_fmt = fmt_pt(snapshot.pnl_30d_pct, 2)
    pnl_30d_usdt_fmt = fmt_pt(snapshot.pnl_30d_usdt, 2)

    st.markdown(f"""
    <div class="kpi-row">
        <div class="kpi-item">
            <div class="label-micro">TOTAL USD</div>
            <div class="val-total-highlight">
                ${bal_formatted}
            </div>
        </div>
        <div class="kpi-item">
            <div class="label-micro">PnL Hoje</div>
            <div class="val-pct-highlight {pnl_today_cls}">{pnl_today_sign}{pnl_today_pct_fmt}%</div>
            <div class="val-real-secondary">{pnl_today_sign}{pnl_today_usdt_fmt} USDT</div>
        </div>
        <div class="kpi-item">
            <div class="label-micro">PNL 30D</div>
            <div class="val-pct-highlight {pnl_30d_cls}">{pnl_30d_sign}{pnl_30d_pct_fmt}%</div>
            <div class="val-real-secondary">{pnl_30d_sign}{pnl_30d_usdt_fmt} USDT</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # 6. SEÇÃO DE PERFORMANCE (EXCLUSIVA NATIVA ULTRA LEVE)
    render_daily_pnl_native(snapshot.daily_pnl_history)


if __name__ == "__main__":
    main()
