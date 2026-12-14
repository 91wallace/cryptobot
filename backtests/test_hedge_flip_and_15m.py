"""Teste rapido (<30s) de alternativas lucrativas em 12 meses (SOL/USDT:USDT):
1. S1: Stop-and-Reverse / Hedge 150% (vira a mao na falha do rompimento)
2. S2: Apex 5m com R:R 2:1 (BE +0.5%, TP 2.5x stop)
3. S3: Timeframe 15m (reamostrado do cache 12m = 35.040 velas): Apex Puro vs Grid + Hedge G2
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np
import pandas as pd

from core.risk import GerenciadorRisco, ParametrosRisco
from strategies.strategy import EstrategiaApexDinamicsGrid
from backtests.optimize_apex_hedge_12m import rodar_teste

CACHE_PATH = BASE_DIR / "data" / "backtest_cache" / "SOLUSDT_5m_12m.csv"
SIG_5M_PATH = BASE_DIR / "data" / "backtest_cache" / "SOLUSDT_5m_12m_sinais.json"


def simular_5m_rr_e_flip(df: pd.DataFrame, sinais: dict[int, dict], modo: str, capital_inicial: float = 100.0) -> dict:
    """Simula 5m com TP/SL assimetrico ou Hedge 150% (Stop-and-Reverse) no stop."""
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    timestamps = df.index
    ema600 = df["close"].ewm(span=600, adjust=False).mean().to_numpy(dtype=float)

    taxa_maker = 0.0002
    taxa_taker = 0.0006
    slippage = 0.0001
    fracao = 0.20
    alav = 5

    capital = capital_inicial
    pico = capital_inicial
    max_dd = 0.0
    trades = []

    pos = None
    pend = None
    cb_losses = 0
    cb_until = 0.0

    for i in range(40, len(df)):
        if capital <= 0.5:
            break
        ts = timestamps[i]
        ts_s = ts.timestamp()
        hi, lo, cl = highs[i], lows[i], closes[i]

        if pend is not None:
            c = pend["side"] == "buy"
            pend["esp"] += 1
            if (lo <= pend["nivel"]) if c else (hi >= pend["nivel"]):
                pe = pend["nivel"]
                dist = abs(pe - pend["stop_struct"])
                dist = max(dist, pe * 0.005)
                stop = pe - dist if c else pe + dist
                alvo = pe + dist * 2.5 if c else pe - dist * 2.5
                amt = round(capital * fracao * alav / pe, 4)
                pos = {
                    "side": pend["side"], "amt": amt, "ent": pe, "stop": stop, "alvo": alvo,
                    "ext": pe, "dist": dist, "taxa": amt * pe * taxa_maker, "flipped": False
                }
                pend = None
            elif pend["esp"] >= 4:
                pend = None
            continue

        if pos is not None:
            c = pos["side"] == "buy"
            if (lo <= pos["stop"]) if c else (hi >= pos["stop"]):
                pe = pos["stop"] * (1.0 - slippage if c else 1.0 + slippage)
                pnl = (pe - pos["ent"]) * pos["amt"] * (1.0 if c else -1.0) - pos["amt"] * pe * taxa_taker - pos["taxa"]
                capital = max(0.0, capital + pnl)
                pico = max(pico, capital)
                max_dd = max(max_dd, (pico - capital) / pico * 100.0)
                trades.append(pnl)

                # Stop-and-Reverse (Hedge 150% liquido = vira a mao com 0.5x extra na falha)
                if modo == "FLIP" and not pos["flipped"] and pnl < 0 and capital > 5.0:
                    new_side = "sell" if c else "buy"
                    nc = new_side == "buy"
                    amt2 = round(capital * fracao * alav / pe, 4)
                    d2 = pos["dist"]
                    pos = {
                        "side": new_side, "amt": amt2, "ent": pe,
                        "stop": pe - d2 if nc else pe + d2,
                        "alvo": pe + d2 * 2.0 if nc else pe - d2 * 2.0,
                        "ext": pe, "dist": d2, "taxa": amt2 * pe * taxa_taker, "flipped": True
                    }
                    continue

                if pnl > 0:
                    cb_losses = 0
                else:
                    cb_losses += 1
                    if cb_losses >= 2:
                        cb_until = ts_s + 6 * 3600
                        cb_losses = 0
                pos = None
                continue

            if (hi >= pos["alvo"]) if c else (lo <= pos["alvo"]):
                pe = pos["alvo"] * (1.0 - slippage if c else 1.0 + slippage)
                pnl = (pe - pos["ent"]) * pos["amt"] * (1.0 if c else -1.0) - pos["amt"] * pe * taxa_taker - pos["taxa"]
                capital = max(0.0, capital + pnl)
                pico = max(pico, capital)
                max_dd = max(max_dd, (pico - capital) / pico * 100.0)
                trades.append(pnl)
                cb_losses = 0
                pos = None
                continue

            # BE em +1.0x dist -> trava +0.15x dist; trailing em +1.5x dist -> 0.8x dist
            fav = hi if c else lo
            pos["ext"] = max(pos["ext"], fav) if c else min(pos["ext"], fav)
            av = (pos["ext"] - pos["ent"]) if c else (pos["ent"] - pos["ext"])
            if av >= pos["dist"] * 1.5:
                cand = pos["ext"] - pos["dist"] * 0.8 if c else pos["ext"] + pos["dist"] * 0.8
                if (cand > pos["stop"]) if c else (cand < pos["stop"]):
                    pos["stop"] = cand
            elif av >= pos["dist"] * 1.0:
                cand = pos["ent"] + pos["dist"] * 0.15 if c else pos["ent"] - pos["dist"] * 0.15
                if (cand > pos["stop"]) if c else (cand < pos["stop"]):
                    pos["stop"] = cand
            continue

        if ts_s < cb_until:
            continue
        sig = sinais.get(i)
        if sig is None:
            continue
        if sig["side"] == "buy" and cl < ema600[i]:
            continue
        if sig["side"] == "sell" and cl > ema600[i]:
            continue
        pend = {"side": sig["side"], "nivel": sig["nivel"], "stop_struct": sig["stop_struct"], "esp": 0}

    tt = len(trades)
    wins = sum(1 for x in trades if x > 0)
    g = sum(x for x in trades if x > 0)
    l = abs(sum(x for x in trades if x <= 0))
    return {
        "nome": f"5m EMA600 + R:R 2.5:1 ({modo})",
        "trades": tt, "wr": (wins / tt * 100.0 if tt else 0.0),
        "pf": (g / l if l > 0 else 0.0), "dd": max_dd, "liq": 0,
        "cap": capital, "pct": (capital - capital_inicial) / capital_inicial * 100.0,
    }


def gerar_sinais_15m(df15: pd.DataFrame) -> dict[int, dict]:
    closes = df15["close"].to_numpy(dtype=float)
    diffs = np.abs(np.diff(closes, prepend=closes[0]))
    ker_arr = np.zeros(len(closes), dtype=float)
    for idx in range(12, len(closes)):
        desl = abs(closes[idx] - closes[idx - 11])
        cam = diffs[idx - 10 : idx + 1].sum()
        ker_arr[idx] = (desl / cam) if cam > 0 else 0.0

    estrategia = EstrategiaApexDinamicsGrid(
        janela_pivo=4, qtd_niveis=4, folga_stop=0.1, amplitude_min_pct=0.5,
        modo_stop="fora_caixinha", atr_filtro_ativo=False,
        ker_filtro_ativo=True, ker_minimo=0.25, ker_periodo=12, romper_no_canal=True,
    )
    risco = GerenciadorRisco(ParametrosRisco(risco_por_trade_pct=1.0, alavancagem_max=5, max_posicoes_abertas=1, perda_diaria_max_pct=30.0, rr_minimo=1.0))
    sinais = {}
    for i in range(40, len(df15)):
        if ker_arr[i] < 0.25:
            continue
        sinal = estrategia.avaliar(df15.iloc[max(0, i - 300) : i + 1])
        if sinal is None:
            continue
        if abs(sinal.preco_entrada - sinal.stop_loss) / sinal.preco_entrada * 100.0 > 2.5:
            continue
        ok, _ = risco.validar_sinal(sinal, 100.0, 0, 0.0)
        if not ok:
            continue
        m = re.search(r"\(([\d.]+)\)", sinal.motivo or "")
        if not m:
            continue
        sinais[i] = {
            "side": sinal.direcao.value, "nivel": float(m.group(1)),
            "preco_entrada": float(sinal.preco_entrada), "stop_struct": float(sinal.stop_loss),
            "alvos": [float(a) for a in (sinal.alvos or [])],
            "amplitude": float((sinal.grade or {}).get("amplitude") or 0.0),
        }
    return sinais


def main() -> None:
    df = pd.read_csv(CACHE_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    sinais_5m = {int(k): v for k, v in json.loads(SIG_5M_PATH.read_text(encoding="utf-8")).items()}

    res = [
        simular_5m_rr_e_flip(df, sinais_5m, "PURO"),
        simular_5m_rr_e_flip(df, sinais_5m, "FLIP"),
    ]

    df15 = df.resample("15min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    t0 = time.time()
    sinais_15m = gerar_sinais_15m(df15)
    print(f"15m: {len(df15)} velas | {len(sinais_15m)} sinais ({time.time()-t0:.1f}s)\n")
    ema200_15m = df15["close"].ewm(span=200, adjust=False).mean().to_numpy(dtype=float)

    res.append(rodar_teste(df15, sinais_15m, ema200_15m, nome="15m: Apex Puro R:R Estrutural + EMA200", fracao_banca=0.25, usar_grid=False, usar_stop_estrutural=True, usar_alvo_estendido=True, fator_degrau=0.75, usar_filtro_ema=True))
    res.append(rodar_teste(df15, sinais_15m, ema200_15m, nome="15m: Grid 3x1.0 + Hedge 100% G2 + Trail", fracao_banca=0.15, usar_grid=True, grid_mult=1.0, grid_max_levels=3, hedge_schedule={2: 1.0}, hard_stop_apos_ultimo_pct=0.03, usar_stop_estrutural=True, usar_alvo_estendido=True, usar_filtro_ema=True))

    print("=" * 100)
    print(f"{'Estrategia':<44} | {'Trades':>6} | {'WR%':>6} | {'PF':>5} | {'MaxDD%':>7} | {'Liq':>3} | {'Cap($100)':>9} | {'Lucro%':>9}")
    print("-" * 100)
    for r in res:
        print(f"{r['nome']:<44} | {r['trades']:>6} | {r['wr']:>5.1f}% | {r['pf']:>5.2f} | {r['dd']:>6.2f}% | {r['liq']:>3} | ${r['cap']:>8.2f} | {r['pct']:>+8.2f}%")
    print("=" * 100)


if __name__ == "__main__":
    main()
