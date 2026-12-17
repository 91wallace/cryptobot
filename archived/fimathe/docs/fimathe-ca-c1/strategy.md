# Especificação Canônica — Fimathe CA+C1 (`STRAT_FIMATHE_CA_C1_V1`)

- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1`
- **Nome:** Fimathe CA+C1 (`fimathe_ca_c1`)
- **Versão do Backtester:** `1.0.0`
- **Baseline Hash (`FIMATHE_CA_C1_BASELINE`):** `a525ccc4dd5afe8e`
- **Manifesto Determinístico:** [`fimathe_ca_c1_baseline.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/configs/fimathe_ca_c1_baseline.json)
- **Natureza:** Rompimento geométrico de canais construídos a partir de eventos temporais e ciclos operacionais (sem pivôs fractais, sem P90, sem KER, sem Laya e sem indicadores convencionais de entrada/saída).

---

## 1. Separação entre Regras Originais e Convenções de Implementação

| Componente | Regra Original da Metodologia | Convenção Causal da Implementação (`v1.0.0`) |
|---|---|---|
| **Formação do CA** | 4 candles consecutivos após o gatilho usando extremos completos (`max(high)`, `min(low)`), `H = CA_high - CA_low`. | Somente candles fechados e válidos (`finite`, `high >= low`, `H > 0`, `ca_low > 0`). Estruturas inválidas são rejeitadas (`canais_invalidos`). |
| **Projeção C1** | Rompimento acima de `CA_high` projeta `Box_top = CA_high + H, Box_bottom = CA_low`; abaixo de `CA_low` projeta `Box_top = CA_high, Box_bottom = CA_low - H`. Invariante `Box_height = 2H`. | Desigualdade estrita (`close > CA_high` ou `close < CA_low`). Igualdade exata no nível **não** configura rompimento. Geometria congelada após C1. |
| **Entrada na Caixa** | `LONG` acima de `Box_top`; `SHORT` abaixo de `Box_bottom` (continuidade ou lado contrário ao C1). | Critério `FECHAMENTO_CANDLE` na baseline. Sinal confirmado no fechamento da barra `t` gera `PendingOrder` executável na abertura da barra `t+1`. |
| **C1 e Entrada na mesma vela** | Não explicitado na regra original quando um candle rompe CA e `CA+C1` simultaneamente. | **Convenção causal (5.1):** o primeiro fechamento válido estabelece C1; a entrada só é avaliada em barras posteriores (`bar_idx > c1_bar_idx`). |
| **Kid Bengala (Abertura)** | Vela desproporcional na formação do CA reinicia a contagem após o candle anômalo. | Sem segundo limiar numérico na spec, usa `ATR(14)` **causal** (`atr[t-1]`, somente barras fechadas anteriores) com `range > 2.5 * atr[t-1]`; exclui a vela anômala (`RESTART_AFTER_ANOMALOUS_CANDLE`). |
| **Kid Bengala (Rompimento)** | Vela excessivamente estendida no rompimento da caixa não autoriza entrada imediata (`ESPERAR_RETORNO_CAIXA`, `CRIAR_NOVO_CANAL` ou `ABORTAR_CICLO`). | Simétrico para `LONG` e `SHORT`: extensão `(close - box_top)/(2H)` ou `(box_bottom - close)/(2H) > 0.35`, ou `range > 2.5 * atr[t-1]`. Em `CRIAR_NOVO_CANAL`, a vela anômala é incluída como candle 1 de 4 (regra 5.4). |
| **Saída Geométrica** | `LONG`: `SL = Box_bottom - 0.05*H`, `TP1 = Box_top + 2H - 0.05*(2H)`, `TP2 = Box_top + 4H - 0.05*(2H)`. `SHORT`: simétrico. | Proibição de saída antecipada por pullback e proibição de breakeven antes de TP1. Breakeven de preço (`entry_exec_px`) após TP1 permitido apenas quando `initial_target == TP_2`. |
| **Expiração de Ciclos** | Não totalmente definida para todos os estados. | `ABERTURA_DIA` e `TRES_SESSOES`: ciclo sem entrada expira no próximo gatilho temporal (`expire_unentered_on_next_trigger=True`); posições abertas ou pendentes **não** são encerradas por mudança de sessão/dia. `PCM`: sem gatilho temporal; reinicia apenas no fechamento da posição. |
| **Virada de Mão (Flip)** | Configurável em stop ou take (`DESATIVADO`, `ATIVO`, `ATIVO_TAKE_1_EMPATE`), proibida em `PCM`. | Execução não-retroativa na abertura da barra seguinte ao encerramento, com novo dimensionamento de risco e custos completos. `ATIVO_TAKE_1_EMPATE` é apenas nome de modalidade (não garante empate financeiro líquido). |
| **Filtro 50% & Fallback M15->M5** | Recursos citados na metodologia sem algoritmo/limiar completo. | Mantidos **desativados** na Fase 1 (`classic_50_percent = DESATIVADO`, `m15_fallback_enabled = False`). |

