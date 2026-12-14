# Continuidade Q12 BTC CAP8 e pilotos Q11

Data histórica exclusivamente anterior a 2025-05-30. Os arquivos, parâmetros congelados, resultados prévios e 288 backtests do checkpoint `q12-candidate-validation-20261130` foram preservados. As configurações de SOL, ETH, BNB e AVAX não foram reotimizadas.

## BTC CAP8 15m 3x nominal

Continua como candidata experimental. O rerun da configuração congelada (`ba8db7bfd4424e52`) sobre o dataset em cache reproduziu **+2,0516% a.m.** exatamente. O teste de execução manteve as decisões da regra congelada, sem otimizar parâmetros.

| Métrica | Resultado |
|---|---:|
| Composto líquido | +2,0516% a.m. |
| Mediana mensal | +0,4361% |
| Melhor / pior mês | +16,5553% / -13,6737% |
| Meses positivos | 56,76% (21 de 37 registros mensais; inclui parciais) |
| Max drawdown | -22,9223% |
| Sharpe / Sortino / Calmar | 0,9087 / 1,2260 / 0,7988 |
| Retorno líquido total / PnL | +101,84% / +509,18 USDT sobre capital inicial 500 USDT |
| Ciclos / 36 meses decorridos | 1.726 / ~47,9 por mês |
| Fees / slippage / funding | 233,6408 / 8,0011 / -0,5683 USDT |
| Exposição em tempo / leverage efetiva média | 82,37% / 0,281x |
| Leverage efetiva máxima / liquidações simuladas | 2,656x / 0 |

### Seeds e execução maker

As 11 seeds preexistentes de `fill_prob=0,70` deram (seed 42–52): **-0,4108%, +0,6190%, -0,0507%, +0,9483%, +0,0824%, +0,9035%, +0,1651%, +0,5629%, -0,0235%, +0,7244%, +0,0664% a.m.** A média é +0,3261%, mediana +0,1651%, pior -0,4108%, melhor +0,9483%; **8/11 (72,7%)** foram positivas. Isso é sensibilidade a um fill Bernoulli não calibrado, não intervalo de confiança nem fills parciais observados.

A config congelada define conversão maker→taker de 0% e fill probability 100% no toque OHLCV, enquanto stops/saídas de risco podem incorrer taker fees. O ledger registra 185,6335 USDT de fees maker e 48,0073 USDT taker. O cenário já executado todo-taker caiu para **+0,1493% a.m.**, diferença de -1,9023 pp em relação ao cenário base. Logo, há dependência material da execução maker; toque OHLCV não comprova fila ou preenchimento integral.

### Duração e normalização mensal

Equity diária reconstruída: 1.096 marcas, de 2022-05-30 a 2025-05-29 UTC; diferença entre timestamps de 1.095 dias. O contrato canônico `tools/metrics.py` gerou 37 registros de calendário: 35 meses completos e dois parciais (maio de 2022 e maio de 2025), cobrindo exatamente 36 meses decorridos. Quatro meses sem atividade ficaram no histórico como retorno zero. A guarda de anualização não foi aplicada; o composto canônico coincide com +2,0516% a.m. Não se descartaram os meses sem operações.

### Controles passivos definidos causalmente

O primeiro semestre não tem histórico prévio suficiente da estratégia e fica sem benchmark comparável. Nos outros cinco semestres, a exposição passiva BTC foi definida antes de cada bloco: (a) leverage efetiva média do semestre anterior; e (b) razão entre volatilidade diária da candidata e BTC nos 180 dias anteriores, limitada a 3x. O BTC passivo inclui funding observado e 14 bps de custo taker round-trip na entrada/saída do bloco. São controles normalizados, não execução exchange-level.

| Bloco | CAP8 contínuo | BTC exposição defasada (x; % a.m.) | BTC risco defasado (x; % a.m.) |
|---|---:|---:|---:|
| 2022-11 a 2023-05 | +2,5746% | 0,386x; +3,4414% | 0,5238x; +4,6288% |
| 2023-05 a 2023-11 | +0,0522% | 0,326x; +1,6476% | 0,4812x; +2,3938% |
| 2023-11 a 2024-05 | +2,6147% | 0,268x; +2,4985% | 0,4772x; +4,3552% |
| 2024-05 a 2024-11 | +5,5914% | 0,283x; +1,7532% | 0,4397x; +2,6631% |
| 2024-11 a 2025-05 | -0,8958% | 0,193x; +0,3010% | 0,3872x; +0,5314% |

CAP8 superou o comparador de exposição apenas no bloco 2023-11/2024-05 e superou o comparador de risco apenas em 2024-05/2024-11. O resultado histórico não se deve interpretar como edge estável frente a BTC passivo ajustado a risco.

### NautilusTrader

NautilusTrader 1.231.0 está instalado, mas não foi usado. Não há adaptador existente para a máquina de estados CAP8, preços de toque, stops e regras de funding deste motor. Uma confirmação exigiria portar a lógica e criaria uma segunda implementação; sem dados de fila/L2 históricos, isso não confirmaria execução maker. Não foi alegada paridade. HftBacktest também não é apropriado sem histórico L2 suficiente.

## Pilotos complementares Q11

Pré-registro fixo: 3 hipóteses, 7 combinações limite, zero busca de parâmetros, dados Binance USD-M 15m e funding já em cache para BTC/ETH/SOL. Sinais usam candles concluídos, entrada no candle seguinte, janela de 4h, funding observado e 12 bps por unidade de turnover. Todos os meses sem trade permanecem na série. Números são históricos exploratórios.

