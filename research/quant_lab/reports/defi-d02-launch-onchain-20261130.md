# D02 Token Launch e D03/D04 On-Chain — pesquisa de microcapital

**Data:** 30 nov 2026. **Atividade:** piloto histórico de duas coortes Solana, captura prospectiva temporária e análise local de eventos. **Segurança:** chamadas públicas de leitura/cotação; zero carteiras, assinaturas, transações ou capital real.

## Conclusão executiva

- **D01 arbitragem:** status atualizado para `EDGE_NOT_DEMONSTRATED_IN_PILOT`; permanece no catálogo. A amostra anterior não rejeita arbitragem universalmente. Não houve novas cotações D01. Retomar só com dados novos, estados históricos consistentes, simulação atômica ou hipótese econômica materialmente diferente.
- **D02 Solana:** a fonte gratuita entregou duas coortes diárias completas: 73.991 mints únicos. No subconjunto com observação de 24h, o sinal `buyers_first_10s >= 5` associou-se a 3,43% de migração em 24h versus 1,85% na base; no dia de confirmação, 3,41% versus 1,80%. Isso prevê apenas conclusão da bonding curve, não retorno, saída ou lucro. A combinação com bundle baixo e histórico do criador foi pior que a base.
- **Cotação prospectiva:** em cinco minutos, 174 mints únicos passaram pelo feed. Dos primeiros dez pré-selecionados pelo fluxo, sete tinham cotação de ida e volta Jupiter a US$5; os sete retornos mínimos cotados foram negativos (mediana **−US$0,1941**, faixa **−US$0,2085 a −US$0,1026**). Três não tiveram cotação de saída. São quotes sequenciais, sem taxa de rede, fill, ou preço de saída futuro.
- **Decisão econômica D02:** `DATA_INSUFFICIENT_FOR_TRADING_PNL`. Sem trades históricos por mint em resolução adequada, preços executáveis na decisão e saída, ou profundidade/fees ao longo da rota, não é possível calcular retorno líquido, capital mínimo, stop fill, drawdown ou risco de ruína. Não promovo o sinal de compradores como estratégia.
- **D03:** timestamps de migração permitem uma descrição de tempo até evento; não há série de preços/trades pós-evento alinhada, então retorno de evento é N/A.
- **D04:** os campos de criador são contagens de lançamentos/graduations passadas, não desempenho de investimento. O feed não fornece endereços dos primeiros compradores nem histórico de swaps/transfers por carteira; copy-trading e PnL de carteiras são N/A.

## Fontes gratuitas e qualidade observada

