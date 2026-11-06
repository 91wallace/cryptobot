"""Execução de Backtest de Alta Fidelidade no Nautilus Trader para a Estratégia 'News Action'.

Período: 15 Dias Completos (4.320 velas de 5 minutos por par)
Ativos:
  - BTCUSDT (Major / Âncora do Mercado)
  - SOLUSDT (Alta Volatilidade / Catalyst Driven)

Setup e Regras Operacionais:
  - Capital Inicial: $1.000,00 USDT
  - Alavancagem: 5x (Margem Cruzada / Netting)
  - Taxas Reais Binance Futures: 0.02% Maker / 0.04% Taker
  - Triagem Neural Laya System 1:
      * Operação Ativa: BUY em BULLISH_CATALYST | SELL em BEARISH_SHOCK (Confiança >= 75%)
      * Proteção no Positivo: Encerramento imediato a mercado se PnL > 0 e Risco de Reversão >= 0.90
      * Circuit Breaker de Emergência: Liquidação imediata e pausa de 6h em Exploits/Hacks
      * Rejeição de Ruído: Descarte automático de notícias NEUTRAL_NOISE
"""
from __future__ import annotations

import os
import sys
import json
import time
import urllib.request
from decimal import Decimal
from typing import Any, Dict, List, Tuple
import pandas as pd
import numpy as np

# Configuração de encoding stdout
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Imports Nautilus Trader 2.0
from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar,
    BarType,
    CryptoPerpetual,
    Currency,
    CustomData,
    DataType,
    InstrumentId,
    Money,
    OrderSide,
    Price,
    Quantity,
    Symbol,
    TimeInForce,
    Venue,
    AccountType,
    OmsType,
)

# Import da Estratégia e Evento
from strategies.news_action import (
    CryptoNewsEvent,
    NewsActionConfig,
    NewsActionStrategy,
)

CACHE_DIR = "/home/opc/cryptobot/data/backtest_cache"
os.makedirs(CACHE_DIR, exist_ok=True)


# ============================================================================== #
# 1. Coleta e Cache de Dados Históricos da Binance Futures (5m, 15 Dias)
# ============================================================================== #
def fetch_binance_futures_5m_15dias(symbol: str, target_candles: int = 4320) -> pd.DataFrame:
    """Busca 4.320 velas de 5m (15 dias) paginadas na Binance Futures API."""
    cache_file = os.path.join(CACHE_DIR, f"{symbol}_5m_15dias.csv")
    if os.path.exists(cache_file):
        try:
            df_cache = pd.read_csv(cache_file)
            if len(df_cache) >= target_candles:
                print(f"📦 [CACHE ENCONTRADO] {len(df_cache)} velas carregadas do disco para {symbol}.")
                return df_cache.tail(target_candles).reset_index(drop=True)
        except Exception as e:
            print(f"⚠️ Erro ao ler cache: {e}. Baixando novamente...")

    print(f"📥 Coletando {target_candles} velas de 5m da Binance Futures para {symbol}...")
    all_raw: List[List[Any]] = []
    end_time: int | None = None

    while len(all_raw) < target_candles:
        needed = min(1500, target_candles - len(all_raw))
        url = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&limit={needed}"
        if end_time is not None:
            url += f"&endTime={end_time}"

        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode())

        if not data:
            break

        all_raw = data + all_raw
        first_open_time = data[0][0]
        end_time = first_open_time - 1

        if len(data) < needed:
            break

        time.sleep(0.08)

    # Limpeza e remoção de duplicatas
    unique_map = {item[0]: item for item in all_raw}
    sorted_items = [unique_map[k] for k in sorted(unique_map.keys())]
    if len(sorted_items) > target_candles:
        sorted_items = sorted_items[-target_candles:]

    df = pd.DataFrame(
        sorted_items,
        columns=[
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "quote_volume", "count", "taker_buy_volume",
            "taker_buy_quote_volume", "ignore",
        ],
    )
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)

    df.to_csv(cache_file, index=False)
    print(f"💾 {len(df)} velas salvas em cache: {cache_file}")
    return df