| Piloto | Composto % a.m. | Mediana | Pior mês | Meses + | Max DD | Sharpe | Exposição média | Eventos/trades | Custo* | Funding* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BTC shock→ETH | -4,7021 | -6,0139 | -22,6649 | 24,32% | -84,61 | -1,108 | 12,85% | 845 | -202,80 | -0,92 |
| ETH momentum próprio nos mesmos shocks | -5,0907 | -5,0608 | -31,5471 | 21,62% | -86,76 | -1,199 | 12,85% | 845 | -202,80 | -1,11 |
| ETH residual / beta dinâmica | -12,3700 | -11,2967 | -29,0668 | 0,00% | -99,17 | -5,672 | 12,62% | 830 | -409,36 | +0,56 |
| BTC shock→SOL | -9,5497 | -6,6121 | -62,4103 | 29,73% | -97,16 | -1,670 | 12,85% | 845 | -202,80 | +1,79 |
| SOL momentum próprio nos mesmos shocks | -9,7252 | -6,0984 | -56,2934 | 29,73% | -97,30 | -1,747 | 12,85% | 845 | -202,80 | +1,81 |
| SOL residual / beta dinâmica | -9,7371 | -7,8557 | -35,3878 | 18,92% | -97,30 | -2,339 | 11,44% | 752 | -430,50 | +1,92 |
| BTC shock→BTC direto | -5,0449 | -4,6921 | -16,7142 | 18,92% | -86,21 | -1,680 | 12,85% | 845 | -202,80 | -0,53 |
| BTC somente fins de semana | -1,0832 | -0,8298 | -10,4656 | 35,14% | -35,90 | -0,502 | 28,47% | 156 | -37,56 | -6,43 |

Buy & Hold BTC no mesmo período ficou em +2,7049% a.m.; caixa em 0%. Todos os pilotos ficaram abaixo desses controles. A tabela de custo/funding marca a contribuição aritmética cumulativa por unidade de exposição (não retorno composto da conta), para mostrar a fricção. O piloto de choque gerou 752–845 eventos em três anos e não satisfez a intenção de baixo giro após a regra fixa; não foram buscados limiares alternativos. Os t-tests IID por evento são apenas descritivos e não foram usados para classificar/promover.

**Classificação:** BTC Shock Response, Dynamic Beta/Residual e Weekend Calendar = **EDGE_NOT_DEMONSTRATED** nos pilotos. Cross-Exchange Lead-Lag fica adiado por ausência de dataset multi-venue comparável em cache; Volume Profile fica adiado porque o histórico disponível não fornece L2/volume por preço confiável. Nenhum módulo complementar foi ampliado.

### Cross-Exchange Lead-Lag: piloto posterior registrado

Após o relatório acima, o inventário local mostrou overlap Binance USD-M/KuCoin Futures 4h de aproximadamente seis meses antes do corte. Uma inspeção inicial de cobertura materializou a última linha dos parquets, que continha timestamp posterior a 2025-05-30. Essa leitura de cobertura foi marcada **inválida** e excluída; nenhum desses dados entrou no piloto, nos sinais ou nas estatísticas. O rerun aplica predicados no read do Parquet para `[2024-11-29, 2025-05-30)` e inner join por timestamps idênticos.

O piloto fixo não pesquisou lags: retorno open-to-close da vela 4h concluída na exchange líder dá direção para a vela 4h seguinte na exchange seguidora, com 12 bps por unidade de turnover. Os seis resultados foram negativos após custo: BTC Binance→KuCoin **-27,6784% a.m.**, KuCoin→Binance **-27,6945%**; ETH **-13,7630% / -13,3279%**; SOL **-16,9890% / -18,2262%**. Correlações defasadas foram -0,0450 (BTC), 0,0118 (ETH) e 0,0129 (SOL); os controles de momentum próprio também perderam entre -13,62% e -27,70% a.m. em cinco/seis meses. Frequência de troca e custos dominam o resultado. Funding KuCoin não estava disponível em cache e foi omitido simetricamente; esse resultado não é estimativa completa de rentabilidade perp.

**Cross-Exchange Lead-Lag = EDGE_NOT_DEMONSTRATED.** O intervalo é curto, frequência alta e funding ausente, então não houve aprofundamento. Volume Profile continua adiado: os arquivos disponíveis são OHLCV agregado, sem histórico de trades por nível de preço nem L2 adequado para reconstrução confiável.

## Preservação e execução

- As configurações e resultados de ETH/SOL/BNB/AVAX continuam congelados e preservados; sem novas otimizações.
- Não houve conexão com VM operacional, serviços, banco, dashboard, Shadows ou coortes prospectivas; sem ordens, coleta persistente ou acesso a holdouts.
- Scripts usados: `phase11/q12_btc_candidate_execution_check.py`, `phase11/q11_complementary_pilots.py`. Dados foram somente os parquets em cache.
- Piloto cross-exchange: `phase11/q11_cross_exchange_pilot.py`; o artefato declara o incidente de leitura de cobertura inválida e contém somente as linhas filtradas pré-corte.
- Artefatos completos com históricos mensais e campos canônicos: `artifacts/q12_btc_candidate_execution_check.json` e `artifacts/q11_complementary_pilots.json`.
