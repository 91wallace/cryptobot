# CryptoBot DeFi D01/D02 — piloto econômico

**Data da amostra:** 30 nov 2026 (UTC). **Classificação:** cotações públicas sequenciais e snapshots de pools; nenhuma transação executada, assinada ou transmitida. Os valores abaixo não são evidência de rentabilidade futura.

## Resultado executivo

Nenhum ciclo D01 ficou positivo após o modelo conservador aplicado nesta amostra. Solana: 7 ciclos agregados, 35 ciclos restringidos a uma venue e 80 ciclos DEXDEX entre pools distintos; nenhum retorno cotado foi positivo. BNB Chain: ciclos de ida e volta, stablecoins, triângulos, tiers de fee e cross-venue também não tiveram lucro líquido positivo após gas estimado. Como os resultados são snapshots breves, não existe base para retorno mensal, capital mínimo viável ou duração de oportunidade: **N/A**.

D02 detectou 20 pools recém-criados por rede e preservou a coorte observada. Três tokens por rede tiveram uma checagem ilustrativa de entrada/saída a US$5: nenhuma ida e volta positiva antes dos custos de rede/gas; um pool BSC reverteu/ não tinha rota de entrada. Isso não é backtest: a lista da API é apenas uma janela de descoberta e não reconstrói lançamentos malsucedidos ao longo do tempo.

## D01 — Arbitragem

### Solana

Fonte de rota: endpoint de cotação Jupiter, com filtro por venue para diagnóstico. Foram testados SOL→USDT→SOL nos notional de US$5, 10, 25, 50, 100, 250 e 500, usando o `otherAmountThreshold` da compra como quantidade da segunda perna e o `otherAmountThreshold` da venda como retorno conservador. O nível de slippage da cotação foi 50 bps. Fees e impacto reportados pela rota ficam incorporados no valor recebido e não foram deduzidos novamente.

| Capital | PnL cotado conservador antes de rede | Limite após 2 fees base de assinatura* |
|---:|---:|---:|
| $5 | -$0.050200 | -$0.050906 |
| $10 | -$0.099994 | -$0.100700 |
| $25 | -$0.250428 | -$0.251134 |
| $50 | -$0.502071 | -$0.502777 |
| $100 | -$1.005026 | -$1.005732 |
| $250 | -$2.434848 | -$2.435554 |
| $500 | -$4.912104 | -$4.912810 |

*O custo-base de duas transações foi estimado em 10.000 lamports, cerca de US$0.000706 no preço SOL observado. É apenas um limite inferior de custo de uma execução em duas transações; prioridade, compute, falhas e custo de inclusão não estão contabilizados. A amostra RPC de 150 valores de prioridade teve p90 observado zero, o que não garante prioridade gratuita nem inclusão.

Os 35 ciclos de ida e volta restritos às venues Raydium CLMM, Orca Whirlpool, Meteora DLMM, Raydium e Orca V2 tiveram 35 cotações de duas pernas, zero PnL bruto positivo e faixa conservadora de -$9.275682 a -$0.050960. A matriz DEXDEX continha 80 pares de cotações com IDs de pool distintos; zero PnL positivo. O melhor por tamanho foi -$0.049811 em $5, -$0.260702 em $25, -$1.041308 em $100 e -$5.405216 em $500. Alguns filtros de venue retornam rotas agregadas com mais de um pool; os IDs foram registrados e pares sobrepostos não são contados como independentes.

Todos os 7 ciclos agregados foram observados em slots diferentes entre pernas. Na matriz DEXDEX, slots também diferem. Cada cotação consulta estado pré-trade: o output recebido é encadeado como entrada, mas reservas não são mutadas após a primeira perna. Portanto, são **ciclos de cotação conservadores**, não simulação atômica. Não houve cotação positiva; logo não foi promovido teste de transação construída/simulada. Duração da oportunidade, sucesso de inclusão e concorrência MEV: N/A.

### BNB Chain

As leituras foram feitas via Quoter V2 por `eth_call`, com referências de bloco e cotação de gas. A quantidade retornada por cada perna foi passada integralmente à próxima; AMM fee já está refletida no `amountOut`, e somente o gas estimado foi subtraído. Quoter calls independentes não alteram estado. As chamadas usam tag `latest`, podendo observar blocos diferentes, e não produzem simulação de estado mutável em uma transação.

| Família | Cotações completas | Positivas após gas estimado | Melhor PnL líquido cotado |
|---|---:|---:|---:|
| PancakeSwap ida e volta por tier | 28 | 0 | -$0.006089 |
| USDT/USDC ciclo stablecoin | 14 | 0 | -$0.007741 |
| WBNB→USDT→USDC→WBNB | 6 | 0 | -$0.011039 |
| Cross-pool, fee tiers distintos | 48 | 0 | -$0.008986 |
| PancakeSwap↔Uniswap | 7 | 0 | -$0.006541 |