---

## 2. Parâmetros Obrigatórios, Opcionais e Alternativas Operacionais

Implementados com unidades explícitas em `FimatheConfig` ([`state_machine.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/state_machine.py)):

- **Mercado:** `exchange="kucoinfutures"`, `market_type="futures"`, `symbol="SOL/USDT:USDT"`, `timeframe="5m"`, `timezone="UTC"`.
- **Operação:**
  - `mode`: `"ABERTURA_DIA"` (baseline) | `"TRES_SESSOES"` | `"PCM"`.
  - `breakout_criterion`: `"FECHAMENTO_CANDLE"` (baseline) | `"TOQUE_NIVEL"`.
  - `daily_anchor_utc`: `"00:00"`.
  - `session_anchors_utc`: `("00:00", "08:00", "13:00")` (`ASIA`, `LONDRES`, `NOVA_YORK` — âncoras fixas experimentais).
  - `initial_target`: `"TP_1"` (baseline, obrigatório em `PCM`) | `"TP_2"`.
- **Geometria:** `ca_candles=4`, `c1_height_multiplier=1.0`, `box_height_multiplier=2.0`, `sl_buffer_h_fraction=0.05`, `tp_shrink_box_fraction=0.05`.
- **Kid Bengala:** `kid_bengala_enabled=True`, `atr_period=14`, `max_candle_atr_mult=2.5`, `max_breakout_extension=0.35`, `opening_action="RESTART_AFTER_ANOMALOUS_CANDLE"`, `breakout_action="ESPERAR_RETORNO_CAIXA"` (alternativas: `"CRIAR_NOVO_CANAL"`, `"ABORTAR_CICLO"`).
- **Virada:** `flip_on_stop="DESATIVADO"` (`"ATIVO"`, `"ATIVO_TAKE_1_EMPATE"`), `flip_on_post_take="DESATIVADO"` (`"ATIVO"`), `max_flips=1`.
- **Risco:** `initial_capital_usdt=1000.0`, `risk_pct=0.01` (`1%` do saldo), `max_concurrent_positions=3`, `max_concurrent_risk_pct=0.03` (`3%` agregado), `max_leverage=5.0`.
- **Execução & Custos:** `real_trading_enabled=False` (trava obrigatória), `maker_fee_pct=0.0002`, `taker_fee_pct=0.0006`, `baseline_slippage_pct=0.0001`, `half_spread_pct=0.00005`, `funding_enabled=True`, `intrabar_resolution="CONSERVATIVE_SL_FIRST"`.

---

## 3. Fórmulas Canônicas

1. **Canal de Referência (CA):**
   $$\text{CA\_high} = \max_{i=1..4}(H_i), \quad \text{CA\_low} = \min_{i=1..4}(L_i), \quad H = \text{CA\_high} - \text{CA\_low}$$
2. **Projeção C1 & Caixinha Operacional:**
   - Rompimento superior (`close > CA_high`): $\text{Box\_top} = \text{CA\_high} + H$, $\text{Box\_bottom} = \text{CA\_low}$.
   - Rompimento inferior (`close < CA_low`): $\text{Box\_top} = \text{CA\_high}$, $\text{Box\_bottom} = \text{CA\_low} - H$.
   - Invariante: $\text{Box\_height} = \text{Box\_top} - \text{Box\_bottom} = 2H$.
3. **Extensão Simétrica de Rompimento (Kid Bengala):**
   $$\text{ext}_{\text{LONG}} = \frac{\text{close} - \text{Box\_top}}{2H}, \quad \text{ext}_{\text{SHORT}} = \frac{\text{Box\_bottom} - \text{close}}{2H}$$
4. **Stop Loss e Take Profits:**
   $$\text{sl\_buffer} = 0.05 \cdot H, \quad \text{tp\_shrink} = 0.05 \cdot (2H) = 0.10 \cdot H$$
   - `LONG`: $\text{SL} = \text{Box\_bottom} - \text{sl\_buffer}$, $\text{TP1} = \text{Box\_top} + 2H - \text{tp\_shrink}$, $\text{TP2} = \text{Box\_top} + 4H - \text{tp\_shrink}$.
   - `SHORT`: $\text{SL} = \text{Box\_top} + \text{sl\_buffer}$, $\text{TP1} = \text{Box\_bottom} - 2H + \text{tp\_shrink}$, $\text{TP2} = \text{Box\_bottom} - 4H + \text{tp\_shrink}$.
5. **Dimensionamento Percentual com Custos:**
   $$\text{risk\_amount} = \text{equity} \cdot \text{risk\_pct}$$
   $$\text{risk\_per\_unit} = |\text{entry\_exec} - \text{SL}| + \text{entry\_exec}\cdot\text{taker\_fee} + \text{SL}\cdot(\text{taker\_fee} + \text{half\_spread} + \text{slippage})$$
   $$\text{contracts} = \left\lfloor \frac{\text{risk\_amount} / \text{risk\_per\_unit}}{\text{contract\_size}} \right\rfloor$$

---

## 4. Máquina de Estados Canônica

```mermaid
stateDiagram-v2
    [*] --> AGUARDANDO_GATILHO_INICIAL
    AGUARDANDO_GATILHO_INICIAL --> FORMANDO_CA: Gatilho temporal ou inicio PCM
    FORMANDO_CA --> FORMANDO_CA: Kid Bengala reinicia buffer (exclui vela)
    FORMANDO_CA --> POS_ENCERRAMENTO: H <= 0 ou candle invalido
    FORMANDO_CA --> AGUARDANDO_C1: 4 candles validos fechados
    AGUARDANDO_C1 --> AGUARDANDO_ENTRADA: Fechamento rompe CA (projeta C1, sem entrada na mesma vela)
    AGUARDANDO_ENTRADA --> AGUARDANDO_RETORNO_CAIXA: Kid Bengala (ESPERAR_RETORNO_CAIXA)
    AGUARDANDO_RETORNO_CAIXA --> AGUARDANDO_ENTRADA: Fechamento dentro da caixa [Box_bottom, Box_top]
    AGUARDANDO_ENTRADA --> FORMANDO_CA: Kid Bengala (CRIAR_NOVO_CANAL, inclui vela como 1/4)
    AGUARDANDO_ENTRADA --> POS_ENCERRAMENTO: Kid Bengala (ABORTAR_CICLO)
    AGUARDANDO_ENTRADA --> ORDEM_PENDENTE_ENTRADA: Rompimento valido (LONG/SHORT)
    ORDEM_PENDENTE_ENTRADA --> POSICIONADO: Preenchimento na abertura da barra seguinte
    ORDEM_PENDENTE_ENTRADA --> POS_ENCERRAMENTO: Rejeicao por margem/lote/gap
    POSICIONADO --> POS_ENCERRAMENTO: Saida por SL/BE/TP (sem flip)
    POSICIONADO --> ORDEM_PENDENTE_ENTRADA: Virada configurada (ABERTURA_DIA / TRES_SESSOES)
    POSICIONADO --> FORMANDO_CA: Saida em PCM (vela de saida fechada vira candle 1/4)
    POS_ENCERRAMENTO --> FORMANDO_CA: Proximo gatilho temporal
```

---

## 5. Especificação Contratual KuCoin Futures e Limitações Operacionais

Consultada diretamente via `ccxt.kucoinfutures().load_markets()` em 2026-11-28 para os 4 ativos de pesquisa (`KUCOIN_CONTRACT_SPECS` em [`engine.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/engine.py)):

