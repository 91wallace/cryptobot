# Apex Dinamics (Lite-3.8) - parâmetros e gatilhos completos

Fonte: `strategies/strategy.py` (`EstrategiaFimathe`), `strategies/fimathe.py`, `core/risk.py`, `main.py` e o `.env` da VM (MODO=paper desde 2026-12-14).
Identidade: `strategy_id=STRAT_APEX_DINAMICS_V1`, `name=apex_dinamics`, `display_name=Apex Dinamics (Lite-3.8)`.

## 1. Entradas de dados

- Par: `SOL/USDT:USDT` (KuCoin Futures), timeframe `5m`, `CANDLE_LIMIT=300`, loop a cada `60s`.
- Só candles **fechados** (`df.iloc[:-1]` em `main.ciclo`).
- Indicadores calculados em `close/high/low/volume`; pivôs usam `high`/`low`.

## 2. Parâmetros da estratégia (classe `EstrategiaFimathe`)

| Parâmetro | Default | Valor live | O que faz |
|---|---:|---:|---|
| `janela_pivo` | 3 | **4** | Candles de cada lado para confirmar um pivô (janela centrada = 2j+1). Os últimos j candles não são classificados. |
| `qtd_niveis` | 4 | **4** | Quantidade de expansões projetadas acima e abaixo do canal. |
| `folga_stop` | 0.10 | **0.1** | Fração da amplitude somada ao stop nos modos estruturais. |
| `amplitude_min_pct` | 0.30 | **0.4** | Amplitude mínima do canal (% do topo) para permitir entrada. |
| `amplitude_max_pct` | 1.0 | default | **Declarado mas não usado** em `avaliar()`. |
| `usar_filtro_50` | False | **False** | Exigiria fechamento anterior além da linha de 50% da zona neutra (só no modo 2 níveis). |
| `modo_stop` | fora_caixinha | **fora_caixinha** | Como o stop é calculado (ver §4). |
| `atr_filtro_ativo` | False | **False** | Se ligado, exige `fator_min_atr <= amplitude/ATR <= fator_max_atr`. |
| `atr_periodo` | 14 | **14** | Período do ATR (média simples do True Range). |
| `fator_min_atr` | 0.8 | **0.8** | Mínimo de amplitude/ATR. |
| `fator_max_atr` | 3.5 | **3.5** | Máximo de amplitude/ATR. |
| `romper_no_canal` | True | **True (fixo no main.py)** | Rompimento no 1º nível (topo/fundo do canal) em vez da zona neutra. |
| `ker_filtro_ativo` | False | **True** | Filtro anti-serrilhado. |
| `ker_minimo` | 0.25 | **0.25** | Eficiência mínima (0..1) do movimento. |
| `ker_periodo` | 12 | **12 (default)** | Janela do KER. |

`qtd_niveis >= 2` e `modo_stop` em `{fora_caixinha, linha_50, rompimento, auto_adaptativo}` são validados no construtor.

## 3. Gatilhos de entrada em `avaliar(df)` - ordem exata

1. **Histórico mínimo:** `len(df) >= 4*janela_pivo + 2` (18 candles com j=4), senão `None`.
2. **Pivôs:** candle é topo/fundo se `high`/`low` é o máximo/mínimo da janela centrada de 9 candles.
3. **Canal de referência:** `(último fundo, último topo)` confirmados; exige `fundo < topo`, senão `None`.
4. **Amplitude mínima:** `(topo-fundo)/topo*100 >= 0.4`, senão `None`.
5. **Filtro ATR (desligado):** se ligado, valida `amplitude/ATR` na faixa [0.8, 3.5].
6. **Filtro KER:** com `ker_periodo=12` fechamentos, `KER = |close[-1]-close[-12]| / soma(|diff|)`; exige `>= 0.25`, senão `None`.
7. **Tendência:** últimos 2 topos e 2 fundos ambos ascendentes → COMPRA; ambos descendentes → VENDA; qualquer mistura → `None`.
8. **Grade:** `calcular_grade_fimathe(fundo, topo, qtd_niveis)` projeta amplitude, linha de 50%, retrações internas (23,6/38,2/50/61,8/76,4%) e expansões unitárias acima/abaixo.
9. **Rompimento (romper_no_canal=True):**
   - COMPRA: `close_anterior <= topo < close_atual`.
   - VENDA: `close_anterior >= fundo > close_atual`.
   - (Modo 2 níveis, se `romper_no_canal=False`: gatilho é o topo/fundo da 1ª expansão, com filtro de 50% opcional.)
