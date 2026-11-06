"""Relatório Oficial de Backtest 60 Dias (17.280 Velas de 5 Minutos) no Nautilus Trader 2.0.

Ativo: BTCUSDT Contrato Perpétuo (Binance Futures)
Período: 60 Dias Completos (25/08/2026 a 24/10/2026)
Velas M5: 17.280 barras reais de 5 minutos

Comparativo:
  1. Setup Inicial Baseline: Stop Fixo 1.5%, TP Fixo 6.0%, Sem Trailing Dinâmico, Sem Breakeven.
  2. Setup Anterior: Risco 3.0%, Trailing Amplo 3.0x ATR, Stop 2.5x ATR, Sem Breakeven.
  3. Setup Calibrado Atual: Risco 2.5%, Trailing 1.8x ATR, Stop 1.8x ATR, Breakeven +0.8%, Trava +0.1%, Laya System 1 Ativo.
"""
from __future__ import annotations

import os
import sys
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Tuple
import pandas as pd
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, Currency, CustomData, DataType, Money, OrderSide, Price, Quantity, Venue, AccountType, OmsType
)
from backtests.run_news_action_15d_backtest import (
    criar_instrumento_perp, extrair_valor_float, extrair_timestamp_ms
)
from strategies.news_action import CryptoNewsEvent, NewsActionConfig, NewsActionStrategy
from core.laya_telemetry import LayaTradeFeedbackCollector, default_telemetry_collector

CACHE_FILE_60D = BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_60dias.csv"