| Símbolo | Contrato KuCoin | `contractSize` | `tickSize` | `lotSize` / Mín. | `maxLeverage` | `initialMargin` | `maintainMargin` | Maker / Taker |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `SOL/USDT:USDT` | `SOLUSDTM` | `0.1` SOL | `0.001` | `1` / `5 USDT` | `75x` | `0.014` | `0.007` | `0.02% / 0.06%` |
| `BTC/USDT:USDT` | `XBTUSDTM` | `0.001` BTC | `0.1` | `1` / `5 USDT` | `125x` | `0.008` | `0.004` | `0.02% / 0.06%` |
| `ETH/USDT:USDT` | `ETHUSDTM` | `0.01` ETH | `0.01` | `1` / `5 USDT` | `100x` | `0.010` | `0.005` | `0.02% / 0.06%` |
| `BNB/USDT:USDT` | `BNBUSDTM` | `0.01` BNB | `0.01` | `1` / `5 USDT` | `75x` | `0.014` | `0.007` | `0.02% / 0.06%` |

- **Limitação Crítica de `TRES_SESSOES` na KuCoin Futures:** Em conta Classic one-way, a KuCoin consolida a posição em **uma única exposição líquida por símbolo** (neteamento automático de pernas opostas). As 3 sessões virtuais (`ASIA`, `LONDRES`, `NOVA_YORK`) do backtester **não** são reproduzíveis como 3 posições independentes em modo one-way (`4.580` barras em `Dev+Val` e `1.932` no teste histórico têm `LONG` e `SHORT` simultâneos); mesmo em hedge mode exigiria gestão explícita de duas posições líquidas (`LONG` e `SHORT`), sem isolamento por sessão para posições do mesmo lado.
- **Diferença entre Breakeven de Preço e Breakeven Financeiro:** Ao mover o stop para `entry_exec_px` após TP1 (em alvos `TP_2`), um encerramento nesse nível resulta em **prejuízo líquido** devido às taxas de entrada e saída (`2 * 0.06%`), spread e slippage.