# ============================================================================== #
# 2. Definição do Instrumento Contrato Perpétuo
# ============================================================================== #
def criar_instrumento_perp(symbol: str, preco_medio: float) -> CryptoPerpetual:
    """Cria a especificação de contrato perpétuo da Binance Futures."""
    simbolo_limpo = symbol.replace("USDT", "")
    base_curr = Currency.from_str(simbolo_limpo)
    quote_curr = Currency.from_str("USDT")

    if preco_medio > 1000:
        price_prec = 2
        size_prec = 3
        p_inc = Price.from_str("0.10")
        s_inc = Quantity.from_str("0.001")
        min_qty = Quantity.from_str("0.001")
    elif preco_medio > 10:
        price_prec = 2
        size_prec = 2
        p_inc = Price.from_str("0.01")
        s_inc = Quantity.from_str("0.01")
        min_qty = Quantity.from_str("0.01")
    else:
        price_prec = 4
        size_prec = 1
        p_inc = Price.from_str("0.0001")
        s_inc = Quantity.from_str("0.1")
        min_qty = Quantity.from_str("0.1")

    return CryptoPerpetual(
        instrument_id=InstrumentId(Symbol(f"{symbol}-PERP"), Venue("BINANCE")),
        raw_symbol=Symbol(symbol),
        base_currency=base_curr,
        quote_currency=quote_curr,
        settlement_currency=quote_curr,
        is_inverse=False,
        price_precision=price_prec,
        size_precision=size_prec,
        price_increment=p_inc,
        size_increment=s_inc,
        min_quantity=min_qty,
        ts_event=0,
        ts_init=0,
    )


# ============================================================================== #
# 3. Gerador de Notícias Realistas Alinhadas ao Período de 15 Dias
# ============================================================================== #
def gerar_cenarios_noticias_15d(
    df: pd.DataFrame,
    symbol: str,
) -> List[Tuple[CryptoNewsEvent, str]]:
    """Gera eventos de notícias triadas pelo Laya ao longo dos 15 dias para o par."""
    total_bars = len(df)
    events: List[Tuple[CryptoNewsEvent, str]] = []
    symbol_str = f"{symbol.replace('USDT', '')}/USDT"

    # Roteiro de 15 dias de mercado (eventos distribuídos cronologicamente):
    # Dia 1 (bar ~120): Bullish Catalyst
    # Dia 3 (bar ~780): Reversão no Positivo (Exaustão Laya)
    # Dia 5 (bar ~1380): Bearish Shock
    # Dia 7 (bar ~1960): Ruído Neutro
    # Dia 9 (bar ~2520): Bullish Catalyst
    # Dia 11 (bar ~3100): Exploit / Circuit Breaker 6h
    # Dia 12 (bar ~3420): Bullish Catalyst pós-resfriamento
    # Dia 14 (bar ~3950): Reversão no Positivo
    roteiro = [
        {
            "bar_idx": min(120, total_bars - 1),
            "headline": f"Aporte Institucional de $420M impulsiona fluxo spot em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "Entrada Long Catalyst",
        },
        {
            "bar_idx": min(780, total_bars - 1),
            "headline": f"Alerta Laya: Divergência de exaustão e alto risco de reversão em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "Proteção de Reversão no Lucro",
        },
        {
            "bar_idx": min(1380, total_bars - 1),
            "headline": f"Dados macroeconômicos do CPI aceleram temores de aperto monetário",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "Entrada Short Shock",
        },
        {
            "bar_idx": min(1960, total_bars - 1),
            "headline": "Baleia movimenta 2.000 tokens entre carteiras privadas sem impacto",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.45,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "Filtro de Ruído Neutro (Ignorado)",
        },
        {
            "bar_idx": min(2520, total_bars - 1),
            "headline": f"Protocolo principal conclui atualização de escalabilidade com sucesso",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.91,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "Entrada Long Catalyst",
        },
        {
            "bar_idx": min(3100, total_bars - 1),
            "headline": "Alerta Crítico: Exploit em ponte cross-chain drena $38M de liquidez",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.98,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "Disparo Circuit Breaker de Emergência (Pausa 6h)",
        },
        {
            "bar_idx": min(3450, total_bars - 1),
            "headline": f"Demanda institucional volta a acelerar após resolução de vulnerabilidade",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "Entrada Long pós-Circuit Breaker",
        },
        {
            "bar_idx": min(3950, total_bars - 1),
            "headline": f"Volume atinge pico histórico e Laya sinaliza forte saturação compradora",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.84,
            "reversal_risk": 0.93,
            "halt": False,
            "desc": "Proteção de Reversão no Lucro",
        },
    ]

    for item in roteiro:
        idx = item["bar_idx"]
        open_time_ms = int(df.iloc[idx]["open_time"])
        # Timestamp do evento com +150ms de latência realista
        ts_ns = (open_time_ms * 1_000_000) + 150_000_000

        ev = CryptoNewsEvent(
            headline=item["headline"],
            affected_symbols=symbol_str,
            impact=item["impact"],
            confidence=item["confidence"],
            reversal_risk_score=item["reversal_risk"],
            emergency_halt=item["halt"],
            ts_event=ts_ns,
            ts_init=ts_ns,
        )
        events.append((ev, item["desc"]))

    return events


