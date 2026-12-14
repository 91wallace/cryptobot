# Revisão da Fase 11 (Quant Lab) e correções — 2026-12-14

## Escopo

Revisão estática e executável do trabalho não commitado da Fase 11 (`research/quant_lab/phase11/`), das mudanças no motor de grid (`backtests/grid_expert/engine.py`), dos módulos novos da Fase 10 e da integração NotebookLM. Backtests longos **não** foram reexecutados: os datasets brutos foram descartados pela política de dados de 2026-12-01 e não existem no host local nem em `oracle-vm`.

## Verificações executadas

| Verificação | Resultado |
|---|---|
| `py_compile` em 29 arquivos da Fase 11 + motor + ferramentas | OK |
| `pytest tests/test_grid_backtester_v2.py tests/test_notebooklm_bridge.py` | 24 passed |
| `pytest tests/test_core_smoke.py` | 2 passed |
| `unittest research.quant_lab.defi.test_onchain_data_engine` | 5 passed |
| `pytest tests/test_phase11_pnl_accounting.py` (novo) | 6 passed |
| `tools_cli.py quant-lab scheduler-status` | OK |
| `tools_cli.py quant-lab financial-audit` | **corrigido: 7/7** (antes 6/7) |

## Achados e correções

### P0 — PnL invertido em posições short (corrigido)

`q14_16_volume_vwap_pilot.py` e `volatility_breakout_3y.py` calculavam:

```python
bar = (1 + prev_pos*gap) * (1 + pos*intrabar) - 1
net = pos * bar - pos*funding - cost*turnover
```

O fator já é o PnL da posição; multiplicar por `pos` de novo invertia o sinal de shorts e anulava o gap na barra que zera a posição. A correção é remover a multiplicação externa. A fórmula foi extraída para `research.quant_lab.stats.signed_bar_pnl(prev_pos, pos, gap, intrabar)` com teste de regressão em `tests/test_phase11_pnl_accounting.py`.

- Artefatos afetados marcados `INVALID_PENDING_RERUN`: `artifacts/q14_16_volume_vwap_pilot.json`, `artifacts/volatility_breakout_3y.json`.
- **Rerun pendente** de reaquisição de dados (ver abaixo).

### P1 — "REDUCED_EXPOSURE_0.5" com dois mecanismos diferentes (corrigido)

Em `q12_multi_regime_wf.py`, treino e controles usavam `leverage=1.5`, enquanto o composto testado usava `exposure_scale=0.5`. O pré-registro define a ação como "reduced exposure applies to newly opened grids only", que corresponde ao `exposure_scale`. Treino, controles e composto agora usam o mesmo mecanismo.

- Artefato `artifacts/q12_multi_regime_wf.json` marcado `INVALID_PENDING_RERUN` (o mapeamento aprendido no arquivo antigo não corresponde à ação aplicada).
- **Rerun pendente** de reaquisição de dados.

### P1 — Cenário 7 da auditoria financeira falhava (corrigido)

`phase10/financial_audit.py` esperava que `monthly_return_pct` igualasse o retorno da janela inteira de 4 dias, mas a janela cruzava dois meses-calendário e o contrato define `monthly_return_pct` como o retorno do **último** mês. A janela curta passou a ficar dentro de um único mês e foi adicionado um caso cross-month que documenta explicitamente a semântica. Auditoria agora passa 7/7 e `artifacts/phase10_financial_audit.json` foi regravado com `all_passed: true`.

### P2 — Funding da perna de hedge no Q11 (corrigido)

Em `q11_complementary_pilots.py`, o hedge BTC é `-hedge`; o funding era subtraído como se a perna fosse long. Corrigido para `fr = pos*f_alt - hedge*f_btc`.

- `artifacts/q11_complementary_pilots.json` recebeu `review_notes`; resultados residuais dependem de rerun.

### P2 — Rótulos e métricas no Q11 (corrigido no código)

- `run_q11.py`: `avg_abs_exposure` agora vem da série de posições, não de `sign(retorno líquido)`.
- `run_q11.py`: chave de custo renomeada para `fee_slippage_per_turnover_unit_bps` com semântica explícita (ida e volta = 2 unidades: 24/36/48 bps). O modelo numérico não mudou.
- `run_q11.py`: comentário afirmava inferência HAC; os p-valores são OLS IID descritivos.
- `q11_intraday_pilot.py`: comentário de custo corrigido para 12 bps por unidade de turnover (24 bps ida e volta).
- `artifacts/q11_results.json` recebeu `review_notes`; o PnL não muda.

## Reaquisição e reruns executados (2026-12-14)

Os datasets brutos haviam sido removidos em 2026-12-01 (`research/knowledge/data-cleanup-and-reacquisition-20261201.md`). Foram reaquiridos via `acquire_phase11_ccxt.py` (26 datasets CCXT Binance spot/USD-M) e `acquire_q14_16_klines.py` (klines 1m Binance Vision), sempre com corte estrito `< 2025-05-30`. O Q14-Q16 usou klines 1m em substituição aos aggTrades brutos: são as mesmas negociações agregadas por minuto (OHLCV, quote volume e VWAP idênticos por definição; `agg_trade_count` difere mas não é usado). Registro: `phase11/q14_16_data_source_amendment_03.json`.

| Rerun | Resultado |
|---|---|
| `q14_16_volume_vwap_pilot.py` | 36 modelos; 27 primários seguem majoritariamente negativos; `family_size=30` via BY |
| `volatility_breakout_3y.py` | BTC `-0,9201%` a.m., ETH `-1,1368%`, SOL `-1,2062%`; `q_by_30` 0,93/0,93/1,00 → sem edge |
| `q12_multi_regime_wf.py` | 4/4 ativos; seletor não venceu o melhor controle em nenhum ativo; mapeamento treinado idêntico ao anterior |
| `q11_complementary_pilots.py` | 8 modelos; todos negativos após a correção do funding do hedge |
| `run_q11.py` | 60 testes de lag, 108 portfólios; rótulos de custo e exposição corrigidos |

Nenhum resultado foi promovido. Os datasets brutos reaquiridos devem ser descartados após esta consolidação.

## Itens menores não corrigidos (documentados)

- `q12_multi_regime_wf.py`: nota do benchmark diz "1.4bp each side", mas o código cobra `2*(6bp+1bp)` no total.
- `config_hash` do freeze nunca é recomputado e não inclui asset/mechanism (dois candidatos compartilham o mesmo hash).
- Ledger experimental do motor tem schema de eventos inconsistente (`open_fill`/`close_fill`/`drain_close` sem campos uniformes).
- `economic_grid_pilot.py` não registra a janela de dados por ativo; ativos usam 410d e 760d.
- `q12_candidate_continuous_regimes.py` lê `BTC_15m.parquet` sem predicado explícito de corte.
- Dead code: `peq`/`ceq` em `q12_btc_candidate_execution_check.py`; atribuição duplicada de `p` em `run_q11.py`.