---

## 7. Extensões Experimentais da Fase 2 (`v2.0.0`)

Classificadas explicitamente como **extensões experimentais externas ou complementares** à especificação original (a baseline congelada `a525ccc4dd5afe8e` permanece intacta):

1. **Políticas de Continuidade PCM (`K0`–`K4`):**
   - `K0_WAIT_RETURN_LEGACY`: comportamento original congelado sem expiração (regressão/diagnóstico).
   - `K1_CRIAR_NOVO_CANAL`: regra original que inclui a vela anômala diretamente como candle `1` de `4` do novo CA, **sem** re-aplicar Kid Bengala de abertura sobre essa mesma vela (prevenção de recursão infinita).
   - `K2_ABORTAR_CICLO`: manobra original de aborto combinada à convenção experimental `pcm_abort_restart_next_bar=True` para reiniciar `FORMANDO_CA` no próximo candle fechado.
   - `K3_WAIT_EXP_4 / 12 / 24`: extensão experimental que expira `AGUARDANDO_RETORNO_CAIXA` após `4`, `12` ou `24` barras fechadas sem retorno à caixa, descartando a caixa antiga e reiniciando `FORMANDO_CA` causalmente a partir do candle seguinte (sem retroagir barras anteriores).
   - `K4_DAILY_REANCHOR`: extensão experimental que abandona `AGUARDANDO_RETORNO_CAIXA` no próximo fechamento `00:00 UTC` sem retorno, iniciando novo CA a partir desse candle âncora.