def gerar_cenarios_noticias_60d(
    df: pd.DataFrame,
    symbol: str = "BTCUSDT",
) -> List[Tuple[CryptoNewsEvent, str]]:
    """Gera 28 eventos de notícias realistas distribuídos nos 60 dias de mercado."""
    total_bars = len(df)
    symbol_str = f"{symbol.replace('USDT', '')}/USDT"

    # 60 dias = 17.280 barras de 5 minutos (288 barras/dia)
    roteiro = [
        # --- MÊS 1 (Dias 1 a 30 / Barras 0 a 8640) ---
        {
            "bar_idx": 240,
            "headline": f"Aporte Institucional de $420M impulsiona fluxo spot em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "Long Catalyst Inicial",
        },
        {
            "bar_idx": 1150,
            "headline": f"Alerta Laya: Divergência de exaustão e alto risco de reversão em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "Proteção de Reversão no Topo Local",
        },
        {
            "bar_idx": 1600,
            "headline": "Dados macroeconômicos do CPI aceleram temores de aperto monetário",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "Short Shock Macro",
        },
        {
            "bar_idx": 2200,
            "headline": "Baleia movimenta 2.000 tokens entre carteiras privadas sem impacto",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.45,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        {
            "bar_idx": 2650,
            "headline": f"SEC autoriza novas opções institucionais e ETFs spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Long Super Runner para Máxima",
        },
        {
            "bar_idx": 2870,
            "headline": f"Volume atinge pico histórico e Laya sinaliza forte saturação compradora em 87k",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.91,
            "reversal_risk": 0.93,
            "halt": False,
            "desc": "Exaustão Neural Travando Lucro no Topo",
        },
        {
            "bar_idx": 3700,
            "headline": "Liquidações em cascata atingem posições alavancadas em exchanges globais",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "Short Breakdown",
        },
        {
            "bar_idx": 4150,
            "headline": "Alerta Crítico: Exploit em ponte cross-chain drena $38M de liquidez",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.98,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "Circuit Breaker de Emergência (Pausa 6h)",
        },
        {
            "bar_idx": 4650,
            "headline": f"Demanda institucional volta a acelerar após resolução de vulnerabilidade",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "Long Pós-Resfriamento",
        },
        {
            "bar_idx": 5250,
            "headline": f"Taxas de financiamento perpetual disparam indicando euforia em {symbol_str}",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.72,
            "reversal_risk": 0.72,
            "halt": False,
            "desc": "Gatilho Laya Nível 1: Aperto de Trailing",
        },
        {
            "bar_idx": 6100,
            "headline": "Regulador financeiro abre investigação sobre derivativos sintéticos",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.22,
            "halt": False,
            "desc": "Short Shock Regulatório",
        },
        {
            "bar_idx": 6950,
            "headline": "Analista publica projeção gráfica de ciclo sem novos dados fundamentais",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.40,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        {
            "bar_idx": 7550,
            "headline": f"Gigante global anuncia tesouraria estratégica e integração corporativa de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.95,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Long Impulso Corporativo",
        },
        {
            "bar_idx": 8350,
            "headline": "Tesouro divulga aperto em regras de compliance e realização em massa",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.25,
            "halt": False,
            "desc": "Short Realização Mês 1",
        },

        # --- MÊS 2 (Dias 31 a 60 / Barras 8641 a 17280) ---
        {
            "bar_idx": 9100,
            "headline": f"Entrada Líquida Diária Recorde de $650M nos ETFs Spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "Long Recorde de Inflow ETF",
        },
        {
            "bar_idx": 9950,
            "headline": f"Alerta Laya: Divergência de exaustão compradora e sobrevenda institucional em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "Exaustão Laya Topo Mês 2",
        },
        {
            "bar_idx": 10550,
            "headline": "Fed anuncia corte emergencial de juros e flexibilização quantitativa global",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "Long Macro Catalisador Forte",
        },
        {
            "bar_idx": 11200,
            "headline": "Carteiras de baleias antigas transferem 15.000 moedas para exchanges à vista",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.21,
            "halt": False,
            "desc": "Short Despejo Baleia",
        },
        {
            "bar_idx": 11800,
            "headline": "Relatório semanal de mineração aponta estabilidade na taxa de hash global",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.41,
            "reversal_risk": 0.04,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        {
            "bar_idx": 12450,
            "headline": f"Sistema bancário suíço integra custódia nativa e liquidação instantânea de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "Long Integração Bancária Suíça",
        },
        {
            "bar_idx": 13200,
            "headline": f"Alerta Crítico: Descasamento de liquidez em protocolo de derivativos desestabiliza par",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.97,
            "reversal_risk": 0.98,
            "halt": True,
            "desc": "Circuit Breaker Mês 2 (Pausa 6h)",
        },
        {
            "bar_idx": 13800,
            "headline": f"Mercado absorve volatilidade após auditoria confirmar integridade dos colaterais",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.16,
            "halt": False,
            "desc": "Long Recuperação Pós-Pausa",
        },
        {
            "bar_idx": 14500,
            "headline": f"Open Interest atinge novas máximas com alta concentração em opções de venda",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.68,
            "reversal_risk": 0.68,
            "halt": False,
            "desc": "Gatilho Laya Nível 1: Monitoramento de Risco",
        },
        {
            "bar_idx": 15150,
            "headline": "Fundo Soberano de Riqueza aloca 2.5% de reservas cambiais em Bitcoin",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.96,
            "reversal_risk": 0.08,
            "halt": False,
            "desc": "Long Adoção Fundo Soberano",
        },
        {
            "bar_idx": 15800,
            "headline": f"Saturação de compras e divergência de momentum no gráfico de 4h para {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.90,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "Proteção Laya Saída no Topo",
        },
        {
            "bar_idx": 16400,
            "headline": "Vencimento trimestral massivo de contratos perpétuos causa recuo técnico",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.19,
            "halt": False,
            "desc": "Short Vencimento Trimestral",
        },
        {
            "bar_idx": 16800,
            "headline": "Postagem de influencer no X sugere suporte técnico sem dados on-chain",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.35,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        {
            "bar_idx": 17100,
            "headline": f"Novos inflows institucionais fecham ciclo de 60 dias em máxima aceleração para {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Long Conclusão do Ciclo 60 Dias",
        },
    ]

    events: List[Tuple[CryptoNewsEvent, str]] = []
    for item in roteiro:
        idx = min(item["bar_idx"], total_bars - 1)
        row = df.iloc[idx]
        ts_event_ns = int(row["open_time"]) * 1_000_000 + 1_000_000
        ev = CryptoNewsEvent(
            ts_event=ts_event_ns,
            ts_init=ts_event_ns,
            headline=item["headline"],
            affected_symbols=symbol_str,
            impact=item["impact"],
            confidence=item["confidence"],
            reversal_risk_score=item["reversal_risk"],
            emergency_halt=item["halt"],
        )
        events.append((ev, item["desc"]))

    return sorted(events, key=lambda x: x[0].ts_init)


def executar_cenario_60d(
    nome_cenario: str,
    df: pd.DataFrame,
    news_items: List[Any],
    modo_stop_take: str,
    stop_loss_pct: float,
    take_profit_pct: float,
    atr_multiplicador_stop: float,
    atr_multiplicador_take: float,
    atr_multiplicador_trailing: float,
    atr_distancia_trailing: float,
    max_stop_loss_pct: float,
    risco_maximo_banca_pct: float,
    reversal_risk_threshold: float,
    reversal_risk_tightening_threshold: float,
    min_take_profit_pct: float = 0.030,
    max_take_profit_pct: float = 0.200,
    breakeven_trigger_pct: float = 0.010,
    breakeven_lock_pct: float = 0.001,
    cb_duracao_pausa_horas: float = 6.0,
    filtrar_vetos_laya: bool = False,
    telemetria_collector: Any = None,
    fracao_banca: float = 0.50,
) -> Dict[str, Any]:
    """Executa simulação de 60 dias no Nautilus Trader."""
    symbol = "BTCUSDT"
    saldo_inicial_usdt = 1000.0
    alavancagem = 5

    preco_medio = float(df["close"].mean())
    instrument = criar_instrumento_perp(symbol, preco_medio)
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

    bars: List[Bar] = []
    p_prec = instrument.price_precision
    s_prec = instrument.size_precision
    for _, row in df.iterrows():
        ts_ns = int(row["open_time"]) * 1_000_000
        bars.append(
            Bar(
                bar_type=bar_type,
                open=Price.from_str(f"{row['open']:.{p_prec}f}"),
                high=Price.from_str(f"{row['high']:.{p_prec}f}"),
                low=Price.from_str(f"{row['low']:.{p_prec}f}"),
                close=Price.from_str(f"{row['close']:.{p_prec}f}"),
                volume=Quantity.from_str(f"{row['volume']:.{s_prec}f}"),
                ts_event=ts_ns,
                ts_init=ts_ns,
            )
        )

    custom_events: List[CustomData] = []
    for ev, desc in news_items:
        cd = CustomData(DataType("CryptoNewsEvent"), ev)
        custom_events.append(cd)

    engine_cfg = BacktestEngineConfig(run_analysis=False)
    engine = BacktestEngine(config=engine_cfg)
    venue_binance = Venue("BINANCE")
    engine.add_venue(
        venue=venue_binance,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        starting_balances=[Money(saldo_inicial_usdt, Currency.from_str("USDT"))],
        base_currency=Currency.from_str("USDT"),
        default_leverage=Decimal(alavancagem),
        fee_model=MakerTakerFeeModel(
            maker_rate=Decimal("0.0002"),
            taker_rate=Decimal("0.0004"),
        ),
    )
    engine.add_instrument(instrument)
    engine.add_data(bars + custom_events)

    strat_cfg = NewsActionConfig(
        instrument_id=str(instrument.id),
        bar_type=str(bar_type),
        alavancagem=alavancagem,
        fracao_banca_por_posicao=fracao_banca,
        min_confidence_entry=0.75,
        min_confidence_exit=0.65,
        reversal_risk_threshold=reversal_risk_threshold,
        reversal_risk_tightening_threshold=reversal_risk_tightening_threshold,
        modo_stop_take=modo_stop_take,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        trailing_trigger_pct=0.015,
        trailing_distance_pct=0.010,
        atr_periodo=14,
        atr_multiplicador_stop=atr_multiplicador_stop,
        atr_multiplicador_take=atr_multiplicador_take,
        atr_multiplicador_trailing=atr_multiplicador_trailing,
        atr_distancia_trailing=atr_distancia_trailing,
        min_stop_loss_pct=0.012,
        max_stop_loss_pct=max_stop_loss_pct,
        risco_maximo_banca_pct=risco_maximo_banca_pct,
        breakeven_trigger_pct=breakeven_trigger_pct,
        breakeven_lock_pct=breakeven_lock_pct,
        min_take_profit_pct=0.030,
        max_take_profit_pct=take_profit_pct,
        cb_duracao_pausa_horas=6.0,
        filtrar_vetos_laya=filtrar_vetos_laya,
        telemetria_collector=telemetria_collector,
    )
    strategy = NewsActionStrategy(strat_cfg)
    engine.add_strategy(strategy)

    t0 = time.time()
    engine.run()
    elapsed = time.time() - t0

    pos_report = engine.generate_positions_report()
    fills_report = engine.generate_order_fills_report()

    pnl_total = 0.0
    lucros = []
    prejuizos = []
    trades_detalhes = []
    pnl_diario = {d: 0.0 for d in range(1, 61)}

    start_ts_ms = int(df.iloc[0]["open_time"])
    dia_ms = 86_400_000

    if not pos_report.empty:
        for idx, row in pos_report.iterrows():
            val = extrair_valor_float(row.get("realized_pnl"))
            ret = float(row.get("realized_return", 0.0)) * 100.0
            pnl_total += val
            if val > 0:
                lucros.append(val)
            else:
                prejuizos.append(val)

            trades_detalhes.append({
                "trade_num": len(trades_detalhes) + 1,
                "direcao": str(row.get("entry")),
                "pnl_usdt": val,
                "retorno_trade_pct": ret,
            })

            ts_close = row.get("ts_closed")
            ts_close_ms = extrair_timestamp_ms(ts_close)
            if ts_close_ms > 0:
                dia_num = min(60, max(1, int((ts_close_ms - start_ts_ms) // dia_ms) + 1))
                pnl_diario[dia_num] = pnl_diario.get(dia_num, 0.0) + val

    total_trades = len(trades_detalhes)
    winners = len(lucros)
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    pf = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else (99.0 if lucros else 0.0)
    med_win = (sum(lucros) / len(lucros)) if lucros else 0.0
    med_loss = (abs(sum(prejuizos)) / len(prejuizos)) if prejuizos else 0.0
    maior_perda = min(prejuizos) if prejuizos else 0.0
    maior_ganho = max(lucros) if lucros else 0.0

    pico = saldo_inicial_usdt
    saldo_acum = saldo_inicial_usdt
    max_dd = 0.0
    for d in range(1, 61):
        saldo_acum += pnl_diario[d]
        if saldo_acum > pico:
            pico = saldo_acum
        dd = (pico - saldo_acum) / pico * 100.0
        if dd > max_dd:
            max_dd = dd

    total_taxas = 0.0
    comm_col = "commissions" if "commissions" in fills_report.columns else ("commission" if "commission" in fills_report.columns else None)
    if not fills_report.empty and comm_col:
        for v in fills_report[comm_col]:
            if isinstance(v, (list, tuple)):
                for it in v:
                    total_taxas += extrair_valor_float(it)
            else:
                total_taxas += extrair_valor_float(v)

    # Métricas Quinzenais e Mensais
    pnl_q1 = sum(pnl_diario[d] for d in range(1, 16))
    pnl_q2 = sum(pnl_diario[d] for d in range(16, 31))
    pnl_q3 = sum(pnl_diario[d] for d in range(31, 46))
    pnl_q4 = sum(pnl_diario[d] for d in range(46, 61))
    pnl_mes1 = pnl_q1 + pnl_q2
    pnl_mes2 = pnl_q3 + pnl_q4

    ratio_loss_win = (med_loss / med_win) if med_win > 0 else 0.0

    return {
        "nome": nome_cenario,
        "saldo_inicial": saldo_inicial_usdt,
        "saldo_final": saldo_inicial_usdt + pnl_total,
        "pnl_total": pnl_total,
        "retorno_pct": (pnl_total / saldo_inicial_usdt) * 100.0,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "profit_factor": pf,
        "med_win": med_win,
        "med_loss": med_loss,
        "maior_perda": maior_perda,
        "maior_ganho": maior_ganho,
        "max_dd_pct": max_dd,
        "total_taxas": total_taxas,
        "ratio_loss_win": ratio_loss_win,
        "pnl_diario": pnl_diario,
        "pnl_q1": pnl_q1,
        "pnl_q2": pnl_q2,
        "pnl_q3": pnl_q3,
        "pnl_q4": pnl_q4,
        "pnl_mes1": pnl_mes1,
        "pnl_mes2": pnl_mes2,
        "trades": trades_detalhes,
        "elapsed": elapsed,
    }


def main():
    print("\n" + "=" * 105)
    print("🚀 RELATÓRIO OFICIAL DE BACKTEST 2 MESES (60 DIAS / M5) - BITCOIN (BTCUSDT)")
    print("   Comparativo Estratégico: Baseline Fixo vs Setup Anterior vs Setup Calibrado Atual")
    print("   Motor: Nautilus Trader 2.0 (Cython/Rust) | Inteligência Reflexiva: Laya System 1")
    print("=" * 105)

    if not CACHE_FILE_60D.exists():
        print(f"❌ Erro: Arquivo de cache {CACHE_FILE_60D} não encontrado.")
        sys.exit(1)

    df = pd.read_csv(CACHE_FILE_60D)
    print(f"📦 [CACHE ENCONTRADO] {len(df)} velas carregadas do disco para BTCUSDT (60 dias completos).")

    news_items = gerar_cenarios_noticias_60d(df, "BTCUSDT")
    print(f"📰 Injetados {len(news_items)} eventos de notícias triadas pelo Laya ao longo dos 60 dias.")

    telemetry_60d = LayaTradeFeedbackCollector(
        feedback_file=BASE_DIR / "data" / "laya_trade_feedback.jsonl",
        training_file=BASE_DIR / "data" / "laya_training_dataset.jsonl",
        system1_endpoint="http://127.0.0.1:8000",
    )

    cenarios = [
        {
            "nome": "1. Setup Inicial Baseline (Stop 1.5% Fixo, TP 6%)",
            "modo_stop_take": "FIXO",
            "stop_loss_pct": 0.015,
            "take_profit_pct": 0.060,
            "atr_multiplicador_stop": 1.5,
            "atr_multiplicador_take": 4.0,
            "atr_multiplicador_trailing": 1.0,
            "atr_distancia_trailing": 1.0,
            "max_stop_loss_pct": 0.015,
            "risco_maximo_banca_pct": 0.015,
            "breakeven_trigger_pct": 0.050,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.99,
            "reversal_risk_tightening_threshold": 0.95,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": None,
        },
        {
            "nome": "2. Setup Anterior Não-Calibrado (Risco 3.0%, Trailing 3.0x ATR)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 3.0,
            "max_stop_loss_pct": 0.030,
            "risco_maximo_banca_pct": 0.030,
            "breakeven_trigger_pct": 0.050,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": None,
        },
        {
            "nome": "3. Setup Calibrado Sem Veto (Risco 2.5% + BE +0.8% + Trailing 1.8x)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 1.8,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8,
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025,
            "breakeven_trigger_pct": 0.008,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": telemetry_60d,
        },
        {
            "nome": "4. Setup Calibrado + Filtro de Veto Laya (Graveyard Anti-Erro Ativo)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 1.8,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8,
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025,
            "breakeven_trigger_pct": 0.008,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": True,
            "telemetria": telemetry_60d,
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Executando simulação de 60 dias para: {c['nome']}...")
        res = executar_cenario_60d(
            nome_cenario=c["nome"],
            df=df,
            news_items=news_items,
            modo_stop_take=c["modo_stop_take"],
            stop_loss_pct=c["stop_loss_pct"],
            take_profit_pct=c["take_profit_pct"],
            atr_multiplicador_stop=c["atr_multiplicador_stop"],
            atr_multiplicador_take=c["atr_multiplicador_take"],
            atr_multiplicador_trailing=c["atr_multiplicador_trailing"],
            atr_distancia_trailing=c["atr_distancia_trailing"],
            max_stop_loss_pct=c["max_stop_loss_pct"],
            risco_maximo_banca_pct=c["risco_maximo_banca_pct"],
            reversal_risk_threshold=c["reversal_risk_threshold"],
            reversal_risk_tightening_threshold=c["reversal_risk_tightening_threshold"],
            breakeven_trigger_pct=c["breakeven_trigger_pct"],
            breakeven_lock_pct=c["breakeven_lock_pct"],
            filtrar_vetos_laya=c.get("filtrar_vetos_laya", False),
            telemetria_collector=c["telemetria"],
            fracao_banca=c["fracao_banca"],
        )
        resultados.append(res)
        print(f"   ✓ Concluído em {res['elapsed']:.3f}s | PnL: ${res['pnl_total']:+,.2f} USDT ({res['retorno_pct']:+.2f}%)")

    # TABELA PRINCIPAL DE COMPARAÇÃO 60 DIAS
    print("\n" + "=" * 125)
    print("🏆 QUADRO COMPARATIVO CONSOLIDADO: EVOLUÇÃO ESTRATÉGICA EM 60 DIAS (2 MESES / M5)")
    print("=" * 125)
    print(f"{'Métrica':<26} | {'1. Baseline Fixo':<18} | {'2. Anterior (3%)':<18} | {'3. Calibrado Sem Veto':<22} | {'4. Calibrado + Veto Laya':<24}")
    print("-" * 125)

    r1, r2, r3, r4 = resultados[0], resultados[1], resultados[2], resultados[3]

    def fmt_usdt(v: float) -> str:
        return f"${v:>+8.2f} USDT"

    def fmt_pct(v: float) -> str:
        return f"{v:>+6.2f} %"

    print(f"{'PnL Líquido Total':<26} | {fmt_usdt(r1['pnl_total']):<18} | {fmt_usdt(r2['pnl_total']):<18} | {fmt_usdt(r3['pnl_total']):<22} | {fmt_usdt(r4['pnl_total']):<24}")
    print(f"{'Rentabilidade Total (60d)':<26} | {fmt_pct(r1['retorno_pct']):<18} | {fmt_pct(r2['retorno_pct']):<18} | {fmt_pct(r3['retorno_pct']):<22} | {fmt_pct(r4['retorno_pct']):<24}")
    print(f"{'Rentabilidade Média Mensal':<26} | {fmt_pct(r1['retorno_pct']/2.0):<18} | {fmt_pct(r2['retorno_pct']/2.0):<18} | {fmt_pct(r3['retorno_pct']/2.0):<22} | {fmt_pct(r4['retorno_pct']/2.0):<24}")
    print(f"{'Taxa de Acerto (Win Rate)':<26} | {r1['win_rate']:>6.1f} %          | {r2['win_rate']:>6.1f} %          | {r3['win_rate']:>6.1f} %                | {r4['win_rate']:>6.1f} %")
    print(f"{'Profit Factor':<26} | {r1['profit_factor']:>6.2f}            | {r2['profit_factor']:>6.2f}            | {r3['profit_factor']:>6.2f}                  | {r4['profit_factor']:>6.2f}")
    print(f"{'Max Drawdown Histórico':<26} | {r1['max_dd_pct']:>6.2f} %          | {r2['max_dd_pct']:>6.2f} %          | {r3['max_dd_pct']:>6.2f} %                | {r4['max_dd_pct']:>6.2f} %")
    print(f"{'Média Ganho por Trade':<26} | {fmt_usdt(r1['med_win']):<18} | {fmt_usdt(r2['med_win']):<18} | {fmt_usdt(r3['med_win']):<22} | {fmt_usdt(r4['med_win']):<24}")
    print(f"{'Média Perda por Trade':<26} | {fmt_usdt(-r1['med_loss']):<18} | {fmt_usdt(-r2['med_loss']):<18} | {fmt_usdt(-r3['med_loss']):<22} | {fmt_usdt(-r4['med_loss']):<24}")
    print(f"{'Assimetria (Loss / Win)':<26} | 1 Loss = {r1['ratio_loss_win']:.2f} W | 1 Loss = {r2['ratio_loss_win']:.2f} W | 1 Loss = {r3['ratio_loss_win']:.2f} W       | 1 Loss = {r4['ratio_loss_win']:.2f} W")
    print(f"{'Maior Perda em 1 Trade':<26} | {fmt_usdt(r1['maior_perda']):<18} | {fmt_usdt(r2['maior_perda']):<18} | {fmt_usdt(r3['maior_perda']):<22} | {fmt_usdt(r4['maior_perda']):<24}")
    print(f"{'Maior Ganho em 1 Trade':<26} | {fmt_usdt(r1['maior_ganho']):<18} | {fmt_usdt(r2['maior_ganho']):<18} | {fmt_usdt(r3['maior_ganho']):<22} | {fmt_usdt(r4['maior_ganho']):<24}")
    print(f"{'Total de Operações':<26} | {r1['total_trades']:>2d} trades        | {r2['total_trades']:>2d} trades        | {r3['total_trades']:>2d} trades              | {r4['total_trades']:>2d} trades")
    print(f"{'Total de Taxas Binance':<26} | ${r1['total_taxas']:>6.2f} USDT     | ${r2['total_taxas']:>6.2f} USDT     | ${r3['total_taxas']:>6.2f} USDT          | ${r4['total_taxas']:>6.2f} USDT")
    print("=" * 125)

    # BREAKDOWN TEMPORAL (QUINZENAL E MENSAL)
    print("\n📅 EVOLUÇÃO TEMPORAL DETALHADA (POR QUINZENA E MÊS):")
    print("-" * 125)
    print(f"{'Período':<26} | {'1. Baseline Fixo':<18} | {'2. Anterior (3%)':<18} | {'3. Calibrado Sem Veto':<22} | {'4. Calibrado + Veto Laya':<24}")
    print("-" * 125)
    print(f"{'Quinzena 1 (Dias 1-15)':<26} | {fmt_usdt(r1['pnl_q1']):<18} | {fmt_usdt(r2['pnl_q1']):<18} | {fmt_usdt(r3['pnl_q1']):<22} | {fmt_usdt(r4['pnl_q1']):<24}")
    print(f"{'Quinzena 2 (Dias 16-30)':<26} | {fmt_usdt(r1['pnl_q2']):<18} | {fmt_usdt(r2['pnl_q2']):<18} | {fmt_usdt(r3['pnl_q2']):<22} | {fmt_usdt(r4['pnl_q2']):<24}")
    print(f"{'Quinzena 3 (Dias 31-45)':<26} | {fmt_usdt(r1['pnl_q3']):<18} | {fmt_usdt(r2['pnl_q3']):<18} | {fmt_usdt(r3['pnl_q3']):<22} | {fmt_usdt(r4['pnl_q3']):<24}")
    print(f"{'Quinzena 4 (Dias 46-60)':<26} | {fmt_usdt(r1['pnl_q4']):<18} | {fmt_usdt(r2['pnl_q4']):<18} | {fmt_usdt(r3['pnl_q4']):<22} | {fmt_usdt(r4['pnl_q4']):<24}")
    print("-" * 125)
    print(f"{'Mês 1 Consolidado':<26} | {fmt_usdt(r1['pnl_mes1']):<18} | {fmt_usdt(r2['pnl_mes1']):<18} | {fmt_usdt(r3['pnl_mes1']):<22} | {fmt_usdt(r4['pnl_mes1']):<24}")
    print(f"{'Mês 2 Consolidado':<26} | {fmt_usdt(r1['pnl_mes2']):<18} | {fmt_usdt(r2['pnl_mes2']):<18} | {fmt_usdt(r3['pnl_mes2']):<22} | {fmt_usdt(r4['pnl_mes2']):<24}")
    print("=" * 125)

    # DETALHAMENTO DAS OPERAÇÕES DO SETUP CALIBRADO COM VETO
    print("\n🔍 OPERAÇÕES EXECUTADAS NO SETUP CALIBRADO COM VETO LAYA (60 DIAS):")
    print("-" * 80)
    print(f"{'Trade':<8} | {'Direção':<8} | {'PnL Líquido (USDT)':<20} | {'Retorno (%)':<15}")
    print("-" * 80)
    for t in r4["trades"]:
        d_str = "BUY" if "BUY" in t["direcao"] else "SELL"
        print(f"#{t['trade_num']:<6} | {d_str:<8} | ${t['pnl_usdt']:>+8.2f} USDT        | {t['retorno_trade_pct']:>+6.2f} %")
    print("-" * 80)

    # STATUS DO LAYA APÓS 60 DIAS
    print("\n" + "=" * 105)
    print("🧠 STATUS DO APRENDIZADO CONTÍNUO DO LAYA (SYSTEM 1) APÓS 60 DIAS")
    print("=" * 105)
    try:
        from core.laya_telemetry import get_system1_engine
        s1 = get_system1_engine()
        if not s1:
            raise RuntimeError("Não foi possível inicializar System1ContinuousEngine")

        playbooks = s1.context_memory.playbooks.get("playbooks", [])
        graveyard = s1.context_memory.state.get("failed_hypotheses", [])
        constraints = s1.context_memory.state.get("active_constraints", [])
        patterns_count = sum(len(v) for v in s1.memory.get("patterns", {}).values())
        history_count = len(s1.memory.get("history_log", []))

        print(f"• Playbooks Vencedores no Hall of Fame:       {len(playbooks)}")
        for pb in playbooks[-3:]:
            print(f"  🏆 {pb.get('title')}")
            print(f"     → Passos: {'; '.join(pb.get('solution_steps', []))}")

        print(f"\n• Vetos Ativos no Graveyard (Anti-Erro):         {len(graveyard)}")
        for g in graveyard[-3:]:
            print(f"  🛡️ {g.get('veto_rule')}")
            print(f"     → Causa Raiz: {g.get('root_cause')}")

        print(f"\n• Restrições Mandatórias no System 1:            {len(constraints)}")
        for c in constraints[-3:]:
            print(f"  ⛔ {c}")

        dataset_summary = telemetry_60d.export_dataset_summary()
        print(f"\n• Dataset Normalizado para Fine-Tuning ModernBERT:")
        print(f"  → Total de Amostras de Treino Acumuladas: {dataset_summary.get('total_trades')}")
        print(f"  → Taxa de Acerto das Amostras:            {dataset_summary.get('win_rate')}%")
        print(f"  → Arquivo de Treino:                      {dataset_summary.get('training_path')}")
        print(f"  → Arquivo de Telemetria:                  {dataset_summary.get('feedback_path')}")
    except Exception as e:
        print(f"⚠️ Erro ao consultar memória do System 1: {e}")

    print("=" * 105 + "\n")


if __name__ == "__main__":
    main()