10. **Stop e alvos** (só se rompeu):
    - Alvos COMPRA: topos das expansões acima do fechamento; VENDA: fundos abaixo. Fallback: `fechamento ± amplitude*i`.
    - `alvo_1` = primeiro alvo.
11. **Retorno:** `Sinal(direcao, preco_entrada=close, stop_loss, alvos, motivo, grade, strategy_id, strategy_name)`.

## 4. Cálculo do stop (`_calcular_stop`)

| Modo | Fórmula efetiva |
|---|---|
| `fora_caixinha` (live) | **Se há entrada e alvo_1: stop = entrada ∓ |alvo_1-entrada| (R:R 1:1).** Só sem alvo usa extremo oposto ± `folga_stop*amplitude`. |
| `linha_50` | linha de 50% da zona ∓ `folga_stop*amplitude`. |
| `rompimento` | nível rompido ∓ `folga_stop*amplitude`. |
| `auto_adaptativo` | Calcula `rvol`, `bar_strength`, `ker`, `atr_ratio` e escolhe o modo; pode **abortar** o sinal se identificar falso rompimento. |

Observação importante: com `fora_caixinha` e alvo presente, o stop efetivo é simétrico ao 1º alvo (R:R exatamente 1,0), não o extremo oposto da caixinha.

## 5. Gates pós-sinal (main.py + risco)

1. **Mercado:** venda rejeitada se spot (live é futures).
2. **`MAX_STOP_PCT` (default 1.5%):** rejeita se `|entrada-stop|/entrada*100 > 1.5`.
3. **`GerenciadorRisco.validar_sinal`:**
   - posições abertas < `MAX_POSICOES_ABERTAS` (default 1);
   - `pnl_dia > -(capital * PERDA_DIARIA_MAX_PCT/100)` (default 30%);
   - stop do lado correto da entrada;
   - sinal tem alvos;
   - `R:R = |alvo_1-entrada|/|entrada-stop| >= RR_MINIMO * 0.90` (default 1.0 → aceita ≥ 0,9).
4. **Circuit breaker:** 2 LOSS em 6h → pausa de 6h (novas entradas bloqueadas).

## 6. Dimensionamento

- Com `APEX=true` ou `FRACAO_BANCA>0`: `qtd = capital * FRACAO_BANCA(0.333) * ALAVANCAGEM_MAX(5) / entrada`.
- Senão: `min(capital*RISCO_POR_TRADE_PCT%/|entrada-stop|, capital*alavancagem_max/entrada)`.
- Spot: `qtd <= capital*0.99/entrada`.
- Futures: define alavancagem (`5` se APEX, senão `ceil(qtd*entrada/capital)` limitada a 5).
- `amount` = `qtd` normalizada por tick/lote da exchange.

## 7. Execução da entrada

- `TIPO_ORDEM=LIMIT_RETESTE`: extrai o nível do texto do motivo (`(70.128)`), coloca ordem **limit post-only** nesse nível (maker).
- Aguarda até `PRAZO_RETESTE_CANDLES=4` candles fechados tocarem o nível:
  - tocou → confirma fill (busca ordem) e abre posição com stop P90;
  - não tocou → cancela a ordem e zera a pendência.
- `MARKET` (alternativo): entrada a mercado e stop imediato.

## 8. Saída (afeta o resultado líquido)

- `POLITICA_SAIDA=P90`: stop inicial = `P90_STOP_PCT=2.052%`; trailing arma no avanço de `P90_TRIGGER_PCT=0.859%`, espaçamento `2.052% * P90_ESPACO_MULT=1.0` a partir do extremo.
- Fallback de proteção (`_calcular_stop_protecao_pct`): breakeven em +0,6% (trava +0,1%), trailing em +1,0% (distância 0,5%).
- Degraus estruturais via `calcular_novo_stop`: a cada `passos*amplitude` a favor, stop sobe `(passos-1)*amplitude`.
- Alvo: fecha a mercado no primeiro alvo (LIMIT_RETESTE) ou no último (modo APEX).
- Stop executado na exchange encerra a posição e alimenta o circuit breaker.

## 9. Observações para análise

- `amplitude_max_pct` não é aplicado; `usar_filtro_50` e `atr_filtro_ativo` estão desligados no live.
- O filtro KER é o gate que mais bloqueia em 1h (314 vetos em 30 dias).
- O `MAX_STOP_PCT=1.5%` é o gate que mais bloqueia sinais com stop largo (7 de 10 no teste 1h).
- A janela de reteste de 4 candles foi calibrada para 5m; em 1h equivale a 4 horas.
- `RISCO_POR_TRADE_PCT`, `MAX_POSICOES_ABERTAS`, `KER_PERIODO` e `MAX_STOP_PCT` não estão no `.env`: usam os defaults acima.
