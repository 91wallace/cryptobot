# Catálogo Consolidado de Estratégias & Portfólio Experimental (Somente Leitura)

## Camadas Operacionais Separadas
- `PAPER_TRADING_LIVE`: Grid Expert (`GE_DYNAMIC_CAP8`, SOL/USDT:USDT, Oracle VM `grid-paper-runner.service`).
- `PROSPECTIVE_OBSERVATION`: 15 coortes TSMOM (`TSM-A`, `TSM-B`, `TSM-C` + exposições `1.0x/0.5x/0.25x` + 6 controles).
- `BACKTEST_HISTORICAL`: Validação Dev+Val (<= `2025-05-29`) em NautilusTrader nativo e VectorBT.

## Candidatas Preservadas e Estratégias Arquivadas

| ID / Família | Ativo / Mercado | Config / Hash | Status |
|---|---|---|---|
| `GRID_EXPERT` | `SOL/USDT:USDT` | `GE_DYNAMIC_CAP8` (v15.0.0, 11 Shadows) | `LIVE_PAPER_ORACLE_VM` |
| `TSM-A` | `SOL` Spot `1d` | `TSM01_CLASSIC L=30` (`246074d1fdd93670`) | `FROZEN_PROSPECTIVE_PENDING` |
| `TSM-B` | `BTC` Spot `1d` | `TSM01_CLASSIC L=365` (`a17e135e4f334065`) | `FROZEN_PROSPECTIVE_PENDING` |
| `TSM-C` | `SOL` Perp `1d` | `TSM03_VOL_SCALING L=30 Vol10%` (`654e280fa939d4e3`) | `FROZEN_PROSPECTIVE_PENDING` |
| `Q05_FUNDING_CARRY` | ETH/SOL/BTC | `CARRY_MA21_THR1.0bps` | `ARCHIVED_ECONOMICALLY_UNATTRACTIVE` |
| `Apex Dinamics / Fimathe` | SOL/BTC | Arquivadas pré-Fase 5 | `ARCHIVED` |
| `Q08_A_TRADE_FLOW` | BTC/ETH/SOL | 210 + 17 confirmatórias E0–E4 | `CLOSE_Q08_A_NO_ECONOMIC_EDGE` |
| `Q08_B_ORDER_BOOK_L2` | BTC/ETH/SOL | Coletor L2 validado (~2.2 GB/d) | `DATA_INSUFFICIENT` |
| `Q09_DERIVATIVES_POSITIONING` | BTC/ETH/SOL/BNB | 264 ativas + 24 Q09-09 | `EDGE_NOT_DEMONSTRATED` |
| `Q10_BROAD_UNIVERSE_MOMENTUM` | 76 Spot 1d | 66 ativas (`N=15,30,50`, `W/M`) | `EDGE_NOT_DEMONSTRATED` |

## Módulos Complementares Opcionais (Fase 11+)

Os módulos abaixo são ferramentas de investigação sob demanda, não uma fila obrigatória nem novas dependências. Selecionar somente quando um resultado Q11/Q12 indicar uma pergunta econômica concreta; começar pelo piloto simples e barato, reutilizar dados/motores existentes, pré-registrar orçamento e controle de multiplicidade, e manter o corte histórico em `2025-05-29`. Resultados históricos seguem exploratórios. Não acessar holdouts selados.

| Módulo | Método inicial | Gatilho econômico | Estado |
|---|---|---|---|
| Regime Switching | Regras causais observáveis | Instabilidade consistente entre regimes | Opcional, não rodado em lote |
| Hidden Markov Model | Poucos estados, somente após baseline simples | Regimes observáveis insuficientes | Opcional, não rodado em lote |
| BTC Shock Response | Estudo de eventos pré-especificado | Resposta condicional estável no Q11 | Opcional, não rodado em lote |
| Dynamic Beta | Beta rolling causal contra beta fixo/momentum próprio | Evidência preditiva incremental Q11 | Opcional, não rodado em lote |
| Calendar Anomalies | Poucos efeitos UTC pré-especificados + FDR | Periodicidade residual | Opcional, não rodado em lote |
| Meta-Labeling | Filtrar sinal primário congelado | Sinal primário positivo antes dos custos | Opcional, não rodado em lote |
| Volume Profile | Aproximação OHLCV, sem alegação L2 | Concentração recorrente de inventário | Opcional, não rodado em lote |
| Cross-Exchange Lead-Lag | Retornos alinhados por venue, fee e latência | Q11 sobrevive custos numa venue | Opcional, não rodado em lote |
| Volatility Breakout | Breakout causal de volatilidade realizada | Regime suspenso concentra perdas de grid | Opcional, não rodado em lote |
| Dynamic Strategy Allocation | Alocação simples e limitada | Duas estratégias qualificadas independentemente | Opcional, não rodado em lote |
| Kalman Filter | Beta/estado causal contra OLS rolling | OLS instável e valor incremental plausível | Opcional, não rodado em lote |

**Prioridade atual:** Q11 segue sem edge líquido demonstrado. Q12 tem uma hipótese de suspensão por ATR regime com `+4,5915% a.m.` histórico exploratório, mas exposição/ciclos não são equivalentes e o motor não está reconciliado com Paper Runner v15. Portanto, apenas a confirmação simples da candidata Q12 merece prioridade; HMM/Kalman/meta-labeling/portfolio allocation permanecem gated pelos gatilhos acima.

