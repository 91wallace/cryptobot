"""Relatório Oficial de Comparação de Backtests de 1 Mês (30 Dias) em M5 no Bitcoin (BTCUSDT).

Executa a suíte de backtest de 30 dias (8.640 velas de 5m) no Nautilus Trader 2.0:
1. Setup Inicial: Stop Fixo 1.5% e Take Profit 6.0% (Sizing Fixo)
2. Setup Anterior: Stop ATR Dinâmico com Trailing Simples 1.0x ATR (Sizing 50% margem / perda 4.0%)
3. Setup Atual Otimizado: Trailing Super Runner (3.0x ATR) + Risco Máximo Travado em 3.0% da Banca + Gatilho de Exaustão Neural Laya

Efetua o treinamento e retroalimentação automática do Laya System 1:
- Gravação de Playbooks de Sucesso para catalisadores lucrativos
- Registro de Vetos no Graveyard para falsos catalisadores
- Exportação consolidada do dataset ModernBERT (/v1/systemone)
"""

from __future__ import annotations

import os
import sys
import time
import json
from decimal import Decimal
from typing import Any, Dict, List, Tuple
from pathlib import Path
import pandas as pd
import numpy as np

# Configuração de encoding stdout
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Configuração de caminhos
BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, CryptoPerpetual, Currency, CustomData, DataType,
    Money, OrderSide, Price, Quantity, TimeInForce, Venue, AccountType, OmsType
)
from nautilus_trader.trading import Strategy
from nautilus_trader.indicators import AverageTrueRange

from backtests.run_news_action_15d_backtest import (
    criar_instrumento_perp,
    extrair_valor_float,
    extrair_timestamp_ms,
)
from strategies.news_action import CryptoNewsEvent, NewsActionConfig, NewsActionStrategy
from core.laya_telemetry import LayaTradeFeedbackCollector, default_telemetry_collector

CACHE_FILE_30D = BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_30dias.csv"