2. **Modelos de Custo e Execução Maker Conservadora (`C0`–`C4`):**
   - `C0_ZERO_COST` (diagnóstico), `C1_TAKER_TAKER` (baseline), `C2_TAKER_MAKER_TP` (TP limit `0.02%` sem slippage/spread duplo), `C3_MAKER_TP_CONSERVATIVE` (sem preenchimento na barra de entrada; toque sem penetração mínima de `1` tick não preenche e mantém posição/stop/ciclo ativos; penetração de `1` tick preenche `50%` quando `contracts >= 2` com proteção `reduce-only` do remanescente; penetração `>= 2` ticks preenche `100%`; gap de abertura trata post-only conservadoramente), e `C4_EXECUTION_STRESS` (multiplicadores `1.5x/2x` de taxa, `2x/3x` slippage/spread e atraso de `1` barra).
3. **Filtro Experimental de Viabilidade Econômica (`max_cost_to_box_ratio`):**
   - Avalia causalmente `expected_roundtrip_price_cost / Box_height` usando o `close` da vela de sinal (`None`, `0.10`, `0.15`, `0.20`). Mantido externo à especificação canônica (não promovido na Fase 2).

---

## 6. Ambiguidades Registradas e Decisões Técnicas (Seção 5)

1. **5.1 C1 e Entrada na mesma vela:** Resolvido causalmente — C1 apenas projeta a caixa; entrada só é avaliada a partir de `bar_idx > c1_bar_idx`.
2. **5.2 Significado de rompimento:** Desigualdade estrita no fechamento; igualdade não rompe; sem repetição de sinais enquanto fora da caixa.
3. **5.3 Kid Bengala ATR:** `ATR(14)` causal calculado até `t-1` (`atr[t-1]`).
4. **5.4 Novo canal após rompimento anômalo:** `RESTART_AFTER_ANOMALOUS_CANDLE` exclui a vela na abertura do CA; `CRIAR_NOVO_CANAL` inclui a vela anômala como candle 1 de 4.
5. **5.5 Expiração de ciclos:** Ciclos sem entrada expiram no próximo gatilho em `ABERTURA_DIA`/`TRES_SESSOES`; posições abertas permanecem ativas. **Defeito estrutural identificado na Fase 1 para `PCM`:** como `PCM` não tem gatilho temporal, `ESPERAR_RETORNO_CAIXA` pode travar indefinidamente o estado se o preço nunca retornar à caixa antiga.
6. **5.6 Sessões:** `00:00`, `08:00` e `13:00` UTC como âncoras fixas experimentais.
7. **5.7 Fallback M15->M5:** Implementado como flag configurável, mantido `False` sem limiar arbitrário.
8. **5.8 Filtro 50%:** Mantido `DESATIVADO` até especificação algorítmica completa.
9. **5.9 Virada e Risco:** Cada virada recalcula risco percentual no open seguinte; `ATIVO_TAKE_1_EMPATE` não garante empate financeiro líquido.

---

## 8. Adaptação de Mercado e Execução da Fase 3 (`v3.0.0` — Ouro e Forex)

