"""Estudo comparativo de 12 meses: Alternativas e Incrementos para Apex Dinamics Grid.

Testa 7 variantes sobre os mesmos 105.120 candles de 5m (SOL/USDT:USDT, 12 meses)
com base de $100.00 e taxas reais da KuCoin Futures (Maker 0.02% | Taker 0.06% + Slippage 0.01%):

  V0  - Baseline Atual (Grid 4 niveis mult=1.5x, sem hedge, sem hard stop)
  V1  - Apex Dinamics Puro (Sem Grid, Stop P90 -2.052%)
  V2a - Hedge Proporcional 50% na Grid 3 + Hard Stop (-2% apos Grid 4)
  V2b - Hedge Proporcional 100% (Lock) na Grid 3 + Trailing no Hedge (1.5% / 0.8%)
  V2c - Hedge Proporcional 75% na Grid 3 + Trailing no Hedge + Hard Stop (-3% apos Grid 4)
  V3  - Grid Conservador (mult=1.0x, max_levels=3, Hard Stop -2.5% apos Grid 3)
  V4  - Apex Puro + Filtro Macro EMA600 (aprox. EMA50 1h)
"""
from __future__ import annotations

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


@dataclass
class HedgePos:
    side: str        # oposto a perna principal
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
    extremo: float
    aberta_em: pd.Timestamp
    trig: float
    espaco: float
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


def calcular_stop_protecao_pct(p: PosicaoSim, preco: float) -> Optional[float]:
    if p.entrada <= 0:
        return None
    compra = p.side == "buy"
    p.extremo = max(p.extremo, preco) if compra else min(p.extremo, preco)
    avanco_pct = ((p.extremo - p.entrada) / p.entrada) if compra else ((p.entrada - p.extremo) / p.entrada)
    cand = None
    if avanco_pct >= 0.010:
        cand = p.extremo * (1.0 - 0.005) if compra else p.extremo * (1.0 + 0.005)
    elif avanco_pct >= 0.006:
        cand = p.entrada * (1.0 + 0.001) if compra else p.entrada * (1.0 - 0.001)
    if cand is not None and ((cand > p.stop) if compra else (cand < p.stop)):
        return cand
    return None


def atualizar_trailing_p90(p: PosicaoSim, hi: float, lo: float) -> None:
    compra = p.side == "buy"
    preco_fav = hi if compra else lo
    avanco = (preco_fav - p.entrada) if compra else (p.entrada - preco_fav)
    p.extremo = max(p.extremo, preco_fav) if compra else min(p.extremo, preco_fav)
    if p.trig > 0 and avanco >= p.trig:
        p.trailing_ativo = True
    novo = None
    if p.trailing_ativo and p.espaco > 0:
        cand = p.extremo - p.espaco if compra else p.extremo + p.espaco
        if (cand > p.stop) if compra else (cand < p.stop):
            novo = cand
    if novo is None:
        novo = calcular_stop_protecao_pct(p, preco_fav)
    if novo is not None:
        p.stop = novo


def precomputar_sinais(df: pd.DataFrame) -> dict[int, dict]:
    """Pre-computa sinais da estrategia para todos os candles (executa 1x para todas variantes)."""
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
        janela_df = df.iloc[max(0, i - 300): i + 1]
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
            "alvos": list(sinal.alvos or []),
        }
    return sinais