Os Quoter V2 oficiais usados foram PancakeSwap (`0xB048…5997`) e Uniswap (`0x78D…3077`), e os endereços/tokens constam no script e nos registros. A comparação cross-venue usa pools independentes; tiers distintos na mesma venue representam pools potencialmente diferentes, mas a existência/estado de cada par depende do sucesso do quoter naquele snapshot. A arbitragem triangular foi executada em duas combinações de fee tier e três tamanhos ($5, $100 e $500). Não foi feita arbitragem CEXDEX ou cross-chain neste piloto.

## D02 — Descoberta de novos pools

GeckoTerminal `new_pools` forneceu 20 pools por rede nesta janela; a ordem observada foi preservada e os três primeiros exemplos de cada rede foram enriquecidos, sem seleção retrospectiva por retorno. Os testes de microcapital foram snapshots de cotações, não compras.

| Rede | Coorte observada | Exemplos enriquecidos | Ida e volta cotada | Resultado observado |
|---|---:|---:|---:|---|
| Solana | 20 | 3 | 3 | -$0.146121, -$0.146130 e -$0.115065 em $5, antes de fee de rede |
| BNB Chain | 20 | 3 | 2 | -$0.026495 e -$0.038254 em $5, antes de gas; um sem rota/reversão na entrada |

Os três tokens Solana obtiveram cotações Jupiter de entrada e saída; os três exemplos BNB eram pools em Four.meme/PancakeSwap. Falha de rota ou revert não classifica token como fraude/honeypot. O RPC direto foi usado para metadados básicos e consulta read-only de rota Pancake V2. Algumas chamadas de detalhe do indexador sofreram HTTP 429; contagem de compradores e carteiras ficou N/A.

Não foi possível reconstruir historicamente bonding curves, migrações, titulares e autoridades de mint/freeze, carteiras do criador, vendas não executáveis ou tokens que perderam 100%. Logo, o protocolo anti-survivorship está registrado para o futuro, mas a atual amostra não é um backtest de coorte completa e não permite avaliar momentum, smart money, saídas parciais, falsos positivos de segurança ou dependência de outliers.

## Métricas e limites

`tools/metrics.py` foi reutilizado para conferir o resultado vazio de série de retornos: retorno líquido composto mensal e últimos 30 dias são **N/A**, em vez de anualizar snapshots. Também são N/A: capital mínimo economicamente viável, giro/reutilização de capital, exposição média, expectativa por operação confirmada, taxa de sucesso de transação, slippage realizado, duração das oportunidades e risco de ruína. A lista de tamanhos foi cotada em D01 nos sete níveis pedidos; a capacidade observada não implica que esse capital seria executável no mesmo estado.

| Risco/limite | Estado neste piloto |
|---|---|
| Taxas de swap / price impact | refletidos nas cotações dos agregadores/Quoter; não subtraídos outra vez |
| Gas BNB | custo estimado via gas units do quoter e gas price; não é recibo de transação |
| Solana rede | duas fees base apenas como limite inferior; prioridade/inclusão incertas |
| Estado consistente/atomicidade | não disponível para o caminho executado; chamadas independentes |
| Latência e oportunidade | latências de API guardadas em JSON; duração econômica N/A |
| MEV, falhas e concorrência | não modelados; nenhuma transação submetida |
| Observação mensal | amostra curta; sem extrapolação de rentabilidade mensal |

## Reprodutibilidade e operação

- Pré-registros: `research/quant_lab/defi/D01_PREREGISTER.json`, `D01_SIMULATION_AMENDMENT_01.json`, `D02_PREREGISTER.json`.
- Implementações: `research/quant_lab/defi/` (clientes públicos limitados, Jupiter, BNB Quoter V2, discovery e agregação).
- Dados: `research/quant_lab/artifacts/defi/*.jsonl`; resumo: `d01_d02_economic_summary.json`.
- Verificações: compilação focal dos módulos e asserts de decodificação ABI, encadeamento de montantes e métricas N/A. Nenhuma transação real, chave ou carteira foi usada.
- VPS, Grid Expert, Shadows, dashboard, banco operacional e coortes/holdouts TSMOM não foram modificados; nenhum arquivo foi sincronizado à VPS. Não houve commit para preservar o staging compartilhado.

## Referências técnicas primárias

- [Solana — fees, signature e priority fee](https://solana.com/docs/core/fees)
- [Jupiter Developers — API e limites](https://dev.jup.ag/docs/ultra)
- [PancakeSwap — trading agents e Quoter](https://docs.pancakeswap.finance/trading-tools/building-trading-agents-on-pancakeswap-v3)
- [BNB Chain — JSON-RPC endpoints públicos](https://docs.bnbchain.org/bnb-smart-chain/developers/json_rpc/json-rpc-endpoint/)
- [GeckoTerminal — API](https://api.geckoterminal.com/docs/index.html)
- [Pump.fun — API de leitura e acesso](https://docs.pump.fun/getting-started/)