Implementada em [`markets.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/markets.py), [`forex_data.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/forex_data.py), [`state_machine.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/state_machine.py), [`engine.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/engine.py) e [`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/event_study.py), preservando integralmente os hashes congelados da Fase 1 (`a525ccc4dd5afe8e`) e Fase 2 (`ad8d269f90609574`):

1. **Modelo Contratual e Preço de Execução (`IC_MARKETS_RAW_ECN_REF`):**
   - **Séries de Gráfico:** OHLC baseado em preço **Bid** (`M1` HistData em EST fixo `UTC-5` convertido para `UTC`).
   - **Execução Bid/Ask sem dupla contagem de spread:**
     - `LONG` entra em `Ask = Bid + spread_t` e encerra em `Bid` (SL/TP avaliados no Bid).
     - `SHORT` entra em `Bid` e encerra em `Ask = Bid + spread_t` (SL/TP disparados no Ask `Bid_bar + spread_t`).
     - Spread observado por hora UTC derivado diretamente dos ticks reais Bid/Ask da HistData (`0.53` USD mediano em `XAUUSD`, `0.4 pip` em `EURUSD`, `0.9 pip` em `GBPUSD`).
   - **Especificação dos Instrumentos (`FX_METAL_SPECS`):**
     - `XAUUSD` (`METAL`): `100 oz/lote`, `tick=0.01`, `pip=0.10`, `min_lot=0.01`, `lot_step=0.01`, `max_leverage=20x`, `stop_out=50%`, comissão `$7.00/lote RT`, swap longo `-18.0` / curto `+6.0` USD/lote-dia.
     - `EURUSD` (`FOREX`): `100.000/lote`, `tick=1e-5`, `pip=1e-4`, `min_lot=0.01`, `lot_step=0.01`, `max_leverage=30x`, `stop_out=50%`, comissão `$7.00/lote RT`, swap longo `-7.5` / curto `+2.5` USD/lote-dia.
     - `GBPUSD` (`FOREX`): `100.000/lote`, `tick=1e-5`, `pip=1e-4`, `min_lot=0.01`, `lot_step=0.01`, `max_leverage=30x`, `stop_out=50%`, comissão `$7.00/lote RT`, swap longo `-6.5` / curto `+1.5` USD/lote-dia.
   - **Rollover Diário:** `17:00 America/New_York` (com cobrança tripla às quartas-feiras).
2. **Aberturas Reais de Sessões com Horário de Verão (IANA DST):**
   - `ABERTURA_DIA`: `18:00 America/New_York` (`23:00 UTC` inverno / `22:00 UTC` verão para `XAUUSD`, `17:00` / abertura de sessão diária Forex em `EURUSD`/`GBPUSD`).
   - `TRES_SESSOES`: `ASIA` (`09:00 Asia/Tokyo`), `LONDRES` (`08:00 Europe/London`), `NOVA_YORK` (`08:00 America/New_York`).
3. **Viradas de Mão Completas (`V0`–`V3`) e Proteção de Lacunas:**
   - `V0_NO_FLIP`: sem virada (`DESATIVADO`).
   - `V1_STOP_TAKE1` (`flip_on_stop="ATIVO_TAKE_1_EMPATE"`): após stop inicial, inverte até `max_flips=1` visando `TP1` oposto da mesma caixinha.
   - `V2_STOP_TAKE2` (`flip_on_stop="ATIVO_TAKE_2"`): após stop inicial, inverte até `max_flips=1` visando `TP2` estendido (`ca_width = 3H` / nível simétrico além de `TP1`) com BE após cruzar `TP1`.
   - `V3_POST_TAKE1` (`flip_on_post_take="ATIVO_ROMPIMENTO_OPOSTO"`): após `TP1`, permanece pronto para operar rompimento válido da borda oposta da **mesma caixinha** (`max_flips=1`).
   - **Proteção de Gaps de Fim de Semana/Rollover (`on_market_gap`):** invalida ciclos ativos não posicionados quando ocorre lacuna não operacional (`canais_invalidos_gap`), evitando construção de CA distorcido entre fechamento de sexta e abertura de domingo.
4. **Simulação Causal por Ticks (`TOQUE_PRECO` vs `FECHAMENTO_CANDLE`):**
   - Implementada em `run_tick_touch_vs_close_study` sobre ticks reais Bid/Ask em ordem cronológica estrita (`CA` continua formado por 4 candles `M5` fechados; `C1` e ruptura da borda da caixa são avaliados tick-a-tick em `Bid`/`Ask` sem jamais fabricar ticks a partir de OHLC).