### Atualização do piloto Q12 (2026-11-30)

Foi executada uma divisão temporal pré-corte da regra congelada `ATR14/close > quantil causal 80% das 96 barras anteriores => STANDBY`, sem nova busca de parâmetros. No bloco inicial (`2024-10-31..2025-01-31`), filtro: `+5,8573% a.m.`, retorno `+17,13%`, DD `-8,67%`; referência: `-8,7109% a.m.`, retorno `-25,44%`, DD `-25,79%`. No bloco final (`2025-02-01..2025-05-29`), filtro: `+2,9204% a.m.`, retorno `+7,97%`, DD `-23,81%`; referência: `+7,4191% a.m.`, retorno `+27,27%`, DD `-5,68%`. O filtro aumentou ciclos e custos nos dois blocos (149/240 ciclos; fees US$2,47/US$4,54, contra 81/113; fees US$1,71/US$1,64) e teve funding de `-US$0,61/-US$0,17`. Classificação atual: **`INCONCLUSIVE_NOT_INCREMENTAL_ROBUST`**; não promover. A execução segue condicionada ao motor experimental e a um só ativo, sem paridade Paper Runner e sem exposição/frequência equivalentes.

O Q11 intraday gratuito via CCXT avaliou BTC/ETH/SOL em spot/perp, 1m (14d) e 5m/15m (60d), 180 combinações controle/sinal, com 12 bps por turnover. Não houve teste de lag 5m/15m com BH `q <= 0,10` (`q_min=0,2445`), e as regras de troca por sinal foram fortemente negativas após custos. Classificação: **`EDGE_NOT_DEMONSTRATED_UNDER_PILOT`**. Q13 permanece não iniciado. Resultados: `research/quant_lab/artifacts/q11_intraday_pilot.json` e `q12_regime_recenter_pilot.json`.

### Adaptive Multi-Regime Grid Walk-Forward (2026-11-30)

Foi pré-registrado um orçamento de quatro ações congeladas (`CAP8`, `ATR_P80_SUSPEND`, `REDUCED_EXPOSURE_0.5`, `CASH`) mais um seletor, uma divisão cronológica treino/teste e nenhum sweep de thresholds. CCXT forneceu 15m perp de BTC/ETH/SOL/BNB, 2024-10-02 a 2025-05-29; os quatro caches passaram integridade OHLCV (0 gaps/duplicatas/NaNs). O mapa de ações foi aprendido apenas no primeiro bloco e congelado no bloco posterior; as trocas para `STANDBY` drenam inventário pelo motor e a exposição reduzida altera somente novas grades.

Retorno composto mensal líquido no bloco teste (`2025-01-30..2025-05-29`): BTC seletor `+0,2646%` vs CAP8 `+6,1738%`; ETH seletor `0,0000%` vs ATR p80 `+11,7029%`; SOL seletor `0,0000%` vs meia exposição `+5,5254%`; BNB seletor `-4,9108%` vs Buy & Hold `+0,8204%` (cash `0%`). O seletor não venceu o melhor controle em nenhum ativo. Drawdown do seletor foi BTC `-15,20%`, ETH `-26,47%`, SOL `-27,77%`, BNB `-25,26%`; fees US$31,91/12,93/11,55/45,23 e funding US$+0,98/+0,08/+0,17/−2,15, respectivamente. Classificação: **`EDGE_NOT_DEMONSTRATED`**; regra congelada não promovida. Estatísticas mensais completas, exposição, ciclos, seleção por estado e benchmarks estão em `research/quant_lab/artifacts/q12_multi_regime_wf.json`.

Limitação: validação histórica exploratória sobre um único corte e motor OHLCV experimental, sem paridade Paper Runner v15, fills L2 nem confirmação prospectiva. A política usa treinamento por médias condicionais de regime com quatro ações, portanto permanece sensível à amostra; o resultado negativo encerra este seletor específico sem justificar HMM ou Meta-Labeling neste momento.

## Portfólio Experimental Teórico (Modo Somente Leitura — NÃO APROVADO)

- **Classificação:** `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` (`real_capital_authorized=False`)
- **Correlação diária histórica Dev+Val SOL vs BTC:** `0.7335`
- **Alerta de Concentração:** Grid Expert, TSM-A, and TSM-C all trade SOL (SOL-BTC Dev+Val daily corr=0.7335); BTC (TSM-B) provides primary cross-asset diversification, but combinations remain inconclusive pending prospective validation.

| Combinação Pré-Registrada | Pesos | Concentração SOL | Diversificação BTC | Status |
|---|---|---:|---:|---|
| `PORT_THEOR_A_GRID_TSMB` | `{'GRID_EXPERT_SOL': 0.7, 'TSM-B_BTC': 0.3}` | 70% | 30% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
| `PORT_THEOR_B_GRID_TSM_BAL` | `{'GRID_EXPERT_SOL': 0.6, 'TSM-B_BTC': 0.2, 'TSM-A_SOL': 0.1, 'TSM-C_SOL': 0.1}` | 80% | 20% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
| `PORT_THEOR_C_TSM_TRIO` | `{'TSM-B_BTC': 0.4, 'TSM-A_SOL': 0.3, 'TSM-C_SOL': 0.3}` | 60% | 40% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
