"""Otimizacao 12 meses: Hedge Proporcional Escalonado e Correcao de Payoff na Apex Dinamics Grid.

Pre-filtra KER via numpy e salva cache de sinais em JSON para iteracao rapida (<1s por variante).
Testa melhorias sobre o dataset de 12 meses (105.120 velas 5m SOL/USDT:USDT, base $100.00):
  - H1: Hedge 100% na Grid 2 + Trailing no Hedge (fracao=0.15, mult=1.0, max_levels=3)
  - H2: Hedge Escalonado (50% Grid 2 -> 100% Grid 3) + Hard Stop -3% (fracao=0.15)
  - H3: Apex Puro com R:R Estrutural (stop fora_caixinha <= 1.5%, alvo=alvos[-1], trailing degraus)
  - H4: H3 + Filtro Macro EMA600
  - H5: H3 + Grid Conservador (mult=1.0, max_levels=2) + Hedge 100% na Grid 2 + Trail Hedge
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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

CACHE_PATH = BASE_DIR / "data" / "backtest_cache" / "SOLUSDT_5m_12m.csv"
SIG_CACHE_PATH = BASE_DIR / "data" / "backtest_cache" / "SOLUSDT_5m_12m_sinais.json"


def carregar_ou_gerar_sinais(df: pd.DataFrame) -> dict[int, dict]:
    if SIG_CACHE_PATH.exists():
        raw = json.loads(SIG_CACHE_PATH.read_text(encoding="utf-8"))
        print(f"[CACHE SINAIS] {len(raw)} sinais carregados de {SIG_CACHE_PATH.name}")
        return {int(k): v for k, v in raw.items()}

    # Pre-filtro rapido de KER >= 0.25 em numpy antes de chamar estrategia.avaliar()
    closes = df["close"].to_numpy(dtype=float)
    diffs = np.abs(np.diff(closes, prepend=closes[0]))
    ker_arr = np.zeros(len(closes), dtype=float)
    for idx in range(12, len(closes)):
        desl = abs(closes[idx] - closes[idx - 11])
        cam = diffs[idx - 10 : idx + 1].sum()
        ker_arr[idx] = (desl / cam) if cam > 0 else 0.0

    estrategia = EstrategiaApexDinamicsGrid(
        janela_pivo=4,
        qtd_niveis=4,
        folga_stop=0.1,
        amplitude_min_pct=0.4,
        modo_stop="fora_caixinha",
        atr_filtro_ativo=False,
        ker_filtro_ativo=True,
        ker_minimo=0.25,
        ker_periodo=12,
        romper_no_canal=True,
    )
    risco = GerenciadorRisco(
        ParametrosRisco(
            risco_por_trade_pct=1.0,
            alavancagem_max=5,
            max_posicoes_abertas=1,
            perda_diaria_max_pct=30.0,
            rr_minimo=1.0,
        )
    )

    sinais = {}
    n = len(df)
    for i in range(40, n):
        if ker_arr[i] < 0.25:
            continue
        janela_df = df.iloc[max(0, i - 300) : i + 1]
        sinal = estrategia.avaliar(janela_df)
        if sinal is None:
            continue
        if sinal.preco_entrada > 0:
            dist_stop_pct = abs(sinal.preco_entrada - sinal.stop_loss) / sinal.preco_entrada * 100.0
            if dist_stop_pct > 1.5:
                continue
        ok, _ = risco.validar_sinal(sinal, 100.0, 0, 0.0)
        if not ok:
            continue
        m = re.search(r"\(([\d.]+)\)", sinal.motivo or "")
        if not m:
            continue
        sinais[i] = {
            "side": sinal.direcao.value,
            "nivel": float(m.group(1)),
            "preco_entrada": float(sinal.preco_entrada),
            "stop_struct": float(sinal.stop_loss),
            "alvos": [float(a) for a in (sinal.alvos or [])],
            "amplitude": float((sinal.grade or {}).get("amplitude") or 0.0),
        }

    SIG_CACHE_PATH.write_text(json.dumps({str(k): v for k, v in sinais.items()}), encoding="utf-8")
    print(f"[SINAIS GERADOS] {len(sinais)} sinais salvos em {SIG_CACHE_PATH.name}")
    return sinais


@dataclass
class HedgePos:
    side: str
    amount: float
    entrada: float
    extremo: float
    stop: float
    ativo: bool = True
    trailing_ativo: bool = False
    taxas_entrada: float = 0.0


@dataclass
class PosicaoSim:
    side: str
    amount: float
    entrada: float
    stop: float
    alvo: float
    amplitude: float
    extremo: float
    aberta_em: pd.Timestamp
    trailing_ativo: bool = False
    grid_ativo: bool = False
    grid_niveis: int = 0
    grid_ultimo_preco: float = 0.0
    grid_stop_ref: float = 0.0
    grid_lote_base: float = 0.0
    taxas_pagas: float = 0.0
    hard_stop_price: Optional[float] = None
    hedge: Optional[HedgePos] = None
    hedge_pnl_realizado: float = 0.0


def rodar_teste(
    df: pd.DataFrame,
    sinais_cache: dict[int, dict],
    ema600: np.ndarray,
    nome: str,
    fracao_banca: float = 0.333,
    alavancagem: int = 5,
    usar_grid: bool = False,
    grid_mult: float = 1.0,
    grid_max_levels: int = 3,
    grid_start_offset_pct: float = 0.015,
    grid_step_pct: float = 0.01,
    grid_tp_pct: float = 0.008,
    hard_stop_apos_ultimo_pct: Optional[float] = 0.025,
    hedge_schedule: Optional[dict[int, float]] = None,  # ex: {2: 0.5, 3: 1.0}
    hedge_trail_trig: float = 0.012,
    hedge_trail_dist: float = 0.006,
    usar_stop_estrutural: bool = True,
    usar_alvo_estendido: bool = True,
    fator_degrau: float = 0.75,
    usar_filtro_ema: bool = False,
    capital_inicial: float = 100.0,
) -> dict:
    taxa_maker = 0.0002
    taxa_taker = 0.0006
    slippage = 0.0001
    prazo_reteste = 4

    cb_janela_seg = 6.0 * 3600.0
    cb_pausa_seg = 6.0 * 3600.0
    cb_max_losses = 2
    cb_fechamentos: list[tuple[float, str]] = []
    cb_suspenso_ate = 0.0

    capital = capital_inicial
    pico_capital = capital_inicial
    max_dd_pct = 0.0

    posicao: Optional[PosicaoSim] = None
    pendente: Optional[dict] = None
    trades = []
    liquidacoes = 0

    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    timestamps = df.index
    n = len(df)

    def pnl_hedge(h: HedgePos, preco_saida: float) -> float:
        hc = h.side == "buy"
        pe = preco_saida * (1.0 - slippage if hc else 1.0 + slippage)
        return (pe - h.entrada) * h.amount * (1.0 if hc else -1.0) - h.amount * pe * taxa_taker - h.taxas_entrada

    def fechar(pos: PosicaoSim, preco_saida: float, motivo: str, ts_saida: pd.Timestamp) -> None:
        nonlocal capital, pico_capital, max_dd_pct, cb_fechamentos, cb_suspenso_ate, posicao
        c = pos.side == "buy"
        pe = preco_saida * (1.0 - slippage if c else 1.0 + slippage)
        pnl_p = (pe - pos.entrada) * pos.amount * (1.0 if c else -1.0) - pos.amount * pe * taxa_taker - pos.taxas_pagas
        pnl_h = pos.hedge_pnl_realizado
        if pos.hedge is not None and pos.hedge.ativo:
            pnl_h += pnl_hedge(pos.hedge, preco_saida)
            pos.hedge.ativo = False
        pnl_liq = pnl_p + pnl_h
        capital = max(0.0, capital + pnl_liq)
        if capital > pico_capital:
            pico_capital = capital
        dd = ((pico_capital - capital) / pico_capital * 100.0) if pico_capital > 0 else 100.0
        if dd > max_dd_pct:
            max_dd_pct = dd
        trades.append({"mes": ts_saida.strftime("%Y-%m"), "motivo": motivo, "pnl_liq": pnl_liq, "cap": capital})

        ts_seg = ts_saida.timestamp()
        gain = (pnl_liq > 0) or (motivo in ("alvo", "grid_tp"))
        cb_fechamentos.append((ts_seg, "GAIN" if gain else "LOSS"))
        cb_fechamentos = [f for f in cb_fechamentos if f[0] >= ts_seg - cb_janela_seg]
        if len(cb_fechamentos) >= cb_max_losses and all(r == "LOSS" for _, r in cb_fechamentos[-cb_max_losses:]):
            cb_suspenso_ate = ts_seg + cb_pausa_seg
        posicao = None

    for i in range(40, n):
        if capital <= 0.5:
            break
        ts = timestamps[i]
        ts_seg = ts.timestamp()
        hi, lo, cl = highs[i], lows[i], closes[i]

        if pendente is not None:
            c = pendente["side"] == "buy"
            pendente["esperados"] += 1
            tocado = (lo <= pendente["nivel"]) if c else (hi >= pendente["nivel"])
            if tocado:
                pe = pendente["nivel"]
                if usar_stop_estrutural:
                    stop = pendente["stop_struct"]
                else:
                    stop = pe * (1.0 - 0.02052) if c else pe * (1.0 + 0.02052)
                alvos = pendente["alvos"]
                alvo = float(alvos[-1] if (usar_alvo_estendido and len(alvos) >= 2) else (alvos[0] if alvos else pe))
                posicao = PosicaoSim(
                    side=pendente["side"],
                    amount=pendente["amount"],
                    entrada=pe,
                    stop=stop,
                    alvo=alvo,
                    amplitude=pendente["amplitude"],
                    extremo=pe,
                    aberta_em=ts,
                    taxas_pagas=pendente["amount"] * pe * taxa_maker,
                )
                pendente = None
            else:
                if pendente["esperados"] >= prazo_reteste:
                    pendente = None
                continue

        if posicao is not None:
            p = posicao
            c = p.side == "buy"
            pior = lo if c else hi
            pnl_nr = (pior - p.entrada) * p.amount * (1.0 if c else -1.0)
            if p.hedge is not None and p.hedge.ativo:
                hc = p.hedge.side == "buy"
                pnl_nr += (pior - p.hedge.entrada) * p.hedge.amount * (1.0 if hc else -1.0) - p.hedge.taxas_entrada
            if capital + pnl_nr + p.hedge_pnl_realizado - p.taxas_pagas <= 0.0:
                liquidacoes += 1
                fechar(p, pior, "liquidacao", ts)
                continue

            if not p.grid_ativo:
                if (lo <= p.stop) if c else (hi >= p.stop):
                    lucro_trav = (p.stop > p.entrada) if c else (p.stop < p.entrada)
                    if lucro_trav or not usar_grid:
                        fechar(p, p.stop, "trailing_stop" if lucro_trav else "stop", ts)
                        continue
                    p.grid_ativo = True
                    p.grid_stop_ref = p.stop
                    p.grid_lote_base = p.amount
                    p.grid_niveis = 0
                    p.grid_ultimo_preco = p.stop
                    p.alvo = p.entrada * (1.0 + grid_tp_pct) if c else p.entrada * (1.0 - grid_tp_pct)
                else:
                    if (hi >= p.alvo) if c else (lo <= p.alvo):
                        fechar(p, p.alvo, "alvo", ts)
                        continue
                    # Trailing por degraus Fimathe (Apex Dinamics oficial)
                    fav = hi if c else lo
                    p.extremo = max(p.extremo, fav) if c else min(p.extremo, fav)
                    if p.amplitude > 0:
                        degrau = p.amplitude * fator_degrau
                        avanco = (p.extremo - p.entrada) if c else (p.entrada - p.extremo)
                        passos = int(avanco // degrau) if degrau > 0 else 0
                        if passos >= 2:
                            mult = (passos - 1) * fator_degrau
                            cand = p.entrada + mult * p.amplitude if c else p.entrada - mult * p.amplitude
                            if (cand > p.stop) if c else (cand < p.stop):
                                p.stop = cand
                    continue

            # Grid ativo
            if p.grid_ativo:
                if p.hedge is not None and p.hedge.ativo:
                    h = p.hedge
                    hc = h.side == "buy"
                    hf = hi if hc else lo
                    h.extremo = max(h.extremo, hf) if hc else min(h.extremo, hf)
                    hav = ((h.extremo - h.entrada) / h.entrada) if hc else ((h.entrada - h.extremo) / h.entrada)
                    if hav >= hedge_trail_trig:
                        h.trailing_ativo = True
                        cand = h.extremo * (1.0 - hedge_trail_dist) if hc else h.extremo * (1.0 + hedge_trail_dist)
                        if (cand > h.stop) if hc else (cand < h.stop):
                            h.stop = cand
                    if h.trailing_ativo and ((lo <= h.stop) if hc else (hi >= h.stop)):
                        p.hedge_pnl_realizado += pnl_hedge(h, h.stop)
                        h.ativo = False

                if p.hard_stop_price is not None and ((lo <= p.hard_stop_price) if c else (hi >= p.hard_stop_price)):
                    fechar(p, p.hard_stop_price, "hard_stop_grid", ts)
                    continue

                while p.grid_niveis < grid_max_levels:
                    prox = (
                        (p.grid_stop_ref * (1.0 - grid_start_offset_pct) if c else p.grid_stop_ref * (1.0 + grid_start_offset_pct))
                        if p.grid_niveis == 0
                        else (p.grid_ultimo_preco * (1.0 - grid_step_pct) if c else p.grid_ultimo_preco * (1.0 + grid_step_pct))
                    )
                    if not ((lo <= prox) if c else (hi >= prox)):
                        break
                    novo_n = p.grid_niveis + 1
                    novo_l = round(p.grid_lote_base * (grid_mult ** novo_n), 4)
                    pe = prox * (1.0 + slippage if c else 1.0 - slippage)
                    p.taxas_pagas += novo_l * pe * taxa_taker
                    p.entrada = ((p.amount * p.entrada) + (novo_l * pe)) / (p.amount + novo_l)
                    p.amount += novo_l
                    p.grid_niveis = novo_n
                    p.grid_ultimo_preco = pe
                    p.alvo = p.entrada * (1.0 + grid_tp_pct) if c else p.entrada * (1.0 - grid_tp_pct)

                    if hedge_schedule and novo_n in hedge_schedule:
                        target_ratio = hedge_schedule[novo_n]
                        target_h_amt = round(p.amount * target_ratio, 4)
                        curr_h_amt = p.hedge.amount if (p.hedge and p.hedge.ativo) else 0.0
                        add_amt = round(target_h_amt - curr_h_amt, 4)
                        if add_amt > 0:
                            hs = "sell" if c else "buy"
                            if p.hedge is None or not p.hedge.ativo:
                                p.hedge = HedgePos(
                                    side=hs,
                                    amount=add_amt,
                                    entrada=pe,
                                    extremo=pe,
                                    stop=pe * (1.05 if hs == "sell" else 0.95),
                                    ativo=True,
                                    taxas_entrada=add_amt * pe * taxa_taker,
                                )
                            else:
                                p.hedge.entrada = ((p.hedge.amount * p.hedge.entrada) + (add_amt * pe)) / (p.hedge.amount + add_amt)
                                p.hedge.amount += add_amt
                                p.hedge.taxas_entrada += add_amt * pe * taxa_taker

                    if novo_n == grid_max_levels and hard_stop_apos_ultimo_pct is not None:
                        p.hard_stop_price = pe * (1.0 - hard_stop_apos_ultimo_pct) if c else pe * (1.0 + hard_stop_apos_ultimo_pct)

                if (hi >= p.alvo) if c else (lo <= p.alvo):
                    fechar(p, p.alvo, "grid_tp", ts)
                continue

        if ts_seg < cb_suspenso_ate:
            continue
        sig = sinais_cache.get(i)
        if sig is None:
            continue
        if usar_filtro_ema:
            if sig["side"] == "buy" and cl < ema600[i]:
                continue
            if sig["side"] == "sell" and cl > ema600[i]:
                continue

        qtd = round(capital * fracao_banca * alavancagem / sig["preco_entrada"], 4)
        if qtd <= 0:
            continue
        pendente = {
            "side": sig["side"],
            "nivel": sig["nivel"],
            "amount": qtd,
            "stop_struct": sig["stop_struct"],
            "alvos": sig["alvos"],
            "amplitude": sig["amplitude"],
            "esperados": 0,
        }

    if posicao is not None:
        fechar(posicao, closes[-1], "fim_dados", timestamps[-1])

    df_t = pd.DataFrame(trades)
    tt = len(df_t)
    wins = int((df_t["pnl_liq"] > 0).sum()) if tt else 0
    wr = (wins / tt * 100.0) if tt else 0.0
    g = float(df_t.loc[df_t["pnl_liq"] > 0, "pnl_liq"].sum()) if tt else 0.0
    l = float(abs(df_t.loc[df_t["pnl_liq"] <= 0, "pnl_liq"].sum())) if tt else 0.0
    pf = (g / l) if l > 0 else float("inf")
    lucro = capital - capital_inicial
    return {
        "nome": nome,
        "trades": tt,
        "wr": wr,
        "pf": pf,
        "dd": max_dd_pct,
        "liq": liquidacoes,
        "cap": capital,
        "lucro": lucro,
        "pct": (lucro / capital_inicial) * 100.0,
        "df_t": df_t,
    }


def main() -> None:
    df = pd.read_csv(CACHE_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    ema600 = df["close"].ewm(span=600, adjust=False).mean().to_numpy(dtype=float)

    t0 = time.time()
    sinais_cache = carregar_ou_gerar_sinais(df)
    print(f"Tempo sinais: {time.time()-t0:.1f}s\n")

    configs = [
        dict(nome="H1: Hedge 100% Grid 2 + Trail (frac=0.15, 3x1.0)", fracao_banca=0.15, usar_grid=True, grid_mult=1.0, grid_max_levels=3, hedge_schedule={2: 1.0}, hard_stop_apos_ultimo_pct=0.025, usar_stop_estrutural=True, usar_alvo_estendido=True),
        dict(nome="H2: Hedge Escalonado 50%G2->100%G3 (frac=0.15)", fracao_banca=0.15, usar_grid=True, grid_mult=1.0, grid_max_levels=3, hedge_schedule={2: 0.5, 3: 1.0}, hard_stop_apos_ultimo_pct=0.025, usar_stop_estrutural=True, usar_alvo_estendido=True),
        dict(nome="H3: Apex Puro R:R Estrutural (degrau 0.75x)", fracao_banca=0.333, usar_grid=False, usar_stop_estrutural=True, usar_alvo_estendido=True, fator_degrau=0.75),
        dict(nome="H4: H3 + Filtro Macro EMA600", fracao_banca=0.333, usar_grid=False, usar_stop_estrutural=True, usar_alvo_estendido=True, fator_degrau=0.75, usar_filtro_ema=True),
        dict(nome="H5: H3 + Grid 2x1.0 + Hedge 100% G2 + EMA600", fracao_banca=0.15, usar_grid=True, grid_mult=1.0, grid_max_levels=2, hedge_schedule={2: 1.0}, hard_stop_apos_ultimo_pct=0.025, usar_stop_estrutural=True, usar_alvo_estendido=True, usar_filtro_ema=True),
        dict(nome="H6: H4 com degrau 0.50x + fracao 0.25", fracao_banca=0.25, usar_grid=False, usar_stop_estrutural=True, usar_alvo_estendido=True, fator_degrau=0.50, usar_filtro_ema=True),
    ]

    res = [rodar_teste(df, sinais_cache, ema600, **c) for c in configs]
    print("=" * 105)
    print(f"{'Estrategia':<46} | {'Trades':>6} | {'WR%':>6} | {'PF':>5} | {'MaxDD%':>7} | {'Liq':>3} | {'Cap($100)':>9} | {'Lucro%':>9}")
    print("-" * 105)
    for r in res:
        print(
            f"{r['nome']:<46} | {r['trades']:>6} | {r['wr']:>5.1f}% | {r['pf']:>5.2f} | "
            f"{r['dd']:>6.2f}% | {r['liq']:>3} | ${r['cap']:>8.2f} | {r['pct']:>+8.2f}%"
        )
    print("=" * 105)

    melhor = max(res, key=lambda x: x["cap"])
    print(f"\nMELHOR OPCAO: {melhor['nome']}")
    print(f"  Base $100.00 -> Final ${melhor['cap']:.2f} | Lucro: ${melhor['lucro']:+.2f} ({melhor['pct']:+.2f}%)")
    if not melhor["df_t"].empty:
        print("\n--- Motivos de Saida ---")
        print(melhor["df_t"].groupby("motivo")["pnl_liq"].agg(["count", "sum", "mean"]).to_string())
        print("\n--- Resumo Mensal ---")
        m = melhor["df_t"].groupby("mes").agg(
            trades=("pnl_liq", "count"),
            wins=("pnl_liq", lambda s: int((s > 0).sum())),
            pnl=("pnl_liq", "sum"),
            cap=("cap", "last"),
        )
        print(m.to_string())


if __name__ == "__main__":
    main()
