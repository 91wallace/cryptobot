# Apex Dinamics - Pesquisa H1 consolidada e arquivamento

**Status: ARQUIVADA (sem edge demonstrado).** Dezembro/2026.
**Escopo:** adaptação da estratégia M5 (`STRAT_APEX_DINAMICS_V1`) para H1.
**Referências de código:** documentação `4e03b3b`, funil/ablação `f8664be`, variantes multiativo `0c6f799`.
**Origem dos números:** relatórios JSON/MD gerados pelo `h1_research.py` no harness (SOL, 360 dias, KuCoin Futures, parâmetros live). Candles brutos descartados conforme a política de dados.

## 1. Conclusão

Nenhuma configuração H1 testada demonstrou vantagem estatística após custos. O critério foi fixado antes dos resultados e não foi atendido: IC95% da expectância em R do SOL excluindo 0, p_holm < 0,05 e expectância positiva em pelo menos 3 de 4 ativos. Nenhum parâmetro experimental deve ir para produção.

Isto significa **ausência de evidência com este poder estatístico**, não prova de edge nulo.

## 2. Diagnóstico dos gargalos (H1, SOL, 360d)

- 8.639 candles -> 178 rompimentos com estrutura válida.
- Rejeição sequencial: KER 24 (13,5%), `MAX_STOP_PCT` 88 (49,4%) -> 66 sinais.
- O baseline do engine executou 35 trades (diferença explicada por estado: posição aberta, circuit breaker, ordens limit não preenchidas ou expiradas).
- Os contadores `vetoed_*` do engine contam **barras**, não eventos; não servem como funil de sinais.
- Gargalo dominante: `MAX_STOP_PCT` de 1,5%, calibrado para M5, rejeita metade dos rompimentos em H1.

## 3. Inconsistências e erros encontrados

1. Stop `fora_caixinha` é simétrico ao alvo_1 -> R:R = 1,0 sempre; o gate de R:R (>= 0,9) nunca rejeita.
2. O stop P90 (2,052%) substitui o stop do sinal na execução; `MAX_STOP_PCT` valida um risco que não é o real.
3. Em modo APEX o dimensionamento ignora o stop; `RISCO_POR_TRADE_PCT` fica sem efeito.
4. Parâmetros declarados e não usados: `amplitude_max_pct`, `usar_filtro_50`, `atr_filtro_ativo`.
5. `PERDA_DIARIA_MAX_PCT`: default 3,0 no `main.py` contra 30 no documento e no backtest.
6. `run_buy_and_hold` amostra a cada 288 barras mesmo em H1 (Sharpe do B&H inválido).
7. `atr_med_s` usa janela fixa `288*14` (escala M5).
8. Auditor de dados do backtest 30d reportou `gap_bars=719` (timeframe incorreto na chamada).
9. `funding_net_usdt = 0` com `use_funding: true` em execuções iniciais (mapa vazio ou timestamps sem casar).
10. Modelo de preenchimento padrão `F0_optimistic_touch` (otimista).
11. Escalas temporais herdadas de M5: reteste de 4 candles (4h em H1) e circuit breaker de 6h (6 candles).

## 4. Impacto dos filtros

- **Contrafactual (stop e alvo estruturais de 1R):** eventos rejeitados por `max_stop` tiveram R ~ 0,00 contra -1,02 dos aceitos; por KER, -0,02 contra -0,49. Ou seja, **os filtros não demonstraram proteção**. ICs largos e modelo de saída diferente do P90 real; o R dos sinais finais (-1,13) está inflado pelo custo fixo sobre stops pequenos. Inconclusivo.
- **Ablação (SOL):** 36 variantes, nenhuma sobrevive a Holm (p ajustado = 1,0). Pior: `max_stop=4` (-32,9%), `pivo=3` (-35,1%), `pivo=2` (-17%).
- **Remoção das proteções (multiativo, 13 variantes pré-declaradas, 4 ativos):** `sem_protecoes` no SOL expR -0,0163 contra -0,0213 do baseline, 102 trades, net -9,94% (A1: -1,86%). Remover proteções aumenta trades sem melhorar a expectância.
- Circuit breaker não foi acionado na amostra (`cb_off` idêntico ao baseline): proteção não testada.

## 5. M5 vs H1 (360 dias, mesmos custos)

| | M5 | H1 |
|---|---:|---:|
| Retorno líquido | -61,11% | -3,66% |
| Drawdown máximo | -68,73% | -10,91% |
| Trades | 497 | 35 |
| Win rate | 70,62% | 48,57% |
| Expectância (R) | -0,049 | -0,021 |
| Profit factor | 0,784 | 0,912 |
| Taxas | 368,35 USDT | 44,11 USDT |
| Buy & hold | -56,04% | -56,13% |

No M5, o payoff de 0,326 exige win rate de ~75% para empatar antes de custos; o observado foi 70,6%.

## 6. Candidatos H1 e resultados fora da amostra

Nenhum candidato. Variantes pré-declaradas (expR no SOL; ativos positivos em 4): `p90_stop3.0` +0,0906 (1/4), `p90_trig1.5` +0,0175 (3/4), `ker_off` -0,0084 (2/4), `base_ref` -0,0213 (1/4), `stop_2.5` -0,1115 (2/4). Todos com IC95% cruzando 0 e p_holm = 1,0.

Walk-forward (SOL): OOS concatenado da configuração selecionada n=47, R médio -0,147 (IC -0,390..0,103). Holdout final n=7, R +0,286 (IC cruza zero; amostra sem valor inferencial).

## 7. Robustez e overfitting

- Todos os expR de variantes ficam entre -0,11 e +0,09: compatível com distribuição sem edge.
- Com 4 ativos, ~31% das variantes sem edge teriam >= 3 ativos positivos por acaso; observadas 2 de 13.
- Poder estatístico: seriam necessários ~445 trades para detectar 0,10R e ~112 para 0,20R; a amostra tem dezenas por ativo.
- Resultados condicionais a um regime de forte baixa (B&H ~ -56%).

## 8. Recomendação

1. Não promover nenhuma configuração H1 para paper nem produção.
2. Arquivar a linha H1 e esta estratégia; reabrir só com nova hipótese estrutural e amostra maior.
3. Antes de qualquer retomada, tratar a configuração M5 (-61% em 360d com 368 USDT de taxas) como risco principal.

## 9. Limitações e dados ausentes

- Não testados: arquitetura H1 estrutural com execução em M5/M1; normalização de stop e amplitude por ATR; M1 intrabar.
- Pendente de confirmação: correção do funding no backtest; modelo de fill conservador (F1/F2) como padrão.
- Um único regime de mercado, 360 dias, 4 ativos correlacionados.
- Contrafactual do funil usa saída estrutural, não a P90 do live.

## 10. Reprodução

`python archived/apex_dinamics/backtests/h1_research.py all --days 360` e `variants --variants-file configs/variants_h1_v2.json` por ativo. Requer nova aquisição via CCXT (candles brutos não são versionados).
