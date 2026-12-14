"""Backtest de 12 meses da estrategia Apex Dinamics Grid com a configuracao atual.

Configuracao espelhada do ambiente live (.env + main.py):
  - Par: SOL/USDT:USDT (KuCoin Futures)
  - Timeframe: 5m (365 dias = ~105.120 velas)
  - Estrategia: apex_dinamics_grid (EstrategiaApexDinamicsGrid)
  - Parametros: JANELA_PIVO=4, QTD_NIVEIS=4, STOP_MODO=fora_caixinha,
    FOLGA_STOP=0.1, AMPLITUDE_MIN_PCT=0.4, KER_FILTRO_ATIVO=true (0.25),
    MAX_STOP_PCT=1.5
  - Risco: FRACAO_BANCA=0.333, ALAVANCAGEM_MAX=5, PERDA_DIARIA_MAX_PCT=30.0
  - Entrada: TIPO_ORDEM=LIMIT_RETESTE (prazo 4 candles, maker 0.02%)
  - Saida: POLITICA_SAIDA=P90 (stop 2.052%, trigger 0.859%, espaco 1.0x + BE/trailing)
  - Grid de Recuperacao: offset=2.0% apos stop, step=1.0%, mult=1.5x, max_levels=4, tp=0.8%
  - Circuit Breaker: 2 losses em 6h -> pausa 6h
  - Taxas KuCoin Futures: Maker 0.02% | Taker 0.06% + Slippage 0.01%
"""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

import ccxt
import numpy as np
import pandas as pd

from core.risk import GerenciadorRisco, ParametrosRisco
from strategies.base import Direcao
from strategies.strategy import EstrategiaApexDinamicsGrid


CACHE_PATH = BASE_DIR / "data" / "backtest_cache" / "SOLUSDT_5m_12m.csv"


