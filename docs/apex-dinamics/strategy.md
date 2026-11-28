# Apex Dinamics (`STRAT_APEX_DINAMICS_V1` / `Lite-3.8`) — Auditoria de Especificação e Baseline Fase 1

- **Manifesto Congelado:** [`backtests/apex_dinamics/configs/apex_baseline_lite38.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/configs/apex_baseline_lite38.json) (`APEX_BASELINE_LITE38`, hash `c2f8f53f59907d18`)
- **Fluxo Real Observado (`main.py` + `strategies/strategy.py` + `core/risk.py` + `.env` da VM):**
  1. **Market Data:** `Exchange.buscar_candles(SOL/USDT:USDT, 5m, 300)` descartando o candle aberto (`df.iloc[:-1]`).
  2. **Estrutura (Fimathe):** `detectar_pivos(janela_pivo=4)` (janela centrada `9` candles; causalmente disponível apenas em `i + 4`), `identificar_canal_referencia` (`fundo < topo`), `amplitude_min_pct >= 0.40%`.
  3. **Filtro:** `KER(ker_periodo=12) >= 0.25` (12 fechamentos = 11 variações consecutivas, intervalo idêntico para numerador e denominador).
  4. **Tendência & Sinal:** últimos 2 topos e 2 fundos ascendentes (`COMPRA`) ou descendentes (`VENDA`); gatilho `romper_no_canal=True` no fechamento (`close[-2] <= topo < close[-1]` ou espelho).
  5. **Filtros Pré-Ordem:** `MAX_STOP_PCT=1.5%` (padrão implícito de `main.py`, ausente do `.env`) e `RR_MINIMO=1.0 * 0.90` (`core/risk.py`).
  6. **Dimensionamento & Ordem (`LIMIT_RETESTE`):** com `APEX=true` e `FRACAO_BANCA=0.333`, `main.py` **ignora** `RISCO_POR_TRADE_PCT=1.0` e calcula `capital * 0.333 * 5 / preco` (`166.5%` de exposição nominal -> **`3.4166%`** de risco teórico no stop `P90` de `2.052%`). Emite ordem `limit` (`postOnly=True` no live; sem simulação de cruzamento no paper) com expiração de `4` candles (`20 min`).
  7. **Política de Saída (`P90` + proteção oculta):** stop inicial fixo `2.052%`, gatilho de trailing `+0.859%` com distância `2.052%`, alvo `alvos[0]` no `LIMIT_RETESTE` (enquanto `MARKET`+`APEX` usa `alvos[-1]`) e regra oculta `_calcular_stop_protecao_pct` (`+0.6% -> +0.1% BE`, `+1.0% -> 0.5% trail`).

## Divergências Auditadas

- **Parâmetros Ignorados:** `amplitude_max_pct=1.0` (armazenado e nunca verificado em `avaliar()`), `LAYA_VETO_ATIVO=true` e `LAYA_BM25_MIN=12.0` (ausentes de `main.py`/`strategy.py`), `usar_filtro_50=false`.
- **Parâmetros Sobrescritos:** `RISCO_POR_TRADE_PCT=1.0` (anulado por `FRACAO_BANCA`/`APEX`), `STOP_MODO=fora_caixinha` e `FOLGA_STOP=0.10` (usados só no filtro `MAX_STOP_PCT`/`R:R`, depois substituídos por `P90_STOP_PCT=2.052%`).
- **Configuração em Produção (VM):** `MODO=live` (`Cross 5x`, `PERDA_DIARIA_MAX_PCT=30.0%`), porém o processo encontra-se **PARADO / offline** (`FLAT`, saldo `$33.07 USDT`, último log `2026-11-26 03:09:25`).