def extrair_valor_float(val: Any) -> float:
    """Extrai valor numérico de strings formatadas pelo Nautilus (ex: '25.08 USDT')."""
    if val is None or val == "":
        return 0.0
    if hasattr(val, "as_double"):
        return float(val.as_double())
    s = str(val).replace("USDT", "").strip()
    try:
        return float(s)
    except Exception:
        return 0.0


def extrair_timestamp_ms(val: Any) -> int:
    """Extrai milissegundos inteiros de Timestamp, int ou string do Nautilus."""
    if val is None or pd.isna(val):
        return 0
    if isinstance(val, (int, float)):
        if val > 1_000_000_000_000_000:
            return int(val // 1_000_000)
        return int(val)
    if hasattr(val, "timestamp"):
        return int(val.timestamp() * 1000)
    try:
        dt = pd.to_datetime(val)
        return int(dt.timestamp() * 1000)
    except Exception:
        return 0


# ============================================================================== #
# 4. Execução do Backtest no Nautilus Trader para um Ativo
# ============================================================================== #
def executar_backtest_ativo(
    symbol: str,
    saldo_inicial_usdt: float = 1000.0,
    alavancagem: int = 5,
    fracao_banca: float = 0.50,
    stop_loss_pct: float = 0.025,
    modo_stop_take: str = "ATR_DINAMICO",
) -> Dict[str, Any]:
    """Executa o ciclo completo de 15 dias de simulação orientada a eventos no Nautilus."""
    print(f"\n{'='*82}")
    print(f"⚡ INICIANDO BACKTEST NAUTILUS TRADER: {symbol} (15 Dias / 4.320 Velas 5m)")
    print(f"   Setup: Alavancagem {alavancagem}x | Margem {fracao_banca*100:.0f}% | Saldo Inicial: ${saldo_inicial_usdt:,.2f} USDT")
    print(f"   Modo de Stop/Take: {modo_stop_take} (ATR 14, Multiplicador SL: 2.5x, TP: 5.0x)")
    print(f"{'='*82}")

    # 1. Carregar dados de mercado
    df = fetch_binance_futures_5m_15dias(symbol, target_candles=4320)
    preco_medio = float(df["close"].mean())
    instrument = criar_instrumento_perp(symbol, preco_medio)
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

    # 2. Construir barras no formato nativo do Nautilus
    print(f"🔧 Processando 4.320 velas 5m para o motor Rust...")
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

    # 3. Gerar e injetar eventos de notícias
    news_items = gerar_cenarios_noticias_15d(df, symbol)
    custom_events: List[CustomData] = []
    for ev, desc in news_items:
        cd = CustomData(DataType("CryptoNewsEvent"), ev)
        custom_events.append(cd)

    print(f"📰 Injetados {len(custom_events)} eventos de notícias triadas pelo Laya ao longo dos 15 dias.")

    # 4. Configurar Engine Nautilus Trader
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

    # 5. Configurar e adicionar a Estratégia News Action
    strat_cfg = NewsActionConfig(
        instrument_id=str(instrument.id),
        bar_type=str(bar_type),
        alavancagem=alavancagem,
        fracao_banca_por_posicao=fracao_banca,
        min_confidence_entry=0.75,
        min_confidence_exit=0.65,
        reversal_risk_threshold=0.85,
        reversal_risk_tightening_threshold=0.65,
        modo_stop_take=modo_stop_take,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=0.200,
        trailing_trigger_pct=0.015,
        trailing_distance_pct=0.010,
        atr_periodo=14,
        atr_multiplicador_stop=2.5,
        atr_multiplicador_take=10.0,
        atr_multiplicador_trailing=2.0,
        atr_distancia_trailing=3.0,
        min_stop_loss_pct=0.015,
        max_stop_loss_pct=0.030,
        risco_maximo_banca_pct=0.030,
        min_take_profit_pct=0.040,
        max_take_profit_pct=0.200,
        cb_duracao_pausa_horas=6.0,
    )
    strategy = NewsActionStrategy(strat_cfg)
    engine.add_strategy(strategy)

    # 6. Executar Backtest de Baixa Latência
    t0 = time.time()
    print("🚀 Executando simulação orientada a eventos em Rust...")
    engine.run()
    elapsed = time.time() - t0
    print(f"🏁 Simulação concluída com sucesso em {elapsed:.3f} segundos!")

    # 7. Extrair relatórios institucionais
    pos_report = engine.generate_positions_report()
    orders_report = engine.generate_orders_report()
    fills_report = engine.generate_order_fills_report()

    # 8. Cálculo de Métricas Institucionais e PnL Diário
    saldo_final = saldo_inicial_usdt
    pnl_total = 0.0
    total_trades = len(pos_report)
    winners = 0
    losers = 0
    lucro_bruto = 0.0
    prejuizo_bruto = 0.0
    pnl_diario: Dict[int, float] = {d: 0.0 for d in range(1, 16)}

    # Mapeamento do início para calcular dias
    start_ts_ms = int(df.iloc[0]["open_time"])
    dia_ms = 86_400_000

    if not pos_report.empty:
        for _, row in pos_report.iterrows():
            realized = row.get("realized_pnl")
            pnl_val = extrair_valor_float(realized)

            pnl_total += pnl_val
            if pnl_val > 0:
                winners += 1
                lucro_bruto += pnl_val
            elif pnl_val < 0:
                losers += 1
                prejuizo_bruto += abs(pnl_val)

            # Atribuição ao dia correspondente
            ts_close = row.get("ts_closed")
            ts_close_ms = extrair_timestamp_ms(ts_close)
            if ts_close_ms > 0:
                dia_num = min(15, max(1, int((ts_close_ms - start_ts_ms) // dia_ms) + 1))
                pnl_diario[dia_num] = pnl_diario.get(dia_num, 0.0) + pnl_val

    saldo_final = saldo_inicial_usdt + pnl_total
    retorno_pct = (pnl_total / saldo_inicial_usdt) * 100.0
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    profit_factor = (lucro_bruto / prejuizo_bruto) if prejuizo_bruto > 0 else (99.0 if lucro_bruto > 0 else 1.0)

    # Estimativa de Max Drawdown baseada na evolução do saldo
    max_dd_pct = 0.0
    pico = saldo_inicial_usdt
    saldo_acum = saldo_inicial_usdt
    for d in range(1, 16):
        saldo_acum += pnl_diario[d]
        if saldo_acum > pico:
            pico = saldo_acum
        dd = (pico - saldo_acum) / pico * 100.0
        if dd > max_dd_pct:
            max_dd_pct = dd

    # Comissões Pagas
    total_taxas = 0.0
    comm_col = "commissions" if "commissions" in fills_report.columns else ("commission" if "commission" in fills_report.columns else None)
    if not fills_report.empty and comm_col:
        for val in fills_report[comm_col]:
            if isinstance(val, (list, tuple)):
                for item in val:
                    total_taxas += extrair_valor_float(item)
            else:
                total_taxas += extrair_valor_float(val)

    return {
        "symbol": symbol,
        "saldo_inicial": saldo_inicial_usdt,
        "saldo_final": saldo_final,
        "pnl_liquido": pnl_total,
        "retorno_pct": retorno_pct,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "max_drawdown_pct": max_dd_pct,
        "total_taxas": total_taxas,
        "pnl_diario": pnl_diario,
        "exit_counts": getattr(strategy, "exit_counts", {}),
        "news_events": news_items,
        "pos_report": pos_report,
    }


# ============================================================================== #
# 5. Execução Comparativa BTC vs SOL e Impressão Formatada
# ============================================================================== #
def main() -> None:
    print(f"\n{'#'*82}")
    print(f"📊 RELATÓRIO OFICIAL DE BACKTEST NAUTILUS TRADER - ESTRATÉGIA 'NEWS ACTION'")
    print(f"   Período: 15 Dias | Frequência: 5 Minutos | Capital Base: $1.000 USDT / Par")
    print(f"   Integração: Laya Neural Core (System 1) + Nautilus Engine (Rust/Cython)")
    print(f"{'#'*82}\n")

    res_btc = executar_backtest_ativo("BTCUSDT", saldo_inicial_usdt=1000.0, alavancagem=5, fracao_banca=0.50)
    res_sol = executar_backtest_ativo("SOLUSDT", saldo_inicial_usdt=1000.0, alavancagem=5, fracao_banca=0.50)

    resultados = [res_btc, res_sol]

    for res in resultados:
        sym = res["symbol"]
        print(f"\n{'='*82}")
        print(f"📈 [PERFORMANCE DETALHADA: {sym}]")
        print(f"{'='*82}")
        print(f"   Capital Inicial:   ${res['saldo_inicial']:,.2f} USDT")
        print(f"   Capital Final:     ${res['saldo_final']:,.2f} USDT")
        print(f"   PnL Líquido Total: ${res['pnl_liquido']:+,.2f} USDT ({res['retorno_pct']:+.2f}%)")
        print(f"   Total de Trades:   {res['total_trades']}")
        print(f"   Taxa de Acerto:    {res['win_rate']:.1f}%")
        print(f"   Profit Factor:     {res['profit_factor']:.2f}")
        print(f"   Max Drawdown:      {res['max_drawdown_pct']:.2f}%")
        print(f"   Comissões Pagas:   ${res['total_taxas']:,.2f} USDT")

        ex = res.get("exit_counts", {})
        print(f"\n   🛡️ Diagnóstico de Fechamentos (Laya System 1):")
        print(f"      - Proteção Reversão no Lucro: {ex.get('REVERSAL_RISK_PROFIT_PROTECTION', 0)}x")
        print(f"      - Trailing Stop Dinâmico:     {ex.get('TRAILING_STOP', 0)}x")
        print(f"      - Take Profit Fixo:            {ex.get('TAKE_PROFIT', 0)}x")
        print(f"      - Stop Loss Técnico:           {ex.get('STOP_LOSS', 0)}x")
        print(f"      - Circuit Breaker Emergência:  {ex.get('EMERGENCY_HALT', 0)}x")

        print(f"\n   📅 PnL Dia a Dia (15 Dias):")
        print(f"   {'-'*65}")
        print(f"   {'Dia':<6} | {'PnL (USDT)':<15} | {'Retorno (%)':<15} | {'Status'}")
        print(f"   {'-'*65}")
        for d in range(1, 16):
            pnl_d = res["pnl_diario"][d]
            pct_d = (pnl_d / res["saldo_inicial"]) * 100.0
            status = "🟢 Ganho" if pnl_d > 0 else ("🔴 Perda" if pnl_d < 0 else "⚪ Neutro")
            print(f"   Dia {d:<2} | {pnl_d:+10.2f} USDT | {pct_d:+10.2f}%    | {status}")
        print(f"   {'-'*65}")

    # Tabela Comparativa Consolidada
    print(f"\n{'='*82}")
    print(f"🏆 QUADRO COMPARATIVO INSTITUCIONAL: MAJOR (BTC) vs VOLATILIDADE (SOL)")
    print(f"{'='*82}")
    print(f"{'Métrica':<26} | {'BTCUSDT (Major)':<22} | {'SOLUSDT (Volátil)':<22}")
    print(f"{'-'*82}")
    print(f"{'PnL Líquido (USDT)':<26} | {res_btc['pnl_liquido']:+14.2f} USDT   | {res_sol['pnl_liquido']:+14.2f} USDT")
    print(f"{'Rentabilidade (%)':<26} | {res_btc['retorno_pct']:+14.2f} %      | {res_sol['retorno_pct']:+14.2f} %")
    print(f"{'Taxa de Acerto (WinRate)':<26} | {res_btc['win_rate']:14.1f} %      | {res_sol['win_rate']:14.1f} %")
    print(f"{'Profit Factor':<26} | {res_btc['profit_factor']:14.2f}        | {res_sol['profit_factor']:14.2f}")
    print(f"{'Max Drawdown':<26} | {res_btc['max_drawdown_pct']:14.2f} %      | {res_sol['max_drawdown_pct']:14.2f} %")
    print(f"{'Total de Operações':<26} | {res_btc['total_trades']:14d}        | {res_sol['total_trades']:14d}")
    print(f"{'Taxas Pagas':<26} | {res_btc['total_taxas']:14.2f} USDT   | {res_sol['total_taxas']:14.2f} USDT")
    print(f"{'='*82}\n")


if __name__ == "__main__":
    main()