def carregar_ou_baixar_12m(symbol: str = "SOL/USDT:USDT", dias: int = 365) -> pd.DataFrame:
    """Carrega cache local de 12 meses ou baixa via Binance/KuCoin Futures (5m)."""
    if CACHE_PATH.exists():
        df = pd.read_csv(CACHE_PATH)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp").sort_index()
        if len(df) >= dias * 288 * 0.95:
            print(f"[CACHE] Carregado {len(df)} velas de {CACHE_PATH.name} ({df.index[0]} -> {df.index[-1]})")
            return df

    target_candles = dias * 288
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - target_candles * 5 * 60 * 1000

    # Tenta Binance Futures primeiro (1500 velas/req = ~70 reqs); fallback KuCoin Futures (200 velas/req)
    all_ohlcv = []
    fonte = "Binance Futures"
    try:
        ex = ccxt.binanceusdm({"enableRateLimit": True, "timeout": 25000})
        curr = start_ms
        while len(all_ohlcv) < target_candles:
            batch = ex.fetch_ohlcv(symbol, timeframe="5m", since=curr, limit=1500)
            if not batch:
                break
            all_ohlcv.extend(batch)
            nxt = batch[-1][0] + 300_000
            if nxt <= curr or nxt >= now_ms:
                break
            curr = nxt
            time.sleep(0.08)
    except Exception as exc:
        print(f"[AVISO] Binance falhou ({exc}), tentando KuCoin Futures...")
        all_ohlcv = []

    if len(all_ohlcv) < target_candles * 0.8:
        fonte = "KuCoin Futures"
        all_ohlcv = []
        ex = ccxt.kucoinfutures({"enableRateLimit": True, "timeout": 25000})
        curr = start_ms
        while len(all_ohlcv) < target_candles:
            try:
                batch = ex.fetch_ohlcv(symbol, timeframe="5m", since=curr, limit=200)
                if not batch:
                    break
                all_ohlcv.extend(batch)
                nxt = batch[-1][0] + 300_000
                if nxt <= curr or nxt >= now_ms:
                    break
                curr = nxt
                time.sleep(0.06)
            except Exception:
                time.sleep(0.5)

    unique_map = {item[0]: item for item in all_ohlcv}
    sorted_items = [unique_map[k] for k in sorted(unique_map.keys())][-target_candles:]
    df = pd.DataFrame(
        sorted_items,
        columns=["open_time", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df = df.set_index("timestamp")[["open", "high", "low", "close", "volume"]].astype(float)

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.reset_index().to_csv(CACHE_PATH, index=False)
    print(f"[DOWNLOAD {fonte}] {len(df)} velas salvas em {CACHE_PATH.name} ({df.index[0]} -> {df.index[-1]})")
    return df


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


def executar_backtest_12m(df: pd.DataFrame, capital_inicial: float = 100.0) -> dict:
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
        grid_start_offset_pct=0.02,
        grid_step_pct=0.01,
        grid_mult=1.5,
        grid_max_levels=4,
        grid_tp_pct=0.008,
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

    fracao_banca = 0.333
    alavancagem = 5
    max_stop_pct = 1.5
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
    dia_atual = None
    pnl_dia = 0.0

    posicao: Optional[PosicaoSim] = None
    pendente: Optional[dict] = None

    trades = []
    liquidacoes = 0
    sinais_totais = 0
    retestes_expirados = 0

    n = len(df)
    warmup = 40
    # Pre-extrai arrays numpy para velocidade
    opens = df["open"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    timestamps = df.index

    def fechar_posicao(pos: PosicaoSim, preco_saida: float, motivo: str, ts_saida: pd.Timestamp) -> None:
        nonlocal capital, pico_capital, max_dd_pct, pnl_dia, cb_fechamentos, cb_suspenso_ate, posicao
        compra = pos.side == "buy"
        preco_eff = preco_saida * (1.0 - slippage if compra else 1.0 + slippage)
        pnl_bruto = (preco_eff - pos.entrada) * pos.amount * (1.0 if compra else -1.0)
        taxa_saida = pos.amount * preco_eff * taxa_taker
        pnl_liq = pnl_bruto - taxa_saida - pos.taxas_pagas

        capital = max(0.0, capital + pnl_liq)
        pnl_dia += pnl_liq
        if capital > pico_capital:
            pico_capital = capital
        dd = ((pico_capital - capital) / pico_capital * 100.0) if pico_capital > 0 else 100.0
        if dd > max_dd_pct:
            max_dd_pct = dd

        trades.append({
            "aberta_em": pos.aberta_em,
            "fechada_em": ts_saida,
            "mes": ts_saida.strftime("%Y-%m"),
            "side": pos.side,
            "entrada": pos.entrada,
            "saida": preco_eff,
            "motivo": motivo,
            "grid_ativo": pos.grid_ativo,
            "grid_niveis": pos.grid_niveis,
            "pnl_liq": pnl_liq,
            "capital_apos": capital,
        })

        ts_seg = ts_saida.timestamp()
        gain = (pnl_liq > 0) or (motivo == "alvo") or (motivo == "grid_tp")
        cb_fechamentos.append((ts_seg, "GAIN" if gain else "LOSS"))
        cb_fechamentos = [f for f in cb_fechamentos if f[0] >= ts_seg - cb_janela_seg]
        if len(cb_fechamentos) >= cb_max_losses and all(r == "LOSS" for _, r in cb_fechamentos[-cb_max_losses:]):
            cb_suspenso_ate = ts_seg + cb_pausa_seg
        posicao = None

    for i in range(warmup, n):
        ts = timestamps[i]
        ts_seg = ts.timestamp()
        hi, lo, cl = highs[i], lows[i], closes[i]

        dia_str = ts.strftime("%Y-%m-%d")
        if dia_str != dia_atual:
            dia_atual = dia_str
            pnl_dia = 0.0

        if capital <= 0.5:
            break

        # 1) Gerencia ordem pendente LIMIT_RETESTE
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
                # Continua no mesmo candle para checar stop/alvo se necessario
            else:
                if pendente["esperados"] >= prazo_reteste:
                    retestes_expirados += 1
                    pendente = None
                continue

        # 2) Gerencia posicao aberta
        if posicao is not None:
            p = posicao
            compra = p.side == "buy"

            # Checa liquidacao (equity + pnl nao realizado <= 0)
            pior_preco = lo if compra else hi
            pnl_nao_real = (pior_preco - p.entrada) * p.amount * (1.0 if compra else -1.0)
            if capital + pnl_nao_real - p.taxas_pagas <= 0.0:
                liquidacoes += 1
                liq_price = p.entrada - (capital - p.taxas_pagas) / p.amount if compra else p.entrada + (capital - p.taxas_pagas) / p.amount
                fechar_posicao(p, liq_price, "liquidacao", ts)
                continue

            if not p.grid_ativo:
                # Verifica stop (ou ativacao do Grid se stop ainda nao esta no lucro)
                atingiu_stop = (lo <= p.stop) if compra else (hi >= p.stop)
                if atingiu_stop:
                    lucro_travado = (p.stop > p.entrada) if compra else (p.stop < p.entrada)
                    if lucro_travado:
                        fechar_posicao(p, p.stop, "trailing_stop", ts)
                        continue
                    # Ativa Grid de recuperacao no stop
                    p.grid_ativo = True
                    p.grid_stop_ref = p.stop
                    p.grid_lote_base = p.amount
                    p.grid_niveis = 0
                    p.grid_ultimo_preco = p.stop
                    p.alvo = p.entrada * (1.0 + estrategia.grid_tp_pct) if compra else p.entrada * (1.0 - estrategia.grid_tp_pct)
                else:
                    # Verifica alvo antes de atualizar trailing
                    atingiu_alvo = (hi >= p.alvo) if compra else (lo <= p.alvo)
                    if atingiu_alvo:
                        fechar_posicao(p, p.alvo, "alvo", ts)
                        continue
                    atualizar_trailing_p90(p, hi, lo)
                    continue

            # Grid ativo: verifica novos niveis e TP do Grid
            if p.grid_ativo:
                while p.grid_niveis < estrategia.grid_max_levels:
                    prox_gatilho = (
                        (p.grid_stop_ref * (1.0 - estrategia.grid_start_offset_pct) if compra else p.grid_stop_ref * (1.0 + estrategia.grid_start_offset_pct))
                        if p.grid_niveis == 0
                        else (p.grid_ultimo_preco * (1.0 - estrategia.grid_step_pct) if compra else p.grid_ultimo_preco * (1.0 + estrategia.grid_step_pct))
                    )
                    disparou = (lo <= prox_gatilho) if compra else (hi >= prox_gatilho)
                    if not disparou:
                        break
                    novo_nivel = p.grid_niveis + 1
                    novo_lote = round(p.grid_lote_base * (estrategia.grid_mult ** novo_nivel), 4)
                    preco_exec = prox_gatilho * (1.0 + slippage if compra else 1.0 - slippage)
                    p.taxas_pagas += novo_lote * preco_exec * taxa_taker
                    p.entrada = ((p.amount * p.entrada) + (novo_lote * preco_exec)) / (p.amount + novo_lote)
                    p.amount += novo_lote
                    p.grid_niveis = novo_nivel
                    p.grid_ultimo_preco = preco_exec
                    p.alvo = p.entrada * (1.0 + estrategia.grid_tp_pct) if compra else p.entrada * (1.0 - estrategia.grid_tp_pct)

                    # Re-checa liquidacao imediata apos aumentar lote
                    pnl_nr = (pior_preco - p.entrada) * p.amount * (1.0 if compra else -1.0)
                    if capital + pnl_nr - p.taxas_pagas <= 0.0:
                        liquidacoes += 1
                        fechar_posicao(p, pior_preco, "liquidacao_grid", ts)
                        break

                if posicao is None:
                    continue

                atingiu_tp_grid = (hi >= p.alvo) if compra else (lo <= p.alvo)
                if atingiu_tp_grid:
                    fechar_posicao(p, p.alvo, "grid_tp", ts)
                continue

        # 3) Sem posicao e sem pendente: checa Circuit Breaker
        if ts_seg < cb_suspenso_ate:
            continue

        # Avalia estrategia com janela de 300 candles fechados (igual CANDLE_LIMIT=300)
        janela_df = df.iloc[max(0, i - 300): i + 1]
        sinal = estrategia.avaliar(janela_df)
        if sinal is None:
            continue
        sinais_totais += 1

        if max_stop_pct > 0 and sinal.preco_entrada > 0:
            dist_stop_pct = abs(sinal.preco_entrada - sinal.stop_loss) / sinal.preco_entrada * 100.0
            if dist_stop_pct > max_stop_pct:
                continue

        ok, _ = risco.validar_sinal(sinal, capital, 0, pnl_dia)
        if not ok:
            continue

        m = re.search(r"\(([\d.]+)\)", sinal.motivo or "")
        if not m:
            continue
        nivel = float(m.group(1))
        qtd = round(capital * fracao_banca * alavancagem / sinal.preco_entrada, 4)
        if qtd <= 0:
            continue

        pendente = {
            "side": sinal.direcao.value,
            "nivel": nivel,
            "amount": qtd,
            "alvos": list(sinal.alvos or []),
            "esperados": 0,
        }

    # Fecha posicao aberta no fim dos dados para contabilizar MTM
    if posicao is not None:
        fechar_posicao(posicao, closes[-1], "fim_dados", timestamps[-1])

    df_trades = pd.DataFrame(trades)
    total_trades = len(df_trades)
    wins = int((df_trades["pnl_liq"] > 0).sum()) if total_trades else 0
    losses = total_trades - wins
    winrate = (wins / total_trades * 100.0) if total_trades else 0.0
    soma_ganhos = float(df_trades.loc[df_trades["pnl_liq"] > 0, "pnl_liq"].sum()) if total_trades else 0.0
    soma_perdas = float(abs(df_trades.loc[df_trades["pnl_liq"] <= 0, "pnl_liq"].sum())) if total_trades else 0.0
    pf = (soma_ganhos / soma_perdas) if soma_perdas > 0 else float("inf")
    lucro_total = capital - capital_inicial
    lucro_pct = (lucro_total / capital_inicial) * 100.0

    return {
        "capital_inicial": capital_inicial,
        "capital_final": capital,
        "lucro_total": lucro_total,
        "lucro_pct": lucro_pct,
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "winrate": winrate,
        "profit_factor": pf,
        "max_dd_pct": max_dd_pct,
        "sinais_totais": sinais_totais,
        "retestes_expirados": retestes_expirados,
        "liquidacoes": liquidacoes,
        "df_trades": df_trades,
    }


def main() -> None:
    print("=" * 78)
    print("BACKTEST 12 MESES - APEX DINAMICS GRID (CONFIGURACAO ATUAL)")
    print("=" * 78)
    df = carregar_ou_baixar_12m("SOL/USDT:USDT", dias=365)
    t0 = time.time()
    res = executar_backtest_12m(df, capital_inicial=100.0)
    dt = time.time() - t0

    df_t = res["df_trades"]
    print(f"\nTempo de simulacao: {dt:.1f}s | Velas: {len(df)}")
    print(f"Sinais gerados: {res['sinais_totais']} | Retestes expirados: {res['retestes_expirados']}")
    print(f"Total Trades: {res['total_trades']} | Wins: {res['wins']} | Losses: {res['losses']} | Winrate: {res['winrate']:.2f}%")
    print(f"Profit Factor: {res['profit_factor']:.2f} | Max Drawdown: {res['max_dd_pct']:.2f}% | Liquidacoes: {res['liquidacoes']}")

    if not df_t.empty:
        print("\n--- Motivos de Saida ---")
        print(df_t.groupby("motivo")["pnl_liq"].agg(["count", "sum", "mean"]).to_string())

        grid_trades = df_t[df_t["grid_ativo"]]
        print(f"\n--- Grid de Recuperacao ---")
        print(f"Ativacoes do Grid: {len(grid_trades)} | Niveis max: {df_t['grid_niveis'].max()}")
        if not grid_trades.empty:
            print(grid_trades.groupby("grid_niveis")["pnl_liq"].agg(["count", "sum"]).to_string())

        print("\n--- Resumo Mensal (Base $100) ---")
        mensal = df_t.groupby("mes").agg(
            trades=("pnl_liq", "count"),
            wins=("pnl_liq", lambda s: int((s > 0).sum())),
            pnl_usdt=("pnl_liq", "sum"),
            cap_fim=("capital_apos", "last"),
        )
        print(mensal.to_string())

    print("\n" + "=" * 78)
    print(f"RESULTADO FINAL (BASE $100.00):")
    print(f"  Capital Inicial : $ {res['capital_inicial']:.2f}")
    print(f"  Capital Final   : $ {res['capital_final']:.2f}")
    print(f"  Lucro Total ($) : $ {res['lucro_total']:+.2f}")
    print(f"  Lucro Total (%) :   {res['lucro_pct']:+.2f}%")
    print("=" * 78)


if __name__ == "__main__":
    main()