def rodar_variante(
    df: pd.DataFrame,
    sinais_cache: dict[int, dict],
    ema600: np.ndarray,
    nome: str,
    usar_grid: bool = True,
    grid_mult: float = 1.5,
    grid_max_levels: int = 4,
    grid_start_offset_pct: float = 0.02,
    grid_step_pct: float = 0.01,
    grid_tp_pct: float = 0.008,
    hard_stop_apos_ultimo_pct: Optional[float] = None,
    hedge_grid_nivel: Optional[int] = None,
    hedge_ratio: float = 0.0,
    hedge_trailing_trig_pct: float = 0.015,
    hedge_trailing_dist_pct: float = 0.008,
    usar_filtro_ema: bool = False,
    capital_inicial: float = 100.0,
) -> dict:
    fracao_banca = 0.333
    alavancagem = 5
    prazo_reteste = 4
    p90_stop_pct = 2.052
    p90_trigger_pct = 0.859
    p90_espaco_mult = 1.0

    taxa_maker = 0.0002
    taxa_taker = 0.0006
    slippage = 0.0001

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

    def pnl_hedge_atual(h: HedgePos, preco_saida: float) -> float:
        h_compra = h.side == "buy"
        p_eff = preco_saida * (1.0 - slippage if h_compra else 1.0 + slippage)
        bruto = (p_eff - h.entrada) * h.amount * (1.0 if h_compra else -1.0)
        taxa_out = h.amount * p_eff * taxa_taker
        return bruto - taxa_out - h.taxas_entrada

    def fechar_posicao(pos: PosicaoSim, preco_saida: float, motivo: str, ts_saida: pd.Timestamp) -> None:
        nonlocal capital, pico_capital, max_dd_pct, cb_fechamentos, cb_suspenso_ate, posicao
        compra = pos.side == "buy"
        preco_eff = preco_saida * (1.0 - slippage if compra else 1.0 + slippage)
        pnl_bruto = (preco_eff - pos.entrada) * pos.amount * (1.0 if compra else -1.0)
        taxa_saida = pos.amount * preco_eff * taxa_taker
        pnl_principal = pnl_bruto - taxa_saida - pos.taxas_pagas

        pnl_h = pos.hedge_pnl_realizado
        if pos.hedge is not None and pos.hedge.ativo:
            pnl_h += pnl_hedge_atual(pos.hedge, preco_saida)
            pos.hedge.ativo = False

        pnl_liq = pnl_principal + pnl_h
        capital = max(0.0, capital + pnl_liq)
        if capital > pico_capital:
            pico_capital = capital
        dd = ((pico_capital - capital) / pico_capital * 100.0) if pico_capital > 0 else 100.0
        if dd > max_dd_pct:
            max_dd_pct = dd

        trades.append({
            "mes": ts_saida.strftime("%Y-%m"),
            "motivo": motivo,
            "grid_ativo": pos.grid_ativo,
            "grid_niveis": pos.grid_niveis,
            "pnl_liq": pnl_liq,
            "capital_apos": capital,
        })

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

        # 1) Pendente LIMIT_RETESTE
        if pendente is not None:
            compra = pendente["side"] == "buy"
            pendente["esperados"] += 1
            tocado = (lo <= pendente["nivel"]) if compra else (hi >= pendente["nivel"])
            if tocado:
                preco_exec = pendente["nivel"]
                dist = preco_exec * p90_stop_pct / 100.0
                stop = preco_exec - dist if compra else preco_exec + dist
                trig = preco_exec * p90_trigger_pct / 100.0
                espaco = dist * p90_espaco_mult
                alvos = pendente["alvos"]
                alvo = float(alvos[0]) if alvos else preco_exec
                taxa_ent = pendente["amount"] * preco_exec * taxa_maker
                posicao = PosicaoSim(
                    side=pendente["side"],
                    amount=pendente["amount"],
                    entrada=preco_exec,
                    stop=stop,
                    alvo=alvo,
                    extremo=preco_exec,
                    aberta_em=ts,
                    trig=trig,
                    espaco=espaco,
                    taxas_pagas=taxa_ent,
                )
                pendente = None
            else:
                if pendente["esperados"] >= prazo_reteste:
                    pendente = None
                continue

        # 2) Posicao aberta
        if posicao is not None:
            p = posicao
            compra = p.side == "buy"

            # Checa liquidacao considerando hedge ativo
            pior_preco = lo if compra else hi
            pnl_nr = (pior_preco - p.entrada) * p.amount * (1.0 if compra else -1.0)
            if p.hedge is not None and p.hedge.ativo:
                h = p.hedge
                h_compra = h.side == "buy"
                pnl_nr += (pior_preco - h.entrada) * h.amount * (1.0 if h_compra else -1.0) - h.taxas_entrada
            if capital + pnl_nr + p.hedge_pnl_realizado - p.taxas_pagas <= 0.0:
                liquidacoes += 1
                fechar_posicao(p, pior_preco, "liquidacao", ts)
                continue

            if not p.grid_ativo:
                atingiu_stop = (lo <= p.stop) if compra else (hi >= p.stop)
                if atingiu_stop:
                    lucro_travado = (p.stop > p.entrada) if compra else (p.stop < p.entrada)
                    if lucro_travado or not usar_grid:
                        motivo = "trailing_stop" if lucro_travado else "stop"
                        fechar_posicao(p, p.stop, motivo, ts)
                        continue
                    # Ativa Grid
                    p.grid_ativo = True
                    p.grid_stop_ref = p.stop
                    p.grid_lote_base = p.amount
                    p.grid_niveis = 0
                    p.grid_ultimo_preco = p.stop
                    p.alvo = p.entrada * (1.0 + grid_tp_pct) if compra else p.entrada * (1.0 - grid_tp_pct)
                else:
                    atingiu_alvo = (hi >= p.alvo) if compra else (lo <= p.alvo)
                    if atingiu_alvo:
                        fechar_posicao(p, p.alvo, "alvo", ts)
                        continue
                    atualizar_trailing_p90(p, hi, lo)
                    continue

            # Grid ativo
            if p.grid_ativo:
                # Gerencia Hedge ativo (trailing stop do hedge)
                if p.hedge is not None and p.hedge.ativo:
                    h = p.hedge
                    h_compra = h.side == "buy"
                    h_fav = hi if h_compra else lo
                    h.extremo = max(h.extremo, h_fav) if h_compra else min(h.extremo, h_fav)
                    h_avanco_pct = ((h.extremo - h.entrada) / h.entrada) if h_compra else ((h.entrada - h.extremo) / h.entrada)
                    if h_avanco_pct >= hedge_trailing_trig_pct:
                        h.trailing_ativo = True
                        cand = h.extremo * (1.0 - hedge_trailing_dist_pct) if h_compra else h.extremo * (1.0 + hedge_trailing_dist_pct)
                        if (cand > h.stop) if h_compra else (cand < h.stop):
                            h.stop = cand
                    # Checa se stop/trailing do hedge foi atingido (so fecha no trailing se ja estiver no lucro!)
                    if h.trailing_ativo:
                        h_stop_hit = (lo <= h.stop) if h_compra else (hi >= h.stop)
                        if h_stop_hit:
                            p.hedge_pnl_realizado += pnl_hedge_atual(h, h.stop)
                            h.ativo = False

                # Hard stop do Grid (apos ultimo nivel)
                if p.hard_stop_price is not None:
                    hs_hit = (lo <= p.hard_stop_price) if compra else (hi >= p.hard_stop_price)
                    if hs_hit:
                        fechar_posicao(p, p.hard_stop_price, "hard_stop_grid", ts)
                        continue

                # Verifica novos niveis de Grid
                while p.grid_niveis < grid_max_levels:
                    prox_gatilho = (
                        (p.grid_stop_ref * (1.0 - grid_start_offset_pct) if compra else p.grid_stop_ref * (1.0 + grid_start_offset_pct))
                        if p.grid_niveis == 0
                        else (p.grid_ultimo_preco * (1.0 - grid_step_pct) if compra else p.grid_ultimo_preco * (1.0 + grid_step_pct))
                    )
                    disparou = (lo <= prox_gatilho) if compra else (hi >= prox_gatilho)
                    if not disparou:
                        break
                    novo_nivel = p.grid_niveis + 1
                    novo_lote = round(p.grid_lote_base * (grid_mult ** novo_nivel), 4)
                    preco_exec = prox_gatilho * (1.0 + slippage if compra else 1.0 - slippage)
                    p.taxas_pagas += novo_lote * preco_exec * taxa_taker
                    p.entrada = ((p.amount * p.entrada) + (novo_lote * preco_exec)) / (p.amount + novo_lote)
                    p.amount += novo_lote
                    p.grid_niveis = novo_nivel
                    p.grid_ultimo_preco = preco_exec
                    p.alvo = p.entrada * (1.0 + grid_tp_pct) if compra else p.entrada * (1.0 - grid_tp_pct)

                    # Abre Hedge proporcional ao atingir o nivel configurado (ex: 3a grid)
                    if hedge_grid_nivel is not None and novo_nivel == hedge_grid_nivel and hedge_ratio > 0 and p.hedge is None:
                        h_side = "sell" if compra else "buy"
                        h_amount = round(p.amount * hedge_ratio, 4)
                        h_exec = preco_exec
                        h_taxa = h_amount * h_exec * taxa_taker
                        h_stop_init = h_exec * (1.0 + 0.05) if h_side == "sell" else h_exec * (1.0 - 0.05)
                        p.hedge = HedgePos(
                            side=h_side,
                            amount=h_amount,
                            entrada=h_exec,
                            extremo=h_exec,
                            stop=h_stop_init,
                            ativo=True,
                            taxas_entrada=h_taxa,
                        )

                    # Define hard stop apos ultimo nivel do grid
                    if novo_nivel == grid_max_levels and hard_stop_apos_ultimo_pct is not None:
                        p.hard_stop_price = preco_exec * (1.0 - hard_stop_apos_ultimo_pct) if compra else preco_exec * (1.0 + hard_stop_apos_ultimo_pct)

                # TP do Grid
                atingiu_tp = (hi >= p.alvo) if compra else (lo <= p.alvo)
                if atingiu_tp:
                    fechar_posicao(p, p.alvo, "grid_tp", ts)
                continue

        # 3) Sem posicao: checa Circuit Breaker e sinal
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
            "alvos": sig["alvos"],
            "esperados": 0,
        }

    if posicao is not None:
        fechar_posicao(posicao, closes[-1], "fim_dados", timestamps[-1])

    df_t = pd.DataFrame(trades)
    total_trades = len(df_t)
    wins = int((df_t["pnl_liq"] > 0).sum()) if total_trades else 0
    wr = (wins / total_trades * 100.0) if total_trades else 0.0
    ganhos = float(df_t.loc[df_t["pnl_liq"] > 0, "pnl_liq"].sum()) if total_trades else 0.0
    perdas = float(abs(df_t.loc[df_t["pnl_liq"] <= 0, "pnl_liq"].sum())) if total_trades else 0.0
    pf = (ganhos / perdas) if perdas > 0 else float("inf")
    lucro = capital - capital_inicial
    lucro_pct = (lucro / capital_inicial) * 100.0

    return {
        "nome": nome,
        "trades": total_trades,
        "wins": wins,
        "wr": wr,
        "pf": pf,
        "dd": max_dd_pct,
        "liq": liquidacoes,
        "cap_final": capital,
        "lucro": lucro,
        "lucro_pct": lucro_pct,
        "df_t": df_t,
    }