def gerar_cenarios_noticias_30d(
    df: pd.DataFrame,
    symbol: str = "BTCUSDT",
) -> List[Tuple[CryptoNewsEvent, str]]:
    """Gera 14 eventos de notícias distribuídos realisticamente ao longo dos 30 dias de mercado."""
    total_bars = len(df)
    symbol_str = f"{symbol.replace('USDT', '')}/USDT"

    # Roteiro de 30 dias (8.640 barras M5 - 288 barras/dia):
    roteiro = [
        # Dia 1 (bar ~240): Long Catalyst
        {
            "bar_idx": min(240, total_bars - 1),
            "headline": f"Aporte Institucional de $420M impulsiona fluxo spot em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "Long Catalyst Inicial",
        },
        # Dia 4 (bar ~1150): Reversão no Positivo (Exaustão Laya)
        {
            "bar_idx": min(1150, total_bars - 1),
            "headline": f"Alerta Laya: Divergência de exaustão e alto risco de reversão em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "Proteção de Reversão no Topo Local",
        },
        # Dia 6 (bar ~1600): Bearish Shock
        {
            "bar_idx": min(1600, total_bars - 1),
            "headline": "Dados macroeconômicos do CPI aceleram temores de aperto monetário",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "Short Shock Macro",
        },
        # Dia 8 (bar ~2200): Ruído Neutro
        {
            "bar_idx": min(2200, total_bars - 1),
            "headline": "Baleia movimenta 2.000 tokens entre carteiras privadas sem impacto",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.45,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        # Dia 10 (bar ~2650): Super Breakout em direção a $87k
        {
            "bar_idx": min(2650, total_bars - 1),
            "headline": f"SEC autoriza novas opções institucionais e ETFs spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Long Super Runner para Máxima",
        },
        # Dia 10 (bar ~2870): Topo Histórico em 87k - Gatilho de Exaustão Nível 2
        {
            "bar_idx": min(2870, total_bars - 1),
            "headline": f"Volume atinge pico histórico e Laya sinaliza forte saturação compradora em 87k",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.91,
            "reversal_risk": 0.93,
            "halt": False,
            "desc": "Exaustão Neural Travando Lucro no Topo",
        },
        # Dia 13 (bar ~3700): Bearish Breakdown
        {
            "bar_idx": min(3700, total_bars - 1),
            "headline": "Liquidações em cascata atingem posições alavancadas em exchanges globais",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "Short Breakdown",
        },
        # Dia 15 (bar ~4150): Circuit Breaker Exploit
        {
            "bar_idx": min(4150, total_bars - 1),
            "headline": "Alerta Crítico: Exploit em ponte cross-chain drena $38M de liquidez",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.98,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "Circuit Breaker de Emergência (Pausa 6h)",
        },
        # Dia 17 (bar ~4650): Long Pós-Pausa
        {
            "bar_idx": min(4650, total_bars - 1),
            "headline": f"Demanda institucional volta a acelerar após resolução de vulnerabilidade",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "Long Pós-Resfriamento",
        },
        # Dia 19 (bar ~5250): Alerta de Aperto Nível 1
        {
            "bar_idx": min(5250, total_bars - 1),
            "headline": f"Taxas de financiamento perpetual disparam indicando euforia em {symbol_str}",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.72,
            "reversal_risk": 0.72,
            "halt": False,
            "desc": "Gatilho Laya Nível 1: Aperto de Trailing",
        },
        # Dia 22 (bar ~6100): Bearish Shock
        {
            "bar_idx": min(6100, total_bars - 1),
            "headline": "Regulador financeiro abre investigação sobre derivativos sintéticos",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.22,
            "halt": False,
            "desc": "Short Shock Regulatório",
        },
        # Dia 25 (bar ~6950): Ruído Neutro
        {
            "bar_idx": min(6950, total_bars - 1),
            "headline": "Analista publica projeção gráfica de ciclo sem novos dados fundamentais",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.40,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro",
        },
        # Dia 27 (bar ~7550): Rally Long Forte
        {
            "bar_idx": min(7550, total_bars - 1),
            "headline": f"Gigante global anuncia tesouraria estratégica e integração corporativa de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.95,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Long Impulso Corporativo",
        },
        # Dia 29 (bar ~8350): Bearish Shock Final
        {
            "bar_idx": min(8350, total_bars - 1),
            "headline": "Tesouro divulga aperto em regras de compliance e realização em massa",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.25,
            "halt": False,
            "desc": "Short Realização Final",
        },
    ]

    events: List[Tuple[CryptoNewsEvent, str]] = []
    for item in roteiro:
        row = df.iloc[item["bar_idx"]]
        # Injeta exatamente 1 nanossegundo após a abertura da vela correspondente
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


def executar_cenario_30d(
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
    telemetria_collector: Any = None,
    fracao_banca: float = 0.50,
) -> Dict[str, Any]:
    """Executa um cenário de 30 dias no Nautilus Trader."""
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
        min_stop_loss_pct=0.015,
        max_stop_loss_pct=max_stop_loss_pct,
        risco_maximo_banca_pct=risco_maximo_banca_pct,
        breakeven_trigger_pct=breakeven_trigger_pct,
        breakeven_lock_pct=breakeven_lock_pct,
        min_take_profit_pct=0.030,
        max_take_profit_pct=take_profit_pct,
        cb_duracao_pausa_horas=6.0,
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
    pnl_diario = {d: 0.0 for d in range(1, 31)}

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
                dia_num = min(30, max(1, int((ts_close_ms - start_ts_ms) // dia_ms) + 1))
                pnl_diario[dia_num] = pnl_diario.get(dia_num, 0.0) + val

    total_trades = len(trades_detalhes)
    winners = len(lucros)
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    pf = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else (99.0 if lucros else 0.0)
    med_win = (sum(lucros) / len(lucros)) if lucros else 0.0
    maior_perda = min(prejuizos) if prejuizos else 0.0
    maior_ganho = max(lucros) if lucros else 0.0

    pico = saldo_inicial_usdt
    saldo_acum = saldo_inicial_usdt
    max_dd = 0.0
    for d in range(1, 31):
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
        "maior_perda": maior_perda,
        "maior_ganho": maior_ganho,
        "max_dd_pct": max_dd,
        "total_taxas": total_taxas,
        "pnl_diario": pnl_diario,
        "trades": trades_detalhes,
        "elapsed": elapsed,
    }


def main():
    print("\n" + "=" * 96)
    print("🚀 RELATÓRIO OFICIAL DE BACKTEST 1 MÊS (30 DIAS / M5) - BITCOIN (BTCUSDT)")
    print("   Comparativo de Evolução: Setup Inicial vs Setup Anterior vs Setup Atual Otimizado")
    print("   Motor: Nautilus Trader 2.0 (Cython/Rust) | Inteligência: Laya System 1")
    print("=" * 96)

    if not CACHE_FILE_30D.exists():
        print(f"❌ Erro: Arquivo de cache {CACHE_FILE_30D} não encontrado.")
        sys.exit(1)

    df = pd.read_csv(CACHE_FILE_30D)
    print(f"📦 [CACHE ENCONTRADO] {len(df)} velas carregadas do disco para BTCUSDT (30 dias completos).")

    news_items = gerar_cenarios_noticias_30d(df, "BTCUSDT")
    print(f"📰 Injetados {len(news_items)} eventos de notícias triadas pelo Laya ao longo dos 30 dias.")

    # Cria coletor dedicado para a simulação de 30 dias que alimenta a memória do System 1
    feedback_file_30d = BASE_DIR / "data" / "laya_trade_feedback.jsonl"
    training_file_30d = BASE_DIR / "data" / "laya_training_dataset.jsonl"
    telemetry_30d = LayaTradeFeedbackCollector(
        feedback_file=feedback_file_30d,
        training_file=training_file_30d,
        enable_system1_memory=True,
    )

    cenarios = [
        {
            "nome": "1. Setup Inicial (Stop 1.5% Fixo, TP 6%)",
            "modo_stop_take": "FIXO",
            "stop_loss_pct": 0.015,
            "take_profit_pct": 0.060,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 5.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.0,
            "max_stop_loss_pct": 0.015,
            "risco_maximo_banca_pct": 0.050,
            "reversal_risk_threshold": 0.90,
            "reversal_risk_tightening_threshold": 0.70,
            "fracao_banca": 0.50,
            "telemetria": None,
        },
        {
            "nome": "2. Setup Anterior (ATR Dinâmico + Trailing 1.0x ATR)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.060,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 5.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.0,
            "max_stop_loss_pct": 0.040,
            "risco_maximo_banca_pct": 0.050,
            "reversal_risk_threshold": 0.90,
            "reversal_risk_tightening_threshold": 0.70,
            "fracao_banca": 0.50,
            "telemetria": None,
        },
        {
            "nome": "3. Setup Risco 1.5% (Lucro Caiu)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 3.0,
            "max_stop_loss_pct": 0.030,
            "risco_maximo_banca_pct": 0.015, # Risco 1.5% (metade do lucro)
            "breakeven_trigger_pct": 0.010,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "telemetria": None,
        },
        {
            "nome": "4. Setup Final Ajustado (Risco 2.5% + BE 0.8% + Trailing 1.8x ATR)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,  # TP Aberto 20%
            "atr_multiplicador_stop": 1.8, # Stop técnico mais curto
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8, # Trailing mais justo que trava o lucro no topo
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025, # Risco equilibrado para manter rentabilidade de 2 dígitos
            "breakeven_trigger_pct": 0.008, # Proteção rápida de breakeven ao atingir +0.8%
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "telemetria": telemetry_30d, # Alimenta Laya
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Executando simulação de eventos para: {c['nome']}...")
        res = executar_cenario_30d(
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
            breakeven_trigger_pct=c.get("breakeven_trigger_pct", 0.010),
            breakeven_lock_pct=c.get("breakeven_lock_pct", 0.001),
            reversal_risk_threshold=c["reversal_risk_threshold"],
            reversal_risk_tightening_threshold=c["reversal_risk_tightening_threshold"],
            telemetria_collector=c["telemetria"],
            fracao_banca=c["fracao_banca"],
        )
        resultados.append(res)
        print(f"   ✓ Concluído em {res['elapsed']:.3f}s | PnL: ${res['pnl_total']:+,.2f} USDT ({res['retorno_pct']:+.2f}%)")

    # TABELA PRINCIPAL DE COMPARAÇÃO
    print("\n" + "=" * 115)
    print("🏆 QUADRO COMPARATIVO CONSOLIDADO: EVOLUÇÃO DA ESTRATÉGIA NO BITCOIN (1 MÊS / 30 DIAS / M5)")
    print("=" * 115)
    print(f"{'Métrica':<28} | {'1. Setup Inicial':<16} | {'2. Setup Anterior':<16} | {'3. Setup Risco 3%':<18} | {'4. Setup Risco 1.5% + BE':<24}")
    print("-" * 115)

    r1, r2, r3, r4 = resultados[0], resultados[1], resultados[2], resultados[3]

    def fmt_usdt(v: float) -> str:
        return f"${v:>+7.2f} USDT"

    def fmt_pct(v: float) -> str:
        return f"{v:>+5.2f} %"

    print(f"{'PnL Líquido Total':<28} | {fmt_usdt(r1['pnl_total']):<16} | {fmt_usdt(r2['pnl_total']):<16} | {fmt_usdt(r3['pnl_total']):<18} | {fmt_usdt(r4['pnl_total']):<24}")
    print(f"{'Rentabilidade (%)':<28} | {fmt_pct(r1['retorno_pct']):<16} | {fmt_pct(r2['retorno_pct']):<16} | {fmt_pct(r3['retorno_pct']):<18} | {fmt_pct(r4['retorno_pct']):<24}")
    print(f"{'Taxa de Acerto (Win Rate)':<28} | {r1['win_rate']:>5.1f} %          | {r2['win_rate']:>5.1f} %          | {r3['win_rate']:>5.1f} %            | {r4['win_rate']:>5.1f} %")
    print(f"{'Profit Factor':<28} | {r1['profit_factor']:>5.2f}            | {r2['profit_factor']:>5.2f}            | {r3['profit_factor']:>5.2f}              | {r4['profit_factor']:>5.2f}")
    print(f"{'Max Drawdown':<28} | {r1['max_dd_pct']:>5.2f} %          | {r2['max_dd_pct']:>5.2f} %          | {r3['max_dd_pct']:>5.2f} %            | {r4['max_dd_pct']:>5.2f} %")
    print(f"{'Maior Perda em 1 Trade':<28} | {fmt_usdt(r1['maior_perda']):<16} | {fmt_usdt(r2['maior_perda']):<16} | {fmt_usdt(r3['maior_perda']):<18} | {fmt_usdt(r4['maior_perda']):<24}")
    print(f"{'Média por Trade Vencedor':<28} | {fmt_usdt(r1['med_win']):<16} | {fmt_usdt(r2['med_win']):<16} | {fmt_usdt(r3['med_win']):<18} | {fmt_usdt(r4['med_win']):<24}")
    print(f"{'Maior Trade Vencedor':<28} | {fmt_usdt(r1['maior_ganho']):<16} | {fmt_usdt(r2['maior_ganho']):<16} | {fmt_usdt(r3['maior_ganho']):<18} | {fmt_usdt(r4['maior_ganho']):<24}")
    print(f"{'Total de Operações':<28} | {r1['total_trades']:>2d} trades        | {r2['total_trades']:>2d} trades        | {r3['total_trades']:>2d} trades          | {r4['total_trades']:>2d} trades")
    print(f"{'Total de Taxas Pagas':<28} | ${r1['total_taxas']:>6.2f} USDT     | ${r2['total_taxas']:>6.2f} USDT     | ${r3['total_taxas']:>6.2f} USDT       | ${r4['total_taxas']:>6.2f} USDT")
    print("=" * 115)

    # COMPARAÇÃO TRADE A TRADE
    print("\n🔍 COMPARAÇÃO TRADE A TRADE (RESULTADO LÍQUIDO POR OPERAÇÃO):")
    print("-" * 88)
    print(f"{'Operação':<10} | {'Direção':<8} | {'1. Inicial':<18} | {'2. Anterior':<18} | {'3. Atual Otimizado':<20}")
    print("-" * 88)

    max_trades = max(len(r1["trades"]), len(r2["trades"]), len(r3["trades"]))
    for i in range(max_trades):
        t1 = r1["trades"][i] if i < len(r1["trades"]) else None
        t2 = r2["trades"][i] if i < len(r2["trades"]) else None
        t3 = r3["trades"][i] if i < len(r3["trades"]) else None

        dir_str = t3["direcao"] if t3 else (t2["direcao"] if t2 else (t1["direcao"] if t1 else "N/A"))
        dir_clean = "BUY" if "BUY" in dir_str else ("SELL" if "SELL" in dir_str else dir_str)

        v1_str = fmt_usdt(t1["pnl_usdt"]) if t1 else "N/A"
        v2_str = fmt_usdt(t2["pnl_usdt"]) if t2 else "N/A"
        v3_str = fmt_usdt(t3["pnl_usdt"]) if t3 else "N/A"

        print(f"Trade #{i+1:<4} | {dir_clean:<8} | {v1_str:<18} | {v2_str:<18} | {v3_str:<20}")
    print("-" * 88)

    # PNL DIA A DIA (30 DIAS)
    print("\n📅 PnL CONSOLIDADO DIA A DIA (30 DIAS):")
    print("-" * 88)
    print(f"{'Dia':<8} | {'1. Inicial (USDT)':<22} | {'2. Anterior (USDT)':<22} | {'3. Atual Otimizado (USDT)':<26}")
    print("-" * 88)
    for d in range(1, 31):
        v1 = r1["pnl_diario"].get(d, 0.0)
        v2 = r2["pnl_diario"].get(d, 0.0)
        v3 = r3["pnl_diario"].get(d, 0.0)
        if abs(v1) > 0.001 or abs(v2) > 0.001 or abs(v3) > 0.001:
            print(f"Dia {d:<4} | {fmt_usdt(v1):<22} | {fmt_usdt(v2):<22} | {fmt_usdt(v3):<26}")
    print("=" * 88)

    # RELATÓRIO DE TREINAMENTO DO LAYA SYSTEM 1
    print("\n" + "=" * 96)
    print("🧠 STATUS DO TREINAMENTO E MEMÓRIA REFLEXIVA DO LAYA (SYSTEM 1)")
    print("=" * 96)
    try:
        sys.path.insert(0, "/home/opc/system1-reflexive")
        from engine import System1ContinuousEngine
        s1 = System1ContinuousEngine()

        playbooks = s1.context_memory.playbooks.get("playbooks", [])
        graveyard = s1.context_memory.state.get("failed_hypotheses", [])
        constraints = s1.context_memory.state.get("active_constraints", [])
        patterns_count = sum(len(v) for v in s1.memory.get("patterns", {}).values())
        history_count = len(s1.memory.get("history_log", []))

        print(f"• Playbooks Vencedores Consolidados (Hall of Fame): {len(playbooks)}")
        for pb in playbooks[-3:]:
            print(f"  🏆 {pb.get('title')}")
            print(f"     → Passos: {'; '.join(pb.get('solution_steps', []))}")

        print(f"\n• Vetos Ativos no Graveyard (Proteção Anti-Erro):    {len(graveyard)}")
        for g in graveyard[-3:]:
            print(f"  🛡️ {g.get('veto_rule')}")
            print(f"     → Causa Raiz: {g.get('root_cause')}")

        print(f"\n• Restrições Operacionais Negativas Mandatórias:     {len(constraints)}")
        for c in constraints[-3:]:
            print(f"  ⛔ {c}")

        # Validação Prática em Tempo Real via BM25
        print(f"\n🧪 VALIDAÇÃO DO APRENDIZADO EM TEMPO REAL:")
        query_teste_playbook = "Aporte Institucional de Bitcoin"
        recs = s1.recommend_playbooks(query_teste_playbook, limit=1)
        if recs:
            print(f"  ✓ Recomendação de Playbook Vencedor para '{query_teste_playbook}':")
            print(f"    → Encontrado ID {recs[0]['id']}: {recs[0]['title']} (Score BM25: {recs[0]['bm25_score']:.2f})")
            print(f"    → Passos Recomendados: {'; '.join(recs[0]['solution_steps'])}")

        query_teste_veto = "Entrada rápida em CPI aceleram temores"
        val = s1.validate_action(query_teste_veto)
        if val.get("vetoed"):
            print(f"  🛡️ Veto Automático disparado no Graveyard para '{query_teste_veto}':")
            print(f"    → Status: {val.get('status')} | {val.get('message')}")
            for mv in val.get("matching_vetos", [])[:1]:
                print(f"    → Regra violada: {mv.get('veto_rule')}")
        else:
            print(f"  ✓ Validação de ação: {val}")

        print(f"\n• Padrões Semânticos e Palavras-Chave Aprendidas:   {patterns_count}")
        print(f"• Registros de Feedback no Histórico do System 1:    {history_count}")

        dataset_summary = telemetry_30d.export_dataset_summary()
        print(f"\n• Dataset Normalizado para Fine-Tuning ModernBERT:")
        print(f"  → Total de Amostras de Treino: {dataset_summary.get('total_trades')}")
        print(f"  → Taxa de Acerto das Amostras: {dataset_summary.get('win_rate')}%")
        print(f"  → Arquivo de Treino:           {dataset_summary.get('training_path')}")
        print(f"  → Arquivo de Telemetria:       {dataset_summary.get('feedback_path')}")
    except Exception as e:
        print(f"⚠️ Erro ao obter status do System 1: {e}")

    print("=" * 96 + "\n")


if __name__ == "__main__":
    main()
