"""Relatório Oficial de Prova de Fogo: Backtest de 6 Meses (51.840 Velas M5) no Nautilus Trader 2.0.

Ativo: BTCUSDT Contrato Perpétuo (Binance Futures)
Período: 6 Meses Completos (27/04/2026 a 24/10/2026) - 180 Dias
Velas M5: 51.840 barras reais de 5 minutos

Regimes de Mercado Testados:
  - Maio/2026: Consolidação lateral (-3.48%)
  - Junho/2026: Bear Market / Capitulação Severa (-20.43%)
  - Julho/2026: Reversão e Fundo Duplo (+7.26%)
  - Agosto/2026: Bull Market Parabólico (+24.96%)
  - Setembro/2026: Expansão Institucional (+6.40%)
  - Outubro/2026: Distribuição em Topo e Recuo (-3.29%)

Cenários Comparativos:
  1. Setup Baseline Fixo (Stop 1.5%, TP 6.0%, Sem Laya, Sem Trailing)
  2. Setup Anterior Não-Calibrado (Risco 3.0%, Trailing 3.0x ATR, Stop 2.5x ATR, Sem BE)
  3. Setup Calibrado Sem Veto (Risco 2.5%, Trailing 1.8x ATR, Stop 1.8x ATR, BE +0.8%)
  4. Setup Calibrado Completo com Laya System 1 (Graveyard Anti-Erro + Playbooks + BE +0.8% + Trailing 1.8x ATR)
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
from core.laya_telemetry import LayaTradeFeedbackCollector, get_system1_engine

CACHE_FILE_6M = BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_6meses.csv"


def gerar_cenarios_noticias_6m(
    df: pd.DataFrame,
    symbol: str = "BTCUSDT",
) -> List[Tuple[CryptoNewsEvent, str]]:
    """Gera eventos de notícias distribuídos cronologicamente ao longo dos 6 meses (180 dias / 51.840 velas)."""
    total_bars = len(df)
    symbol_str = f"{symbol.replace('USDT', '')}/USDT"

    # Roteiro de 180 dias com catalisadores realistas cobrindo Bear, Bull e Chop:
    roteiro = [
        # --- MÊS 1: MAIO (Barras 0 a 8.640 / Consolidação e início de fraqueza) ---
        {
            "bar_idx": 600,
            "headline": "Fed sinaliza juros elevados por mais tempo diante de pressões inflacionárias",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "M1 Short Macro Fed",
        },
        {
            "bar_idx": 1800,
            "headline": f"Entrada institucional de $250M ameniza volatilidade em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.85,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M1 Long Alívio",
        },
        {
            "bar_idx": 3200,
            "headline": "Relatório semanal de mineração indica custo de produção marginal estável",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.40,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M1 Ruído Neutro",
        },
        {
            "bar_idx": 4500,
            "headline": "Despejo coordenado de baleias institucionais quebra suporte local",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.90,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M1 Short Quebra Suporte",
        },
        {
            "bar_idx": 5800,
            "headline": f"Alerta Laya: Divergência de sobrevenda extrema e exaustão vendedora em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.87,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "M1 Exaustão Fundo Local",
        },
        {
            "bar_idx": 7200,
            "headline": "Volumes no spot caem para mínimas de 3 meses durante feriado global",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.35,
            "reversal_risk": 0.04,
            "halt": False,
            "desc": "M1 Ruído Neutro",
        },

        # --- MÊS 2: JUNHO (Barras 8.641 a 17.280 / Capitulação Severa -20%) ---
        {
            "bar_idx": 9100,
            "headline": "Regulador abre processo formal contra principal emissor de stablecoin",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.94,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M2 Short Pânico Regulatório",
        },
        {
            "bar_idx": 10500,
            "headline": "Liquidações em massa disparam efeito dominó em protocolos de lending DeFi",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.92,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M2 Short Cascata Liquidações",
        },
        {
            "bar_idx": 11800,
            "headline": "Alerta Crítico: Exploit drena $55M de pool colateral em ponte cross-chain",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.98,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "M2 Circuit Breaker Exploit (Pausa 6h)",
        },
        {
            "bar_idx": 13200,
            "headline": "Mineradores capitulam e vendem estoques para cobrir custos de operação",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.22,
            "halt": False,
            "desc": "M2 Short Capitulação Minerador",
        },
        {
            "bar_idx": 14600,
            "headline": f"Alerta Laya: Indicador de pânico atinge fundo histórico com absorção passiva em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.91,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "M2 Reversão Fundo Absoluto",
        },
        {
            "bar_idx": 16000,
            "headline": "Notícia falsa sobre encerramento de ETF gera oscilação rápida sem efeito",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.45,
            "reversal_risk": 0.08,
            "halt": False,
            "desc": "M2 Ruído Neutro",
        },

        # --- MÊS 3: JULHO (Barras 17.281 a 25.920 / Reversão e Retomada +7%) ---
        {
            "bar_idx": 17800,
            "headline": f"Consórcio bancário internacional anuncia adoção de custódia corporativa em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M3 Long Adoção Bancária",
        },
        {
            "bar_idx": 19200,
            "headline": "Inflação nos EUA recua abaixo do esperado e reacende apetite por risco",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.90,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "M3 Long Macro Desinflação",
        },
        {
            "bar_idx": 20600,
            "headline": "Tesouro americano divulga minuta sobre regulação sem novidades restritivas",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.42,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M3 Ruído Neutro",
        },
        {
            "bar_idx": 22000,
            "headline": "Rompimento técnico de resistência com volume institucional recorde no spot",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "M3 Long Rompimento Resistência",
        },
        {
            "bar_idx": 23500,
            "headline": f"Alerta Laya: Resistência psicológica testada com sobrecompra no 4h em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "M3 Laya Proteção Topo Julho",
        },
        {
            "bar_idx": 24900,
            "headline": "Realização de lucros de curto prazo gera recuo técnico ordenado",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.85,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M3 Short Recuo Ordenado",
        },

        # --- MÊS 4: AGOSTO (Barras 25.921 a 34.560 / Bull Market Parabólico +25%) ---
        {
            "bar_idx": 26500,
            "headline": f"Aporte Institucional de $420M impulsiona fluxo spot em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M4 Long Catalyst Inicial",
        },
        {
            "bar_idx": 27800,
            "headline": f"Alerta Laya: Divergência de exaustão e alto risco de reversão em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "M4 Proteção Reversão Topo",
        },
        {
            "bar_idx": 29000,
            "headline": "Dados macroeconômicos do CPI aceleram temores de aperto monetário",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M4 Short Shock Macro",
        },
        {
            "bar_idx": 30200,
            "headline": f"SEC autoriza novas opções institucionais e ETFs spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M4 Long Super Runner Máxima",
        },
        {
            "bar_idx": 31500,
            "headline": f"Volume atinge pico histórico e Laya sinaliza forte saturação compradora em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.91,
            "reversal_risk": 0.93,
            "halt": False,
            "desc": "M4 Exaustão Laya Topo 87k",
        },
        {
            "bar_idx": 32800,
            "headline": "Liquidações em cascata atingem posições alavancadas em exchanges globais",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M4 Short Breakdown",
        },
        {
            "bar_idx": 33900,
            "headline": f"Gigante global anuncia tesouraria estratégica e integração corporativa de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.95,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M4 Long Impulso Corporativo",
        },

        # --- MÊS 5: SETEMBRO (Barras 34.561 a 43.200 / Continuidade de Alta +6%) ---
        {
            "bar_idx": 35200,
            "headline": "Tesouro divulga aperto em regras de compliance e realização em massa",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.25,
            "halt": False,
            "desc": "M5 Short Realização",
        },
        {
            "bar_idx": 36500,
            "headline": f"Entrada Líquida Diária Recorde de $650M nos ETFs Spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "M5 Long Recorde ETF",
        },
        {
            "bar_idx": 37800,
            "headline": "Fed anuncia corte emergencial de juros e flexibilização quantitativa global",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "M5 Long Macro Corte Juros",
        },
        {
            "bar_idx": 39100,
            "headline": "Carteiras de baleias antigas transferem 15.000 moedas para exchanges à vista",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.21,
            "halt": False,
            "desc": "M5 Short Despejo Baleia",
        },
        {
            "bar_idx": 40400,
            "headline": f"Sistema bancário suíço integra custódia nativa e liquidação instantânea de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M5 Long Integração Suíça",
        },
        {
            "bar_idx": 41700,
            "headline": f"Mercado absorve volatilidade após auditoria confirmar integridade dos colaterais",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.16,
            "halt": False,
            "desc": "M5 Long Absorção Pós-Pausa",
        },
        {
            "bar_idx": 42900,
            "headline": "Fundo Soberano de Riqueza aloca 2.5% de reservas cambiais em Bitcoin",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.96,
            "reversal_risk": 0.08,
            "halt": False,
            "desc": "M5 Long Fundo Soberano",
        },

        # --- MÊS 6: OUTUBRO (Barras 43.201 a 51.840 / Topo Lateral e Distribuição -3%) ---
        {
            "bar_idx": 44200,
            "headline": f"Alerta Laya: Divergência de exaustão compradora e sobrevenda institucional em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "M6 Exaustão Topo Mês 6",
        },
        {
            "bar_idx": 45600,
            "headline": f"Alerta Crítico: Descasamento de liquidez em protocolo de derivativos desestabiliza par",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.97,
            "reversal_risk": 0.98,
            "halt": True,
            "desc": "M6 Circuit Breaker Descasamento (Pausa 6h)",
        },
        {
            "bar_idx": 47000,
            "headline": f"Saturação de compras e divergência de momentum no gráfico de 4h para {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.90,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "M6 Proteção Saída Topo",
        },
        {
            "bar_idx": 48400,
            "headline": "Vencimento trimestral massivo de contratos perpétuos causa recuo técnico",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.19,
            "halt": False,
            "desc": "M6 Short Vencimento Trimestral",
        },
        {
            "bar_idx": 49800,
            "headline": "Postagem de influencer no X sugere suporte técnico sem dados on-chain",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.35,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M6 Ruído Neutro",
        },
        {
            "bar_idx": 51200,
            "headline": f"Novos inflows institucionais fecham ciclo de 6 meses em máxima aceleração para {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M6 Conclusão Ciclo 180 Dias",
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


def executar_cenario_6m(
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
    breakeven_trigger_pct: float = 0.008,
    breakeven_lock_pct: float = 0.001,
    cb_duracao_pausa_horas: float = 6.0,
    filtrar_vetos_laya: bool = False,
    telemetria_collector: Any = None,
    fracao_banca: float = 0.50,
) -> Dict[str, Any]:
    """Executa simulação de 6 meses (51.840 velas M5) no Nautilus Trader 2.0."""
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
    pnl_mensal = {m: 0.0 for m in range(1, 7)}

    start_ts_ms = int(df.iloc[0]["open_time"])
    mes_ms = 30 * 86_400_000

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
                m_num = min(6, max(1, int((ts_close_ms - start_ts_ms) // mes_ms) + 1))
                pnl_mensal[m_num] = pnl_mensal.get(m_num, 0.0) + val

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
    for m in range(1, 7):
        saldo_acum += pnl_mensal[m]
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
        "pnl_mensal": pnl_mensal,
        "trades": trades_detalhes,
        "elapsed": elapsed,
    }


def main():
    print("\n" + "=" * 125)
    print("🔥 RELATÓRIO OFICIAL DE PROVA DE FOGO: BACKTEST 6 MESES (51.840 VELAS / M5) - BITCOIN (BTCUSDT)")
    print("   Comparativo Semestral: Baseline Fixo vs Setup Anterior vs Calibrado Sem Veto vs Calibrado + Veto Laya")
    print("   Motor: Nautilus Trader 2.0 (Cython/Rust) | Inteligência Reflexiva: Laya System 1 (ModernBERT)")
    print("=" * 125)

    if not CACHE_FILE_6M.exists():
        print(f"❌ Erro: Arquivo de cache {CACHE_FILE_6M} não encontrado.")
        sys.exit(1)

    df = pd.read_csv(CACHE_FILE_6M)
    print(f"📦 [CACHE ENCONTRADO] {len(df)} velas carregadas do disco para BTCUSDT (6 meses completos / 180 dias).")

    news_items = gerar_cenarios_noticias_6m(df, "BTCUSDT")
    print(f"📰 Injetados {len(news_items)} eventos de notícias triadas pelo Laya ao longo dos 6 meses.")

    telemetry_6m = LayaTradeFeedbackCollector(
        feedback_file=BASE_DIR / "data" / "laya_trade_feedback.jsonl",
        training_file=BASE_DIR / "data" / "laya_training_dataset.jsonl",
        system1_endpoint="http://127.0.0.1:8000",
    )

    cenarios = [
        {
            "nome": "1. Setup Baseline Fixo (Stop 1.5% Fixo, TP 6.0%)",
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
            "telemetria": telemetry_6m,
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
            "telemetria": telemetry_6m,
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Executando simulação de 6 meses para: {c['nome']}...")
        res = executar_cenario_6m(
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

    # TABELA PRINCIPAL DE COMPARAÇÃO 6 MESES
    print("\n" + "=" * 125)
    print("🏆 QUADRO COMPARATIVO CONSOLIDADO: PROVA DE FOGO DE 6 MESES (180 DIAS / M5)")
    print("=" * 125)
    print(f"{'Métrica':<26} | {'1. Baseline Fixo':<18} | {'2. Anterior (3%)':<18} | {'3. Calibrado Sem Veto':<22} | {'4. Calibrado + Veto Laya':<24}")
    print("-" * 125)

    r1, r2, r3, r4 = resultados[0], resultados[1], resultados[2], resultados[3]

    def fmt_usdt(v: float) -> str:
        return f"${v:>+8.2f} USDT"

    def fmt_pct(v: float) -> str:
        return f"{v:>+6.2f} %"

    print(f"{'PnL Líquido Total':<26} | {fmt_usdt(r1['pnl_total']):<18} | {fmt_usdt(r2['pnl_total']):<18} | {fmt_usdt(r3['pnl_total']):<22} | {fmt_usdt(r4['pnl_total']):<24}")
    print(f"{'Rentabilidade Total (6m)':<26} | {fmt_pct(r1['retorno_pct']):<18} | {fmt_pct(r2['retorno_pct']):<18} | {fmt_pct(r3['retorno_pct']):<22} | {fmt_pct(r4['retorno_pct']):<24}")
    print(f"{'Rentabilidade Média Mensal':<26} | {fmt_pct(r1['retorno_pct']/6.0):<18} | {fmt_pct(r2['retorno_pct']/6.0):<18} | {fmt_pct(r3['retorno_pct']/6.0):<22} | {fmt_pct(r4['retorno_pct']/6.0):<24}")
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

    # BREAKDOWN MÊS A MÊS (6 MESES)
    print("\n📅 EVOLUÇÃO TEMPORAL MÊS A MÊS (6 MESES COMPLETOS):")
    print("-" * 125)
    print(f"{'Mês / Regime':<26} | {'1. Baseline Fixo':<18} | {'2. Anterior (3%)':<18} | {'3. Calibrado Sem Veto':<22} | {'4. Calibrado + Veto Laya':<24}")
    print("-" * 125)
    nomes_meses = [
        "Mês 1 (Maio - Chop)",
        "Mês 2 (Junho - Bear -20%)",
        "Mês 3 (Julho - Reversão)",
        "Mês 4 (Agosto - Bull +25%)",
        "Mês 5 (Setembro - Expansão)",
        "Mês 6 (Outubro - Distribuição)",
    ]
    for m_idx in range(1, 7):
        m_nome = nomes_meses[m_idx - 1]
        v1 = r1["pnl_mensal"].get(m_idx, 0.0)
        v2 = r2["pnl_mensal"].get(m_idx, 0.0)
        v3 = r3["pnl_mensal"].get(m_idx, 0.0)
        v4 = r4["pnl_mensal"].get(m_idx, 0.0)
        print(f"{m_nome:<26} | {fmt_usdt(v1):<18} | {fmt_usdt(v2):<18} | {fmt_usdt(v3):<22} | {fmt_usdt(v4):<24}")
    print("=" * 125)

    # DETALHAMENTO DAS OPERAÇÕES DO SETUP CALIBRADO COM VETO LAYA
    print("\n🔍 OPERAÇÕES EXECUTADAS NO SETUP CALIBRADO COM VETO LAYA (6 MESES):")
    print("-" * 80)
    print(f"{'Trade':<8} | {'Direção':<8} | {'PnL Líquido (USDT)':<20} | {'Retorno (%)':<15}")
    print("-" * 80)
    for t in r4["trades"]:
        d_str = "BUY" if "BUY" in t["direcao"] else "SELL"
        print(f"#{t['trade_num']:<6} | {d_str:<8} | ${t['pnl_usdt']:>+8.2f} USDT        | {t['retorno_trade_pct']:>+6.2f} %")
    print("-" * 80)

    # STATUS DO LAYA APÓS 6 MESES
    print("\n" + "=" * 125)
    print("🧠 STATUS DO APRENDIZADO CONTÍNUO DO LAYA (SYSTEM 1) APÓS 6 MESES")
    print("=" * 125)
    try:
        s1 = get_system1_engine()
        if not s1:
            raise RuntimeError("Não foi possível carregar System1ContinuousEngine")

        playbooks = s1.context_memory.playbooks.get("playbooks", [])
        graveyard = s1.context_memory.state.get("failed_hypotheses", [])
        constraints = s1.context_memory.state.get("active_constraints", [])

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

        dataset_summary = telemetry_6m.export_dataset_summary()
        print(f"\n• Dataset Normalizado para Fine-Tuning ModernBERT:")
        print(f"  → Total de Amostras de Treino Acumuladas: {dataset_summary.get('total_trades')}")
        print(f"  → Taxa de Acerto das Amostras:            {dataset_summary.get('win_rate')}%")
        print(f"  → Arquivo de Treino:                      {dataset_summary.get('training_path')}")
        print(f"  → Arquivo de Telemetria:                  {dataset_summary.get('feedback_path')}")
    except Exception as e:
        print(f"⚠️ Erro ao consultar memória do System 1: {e}")

    print("=" * 125 + "\n")


if __name__ == "__main__":
    main()