def main() -> None:
    df = pd.read_csv(CACHE_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    ema600 = df["close"].ewm(span=600, adjust=False).mean().to_numpy(dtype=float)

    t0 = time.time()
    sinais_cache = precomputar_sinais(df)
    print(f"Dataset: {len(df)} velas | Sinais validos pre-computados: {len(sinais_cache)} ({time.time()-t0:.1f}s)\n")

    variantes = [
        dict(nome="V0: Baseline Atual (Grid 4x1.5, s/ stop)", usar_grid=True, grid_mult=1.5, grid_max_levels=4),
        dict(nome="V1: Apex Puro (Sem Grid, Stop P90)", usar_grid=False),
        dict(nome="V2a: Hedge 50% na Grid 3 + HardStop -2%", usar_grid=True, grid_mult=1.5, grid_max_levels=4, hard_stop_apos_ultimo_pct=0.02, hedge_grid_nivel=3, hedge_ratio=0.50),
        dict(nome="V2b: Hedge 100% Lock Grid 3 + Trail Hedge", usar_grid=True, grid_mult=1.5, grid_max_levels=4, hard_stop_apos_ultimo_pct=0.03, hedge_grid_nivel=3, hedge_ratio=1.00),
        dict(nome="V2c: Hedge 75% Grid 3 + Trail + Stop -3%", usar_grid=True, grid_mult=1.5, grid_max_levels=4, hard_stop_apos_ultimo_pct=0.03, hedge_grid_nivel=3, hedge_ratio=0.75),
        dict(nome="V3: Grid Conservador (3x1.0 + Stop -2.5%)", usar_grid=True, grid_mult=1.0, grid_max_levels=3, hard_stop_apos_ultimo_pct=0.025),
        dict(nome="V4: Apex Puro + Filtro Macro EMA600", usar_grid=False, usar_filtro_ema=True),
    ]

    resultados = []
    for cfg in variantes:
        res = rodar_variante(df, sinais_cache, ema600, **cfg)
        resultados.append(res)

    print("=" * 105)
    print(f"{'Estrategia':<42} | {'Trades':>6} | {'WR%':>6} | {'PF':>5} | {'MaxDD%':>7} | {'Liq':>3} | {'Cap($100)':>9} | {'Lucro%':>9}")
    print("-" * 105)
    for r in resultados:
        print(
            f"{r['nome']:<42} | {r['trades']:>6} | {r['wr']:>5.1f}% | {r['pf']:>5.2f} | "
            f"{r['dd']:>6.2f}% | {r['liq']:>3} | ${r['cap_final']:>8.2f} | {r['lucro_pct']:>+8.2f}%"
        )
    print("=" * 105)

    melhor = max(resultados, key=lambda x: x["cap_final"])
    print(f"\nMELHOR VARIANTE: {melhor['nome']}")
    print(f"  Base $100.00 -> Final ${melhor['cap_final']:.2f} | Lucro: ${melhor['lucro']:+.2f} ({melhor['lucro_pct']:+.2f}%)")
    if not melhor["df_t"].empty:
        print("\n--- Resumo Mensal da Melhor Variante ---")
        m = melhor["df_t"].groupby("mes").agg(
            trades=("pnl_liq", "count"),
            wins=("pnl_liq", lambda s: int((s > 0).sum())),
            pnl=("pnl_liq", "sum"),
            cap=("capital_apos", "last"),
        )
        print(m.to_string())


if __name__ == "__main__":
    main()