| Fonte | Cobertura útil | Limite e decisão |
|---|---|---|
| [pumpdata.fun launch feed e metodologia](https://pumpdata.fun/pump-fun-api) | A resposta diária inclui todos os launches do dia, endereço, criação, criador, histórico anterior do criador, contagem de compradores/share nos primeiros 10s e `migrated_at`. As duas respostas obtidas declararam `complete=true` e contagem recebida igual à declarada. | O feed diário gratuito cobre hoje e os dois dias UTC anteriores; o arquivo bulk histórico é pago. Usamos 2 dias. O provedor afirma obter dados do ledger, mas isso não foi auditado independentemente. A metodologia exclui parte dos trades de Raydium de tokens migrados antes de PumpSwap e launchpads de terceiros. |
| [Pump.fun Developer API oficial](https://docs.pump.fun/scopes/) | Dados de plataforma e rotas públicas conforme autorização da API. | Exige acesso/key para alguns escopos; a própria documentação diz que preços, trades e candles de mercado não fazem parte dessa API. Não usada. |
| [GeckoTerminal](https://api.geckoterminal.com/api/v2) | Pool/pair, candles e trades de DEX; útil após migração se o pool continua indexado. Já usado no piloto D02 anterior para descoberta. | Feed de novos pools não recupera a fase da bonding curve nem garante sobrevivência de pools mortos; 429 observado em chamadas de detalhe no piloto anterior. Não é painel completo de lançamentos. |
| [SolArchive, CC-BY-4.0](https://huggingface.co/datasets/solarchive/solarchive) | Arquivo público de transações, contas e tokens Solana por partição diária, com balances, logs e fees. | Dataset de escala superior a 1T de registros, dados brutos e sem decoder de lançamento no formato necessário. Não baixado nem instalado nesta etapa. |
| [MemeTrans / MELT](https://github.com/git-disl/MELT) | Pesquisa acadêmica e código de features de risco e distribuição. | Amostra inclui tokens que migraram com sucesso; portanto não é universo de lançamentos e não atende nosso teste anti-survivorship. Não usada como resultado primário. |
| [Trenches Forward Capture 2026-08](https://huggingface.co/datasets/Tr4m0ryp/trenches-pumpfun-forward-2026-08) | ~85 mil mints e observações point-in-time. | Licença PolyForm Noncommercial, amostra ~5× enriquecida por proximidade à conclusão, gap de 69h e janela de apenas uma semana. Excluída do backtest deste produto. |
| [Four.meme docs/ABIs comunitários](https://github.com/four-meme-community/fourmeme-docs) | Endereços/ABI BSC e eventos `TokenPurchase`, `TokenSale`, `LiquidityAdded`; existe REST de listagem/status para consulta atual. | Não confirmamos um arquivo gratuito, paginado e completo de histórico launch/trades. Amostra Gecko anterior não substitui o histórico Four.meme. BNB D02 fica `DATA_INSUFFICIENT`; não instalar indexador nem varrer RPC histórico sem verificar limites/custo. |
| [pump-indexer (MIT)](https://github.com/myron-dev/pump-indexer) | Indexador read-only em tempo real de criação/trades Pump.fun para SQLite via `logsSubscribe`. | É captura prospectiva; não fornece arquivo histórico por si só e requer conexão RPC/WebSocket. Não instalado nem deixado como serviço. |
| [Solana Realtime Indexer (MIT)](https://github.com/shaurya35/solana-realtime-indexer) | Pump.fun/PumpSwap, fixtures de 500 transações e arquitetura de backfill por faixa de slots. | Exige Rust/Docker/Postgres e uma fonte RPC para backfill; instalação seria complexidade sem resolver o acesso ao arquivo grátis completo. Não instalado. |
| [Dune Four.meme query pública](https://dune.com/queries/9153843) | Agregados públicos de criações/trades Four.meme em BNB. | Agregado de query não substitui painel token-evento completo nem preços de entrada/saída; não usado quantitativamente. |

Não instalamos dependências nem contratamos API/RPC. O ambiente já tinha Pandas, PyArrow e Polars; os pilotos novos usam biblioteca padrão e adaptadores locais.

## D02 — coorte histórica Solana

### Pré-registro e seleção

O pré-registro [`D02_HISTORY_PREREGISTER_01.json`](../defi/D02_HISTORY_PREREGISTER_01.json) congelou quatro regras antes da extração: pelo menos cinco compradores nos primeiros dez segundos; bundle share ≤15%; pelo menos uma graduação anterior do criador; combinação dos três. Sinal só é considerado disponível em `creation + 10 s`. Amostras: todos os registros dos dias UTC 28 e 29 nov 2026; nenhuma seleção pelo resultado. O registro de campos ausentes, mints sem migração e status de falha permaneceu no arquivo.

A emenda [`D02_HISTORY_AMENDMENT_01.json`](../defi/D02_HISTORY_AMENDMENT_01.json) fixou a fronteira de maturidade em `2026-11-29T19:54:20Z`: inclui apenas tokens que já tinham 24h observáveis. Migração após `creation + 24 h` conta como não migrado nesse horizonte. O dia 28 é a coorte de descoberta; o trecho elegível do dia 29 é a confirmação descritiva com as mesmas regras, sem ajuste de thresholds.

### Cobertura e integridade

| Data de criação | Mints completos | Migrações observadas no feed | Parcela no feed | Elegíveis 24h | Migrações ≤24h |
|---|---:|---:|---:|---:|---:|
| 2026-11-28 | 37.751 | 710 | 1,881% | 37.751 | 710 |
| 2026-11-29 | 36.240 | 642 | 1,772% | 28.924 | 522 |
| **Total** | **73.991** | **1.352** | **1,827%** | **66.675** | **1.232** |

Nos 7.316 launches excluídos da análise fixa de 24h ainda não havia 24h de observação no instante da extração; permanecem preservados na coorte integral. Os 73.991 mints são únicos. Os três campos usados nos sinais não têm nulos; nenhum timestamp de migração precede a criação.

### Resultado dos sinais, horizonte de migração 24h

| Regra congelada | Cobertura da coorte elegível | Migrou ≤24h | Diferença vs base |
|---|---:|---:|---:|
| Todas as launches | 66.675 | 1,848% | — |
| ≥5 compradores nos 10s iniciais | 22.612 (33,91%) | 3,427% | +1,580 pp |
| Bundle share ≤15% | 57.185 (85,77%) | 0,761% | −1,087 pp |
| Criador com ≥1 graduação anterior | 33.495 (50,24%) | 1,645% | −0,203 pp |
| Combinação dos três | 8.724 (13,08%) | 1,284% | −0,564 pp |

**Confirmação temporal:** no dia 29, a base foi 1,805%; ≥5 compradores deu 3,410% (8.856 sinais; 302 migrações; +1,605 pp). A combinação dos três ficou em 1,293%, abaixo da base. No conjunto comprador ≥5, **96,57%** não migraram até 24h. Intervalos de Wilson de 95% constam no JSON e não são intervalos de PnL.

Interpretação permitida: participação inicial mais alta contém associação repetida com migração em 24h neste feed. Interpretação proibida: isso demonstra retorno positivo, segurança, possibilidade de saída ou vantagem de trading. Em 24h o evento de migração não mede peak/close; a amostra não contém preço de decisão aos 10s, curva de execução, posição de inventário, preço de saída nem custo de transações falhas. As taxas de migration também dependem de right-censoring e da integridade temporal do provedor.

## Piloto prospectivo — cotações imediatas

Pré-registro: [`D02_PROSPECTIVE_PREREGISTER_01.json`](../defi/D02_PROSPECTIVE_PREREGISTER_01.json). A captura temporária durou 300s, em 10 polls espaçados ~30s, sem processo persistente. Observou 174 mints únicos e, pela regra congelada, tentou cotar os primeiros dez. Para cada mint: USDC de $5 → token; usa `otherAmountThreshold` como entrada da perna de venda; PnL reportado pelo threshold de saída.

| Resultado | Contagem / valor |
|---|---:|
| Ciclos cotados nas duas pernas | 7 de 10 |
| Entrada cotada, sem saída cotada | 3 de 10 |
| PnL no threshold de saída | 0 de 7 positivos |
| Mediana do PnL bruto cotado | −$0,194082 em $5 |
| Melhor / pior | −$0,102639 / −$0,208475 |
| Custo de rede / fill confirmado | N/A / 0 |

Os dez registros não tinham `buyers_first_10s` nem bundle share na resposta prospectiva. A API retornou `X-Data-As-Of: 2026-11-30T04:44:34Z` e `X-Live-As-Of: null`, apesar de a feed retornar mints do intervalo corrente. Esse desalinhamento de freshness exige confirmação da semântica/relógio do provider antes de usar os sinais ao vivo. Os sete quotes negativos não substituem uma simulação de execução e não dizem se a estratégia de segurar por minutos/horas/dias ganharia ou perderia.

## D03 — evento de migração

O piloto pré-registrado [`D03_EVENT_PREREGISTER_01.json`](../defi/D03_EVENT_PREREGISTER_01.json) validou consistência de timestamps e tempo de criação até migração, sem filtrar por preço. Entre 1.352 eventos observados, atraso mediano foi **155,5 s**, p90 **1.572,2 s** (~26,2 min), p99 **23.160 s** (~6,43 h) e máximo **66.745 s** (~18,54 h). A resolução é em segundos; a captura não fornece o primeiro preço executável no evento nem reação após ele. Retorno condicional de listagem/migração: **N/A**.

## D04 — inteligência de carteiras

Campos point-in-time disponíveis: endereço do criador, lançamentos anteriores, graduações anteriores, intensidade de lançamentos em 24h e intervalo desde o lançamento anterior. O sinal de criador com graduação anterior não superou a base de migração; isso não é medida de lucro do criador. A lista dos primeiros compradores contém contagem/share, mas não suas carteiras. Sem trades e transferências por endereço não é possível reconstruir inventory-aware PnL, distinguir airdrops/transferências de swaps, medir holding time, concentração de ganhos ou decidir se um sinal de carteira estaria disponível sem lookahead. Status: [`D04_WALLET_INTELLIGENCE_STATUS.json`](../defi/D04_WALLET_INTELLIGENCE_STATUS.json) — `DATA_INSUFFICIENT_FOR_SMART_MONEY_COPY_TEST`.

## Métricas de investimento e risco

| Métrica pedida | Resultado |
|---|---|
| Retorno líquido composto mensal / últimos 30 dias | N/A — não há série de trades nem carteira simulada |
| Expectativa, mediana de PnL, win rate, Profit Factor, drawdown | N/A para estratégia; os sete quotes imediatos são probes selecionados pelo fluxo, não carteira de backtest |
| Múltiplos, perdas totais, concentração nos maiores vencedores | N/A — `not migrated` não pode ser convertido em perda total sem valor de saída/inventário |
| Tamanhos US$5/10/25/50/100 e entradas/saídas por minutos/horas/dias | Apenas US$5 em quotes prospectivos de ida e volta; demais dimensões N/A sem paths executáveis |
| Capital mínimo, uso/reutilização, risco de ruína | N/A |
| Risco de venda | 3/10 sem cotação de venda na captura; não classificar como honeypot com uma consulta |
| Fees, impacto, latência e falha | Jupiter quote incorpora fee/impact previstos em amounts; network gas/fill/latência de inclusão N/A; latência HTTP está nos logs |
| Filtros de fraude | Bundle-share é proxy incompleto; autoridade de mint/freeze, concentração real, carteiras relacionadas, restrições/honeypot e remoção de liquidez não foram verificadas |

`tools.metrics.compute_monthly_return_metrics` foi chamado com série vazia no teste focal; retorno mensal composto e últimos 30 dias permaneceram N/A. Nenhum ganho extremo foi retirado de resultados; não há série para fazer exclusão diagnóstica de outliers.

## Artefatos e reprodução

- Pré-registros/status: `research/quant_lab/defi/D01_STATUS.json`, `D02_HISTORY_PREREGISTER_01.json`, `D02_HISTORY_AMENDMENT_01.json`, `D02_PROSPECTIVE_PREREGISTER_01.json`, `D03_EVENT_PREREGISTER_01.json`, `D04_WALLET_INTELLIGENCE_STATUS.json`.
- D01 segue no catálogo Quant Lab (`DEFI_ARBITRAGE_D01`) com status `EDGE_NOT_DEMONSTRATED_IN_PILOT`, condição de retomada e sem nova amostragem.
- Código: `research/quant_lab/defi/d02_launch_history_pilot.py --offline` recalcula os diagnósticos das coortes armazenadas sem rede; `d03_event_migration_pilot.py` calcula tempos do evento; `d02_prospective_quote_pilot.py` implementa uma janela limitada, mas só deve ser executado quando outro piloto prospectivo for autorizado/pré-registrado.
- Dados integrais: `research/quant_lab/artifacts/defi/d02_pumpfun_launch_cohorts.jsonl.gz` (73.991 linhas); resumo JSON, evento D03 e quotes prospectivos em `research/quant_lab/artifacts/defi/`.
- D01 não foi consultado de novo. VPS, Grid Expert, Shadows, dashboard, banco, staging e coortes TSMOM ficaram intocados; sem commit e sem sincronização.
