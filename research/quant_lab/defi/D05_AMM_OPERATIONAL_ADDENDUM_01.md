# D05 AMM — Adendo Operacional 01

**Estado:** definição operacional Caminho A preparada; coleta econômica não iniciada. Este arquivo não altera o pré-registro base nem suas hipóteses.

## 1. Proveniência e hashes

| Item | Valor |
|---|---|
| Pré-registro base | `research/quant_lab/defi/D05_AMM_PROSPECTIVE_PREREGISTER_01.json` |
| SHA-256 do pré-registro base | `986bf6b9cbb5f75ebc5029ee7110406814a46856a04492c1b8a8e48c073e4800` |
| Commit base inspecionado | `93610e4bba3bdda7be549f9752f94cfb8f95d504` |
| SHA-256 deste adendo | Calculado após congelar o conteúdo; valor deve ser registrado externamente no manifesto de execução e na revisão final. |

Calcular o SHA-256 do adendo depois da última edição e copiá-lo para o manifesto da execução. Não inserir o próprio hash no conteúdo antes de calculá-lo, pois isso altera o artefato hashado. Antes da primeira chamada econômica, ancorar este arquivo e o código em commit/tag remoto com timestamp verificável; hash local sozinho não prova quando ocorreu o congelamento.

O commit acima identifica a base anterior aos helpers/coletor deste trabalho. A versão final do código deve ser ancorada antes do início.

## 2. Pré-voo temporal e auditoria

Não foi encontrado artefato persistido com dados brutos do pré-voo anterior. Uma única nova varredura read-only de páginas 1–3 por rede ocorreu em `2026-12-26T12:53:26Z`–`12:53:39Z`, sem chamadas de cotação.

| Rede | Páginas completas | Latências brutas (ms) | Máxima | Amplitude `pool_created_at` | Taxa estimada | Duplicatas consecutivas |
|---|---:|---|---:|---:|---:|---|
| Solana | 3/3 | 349.437, 283.760, 416.410 | 416.410 | 109 s (`12:50:30`–`12:52:19Z`) | 21.47 pools/min, por timestamps únicos observados | página 2: 8/20 = 40%; página 3: 0/20 |
| BSC | 2/3; página 3 falhou | 371.106, 459.055 | 459.055 | 326 s (`12:47:12`–`12:52:38Z`), somente páginas 1–2 | 7.36 pools/min, por timestamps únicos observados | página 2: 0/20; página 3 indisponível |

As taxas são estimativas locais das linhas retornadas divididas pela amplitude de timestamps, não taxas independentes de criação: páginas podem se sobrepor e omitir pools. A página 3 BSC foi registrada incompleta e não foi repetida fora do ciclo. As latências têm N=3 e N=2; não são p95. Não houve 429 nesta varredura. A leitura anterior (12:38:43–12:38:56Z), disponível apenas na conversa, teve 18 duplicatas em 60 linhas Solana e falha transitória na página 3 BSC; não há latências brutas/timestamps suficientes em disco para recálculo.

### Código, endpoints e validação read-only

- Jupiter endpoint existente: `https://api.jup.ag/swap/v2/order`; SOL→USDC, amount fixo de sanity, 3/3 HTTP 200, latências `877.854, 771.076, 779.050 ms`, headers `x-ratelimit-current=1,2,3`, `x-ratelimit-remaining=19,18,17`, reset `1798291269`. Sem API key para estas chamadas.
- BSC endpoint existente: `https://bsc-dataseed-public.bnbchain.org`; PancakeSwap Quoter V2 `0xB048Bbc1Ee6b733FFfCFb9e9CeF7375518e25997`, `eth_call` WBNB→USDT, 3/3 HTTP 200 e JSON-RPC válido, latências `1206.854, 938.656, 972.513 ms`; sem erro RPC/429 e sem headers de rate limit. Três chamadas confirmam conectividade, não capacidade sustentada.
- GeckoTerminal Caminho A: `new_pools` Solana page 1 e BSC page 1 com `User-Agent: CryptoBot-D05-ReadOnly/1.0`, `Accept: application/json`, intervalo de 10 s; 2/2 HTTP 200, latências `462.327, 412.899 ms`.
- Sanity calls não salvaram payloads nem calcularam métricas econômicas. Para planejamento, Jupiter mostrou limite de 20 req/min na janela observada; adotar `C_efetivo=20 req/min` como cap de pacing (não promessa de throughput). BSC não expôs limite; `C_efetivo=20 req/min` é apenas cap conservador imposto pelo coletor e não limite do provider.
- `sources.py` default usa Gecko timeout 12 s/intervalo 2.1 s e Jupiter intervalo 2.1 s; o D05 override deve usar timeout 10 s, UA explícito e retry zero no discovery. O Quoter BSC usa a RPC acima e não possui timeout/pacing específico D05 ainda.
- `amm_observation_collector.py` agora contém scheduler/guardrails e dry-run offline. O caminho de execução econômica permanece bloqueado; o adapter de quotes e o loop operacional de 48 h ainda exigem integração/revisão após aprovação dos parâmetros/provider caps.

## 3. População, discovery e fronteira

O adendo restringe formalmente a população às pools alcançáveis dentro do orçamento de chamadas e da ordenação `pool_created_at` decrescente da listagem pública. Isso **não equivale a censo** de todas as pools elegíveis. Pools fora das primeiras páginas podem ser omitidas, e o page drift observado pode gerar duplicatas e omissões silenciosas.

As três páginas cobriram 109 s de timestamps em Solana e 326 s em BSC, nos dados desta leitura. Portanto, três páginas não representam a mesma janela temporal entre redes. A taxa estimada de Solana foi maior e houve 40% de duplicação da página 2 contra páginas anteriores; a página 3 BSC ficou incompleta.

**Caminho A: snapshot periódico determinístico.** `P_max=1` página por rede/ciclo, ordenação `pool_created_at` decrescente, deduplicação por endereço normalizado e admissão de no máximo uma pool nova por ciclo/rede: a pool não admitida com maior `pool_created_at`; empate resolvido pelo maior endereço normalizado lexicograficamente. A amostra não é censo. Densidade temporal observada difere (pré-voo parcial anterior: 109 s Solana versus 326 s BSC nas páginas completas) e page drift/429 podem omitir pools.

Discovery: `T_ciclo=180 s`, `P_max=1` por rede; chamada BSC começa 10 s depois da chamada Solana. User-Agent explícito. Discovery timeout 10 s, zero retry. Admissão dura 24 h UTC; início exato `TODO_CONGELAR_NO_START`. Drenagem segue por 24 h sem novas admissões; COMPLETED em 48 h, somente depois de vencer +1440 min da última pool admitida. Critério de parada exclusivamente temporal.

Admissão máxima nominal: 20 pools/hora/rede, uma por ciclo; pools repetidas são deduplicadas e não substituídas por seleção baseada em outcome.

## 4. Agenda, orçamento, retries e validade

Equação obrigatória no pico:

`(N_pools * N_cotacoes * (1 + r_retry)) / T_ciclo <= C_efetivo`

Por pool: 3 notionals × 2 direções × 7 horizontes = 42 quote calls. Um admission a cada 3 min produz 14 calls/min por rede; com allowance operacional de 20% = **16.8 calls/min**. Jupiter mostrou limite observado de 20/min e cap do scheduler fica em 20/min; a média com allowance cabe por 3.2 calls/min. RPC BSC não expôs rate headers; cap imposto pelo scheduler também 20/min, conectividade testada mas sustentação ainda não comprovada.

- Discovery timeout 10 s, zero retries. Quotes timeout 10 s, no máximo um retry imediato apenas em erro transitório `quote_tech_error` se remaining TTL > 10 s. Se TTL vencer, descartar e classificar `schedule_drift_expired`.
- Falha sem retry dentro do deadline: página/ciclo marcado incompleto em `radar_unavailable`; não executar a página atrasada fora do ciclo.
- Snapshot P_max=1; ciclo/rede inválido em falha, sem paginação complementar. Ciclo válido exige ambas as discovery calls válidas, avaliadas separadamente por rede no relatório de cobertura.
- TTL: t0 30 s; +1m 30 s; +5m 45 s; +15m 90 s; +60m 180 s; +240m 300 s; +1440m 600 s.
- Cobertura mínima: >=95% dos ciclos de discovery válidos por rede durante admissão. Abaixo, marcar `coverage_degraded` e segregar para análise de sensibilidade, sem parada silenciosa.
- Colisões: 15/60/240/1440m são múltiplos de 3m; a nova pool também agenda t0, então até 5 horizons × 6 requests = 30 calls por rede no instante. Pacing de 20/min completa as 6 chamadas t0 em ~15 s e mantém t0 dentro de TTL 30 s, sem retry. Os horizontes posteriores têm TTLs maiores. Em falhas com retry, reavaliar remaining TTL antes de enviar.
- Prioridade estrita por menor horizonte (0→1→5→15→60→240→1440); token bucket por provider, pacing máximo 20 req/min. Jobs vencidos não são enfileirados para outro horizonte.

## 5. Taxonomia de falhas do schema

Cada evento de falha deve conter `failure_class`, rede, ciclo, página/pool pseudonimizada ou hash local efêmero, horizonte, horário UTC, status HTTP/tipo de erro e latência; não persistir payload bruto nem identificador de pool no artefato final.

| Classe | Critério e denominador |
|---|---|
| `radar_unavailable` | HTTP 429/5xx, timeout, erro de cliente, payload inválido ou página/traversal incompleto. Excluir página/ciclo do denominador válido de descoberta e reportar downtime/cobertura. |
| `quote_tech_error` | Timeout, 429/5xx ou erro transitório do RPC/agregador antes de resposta válida. Separar de falta de rota e manter como missing técnico. |
| `no_route_or_illiquid` | Resposta válida HTTP 200 informa sem rota/profundidade insuficiente no notional fixado. Pool continua no denominador de executabilidade como não executável. |
| `schedule_drift_expired` | Cotação válida chegou além do TTL do horizonte por fila/latência. Excluir do horizonte alvo e reportar separadamente. |
| `token_mechanics_restricted` | Simulação identifica restrição de mecânica do token, incluindo transfer fee/Token-2022 ou restrição/honeypot BSC. Não classificar como erro técnico ou sem rota. |
| `post_discovery_invalidated` | Pool drenada, fechada ou removida entre descoberta e disparo. Registrar como perda de elegibilidade no intervalo; não apagar da coorte descoberta. |

Denominador de executabilidade: todas as pools elegíveis descobertas em ciclos válidos e atribuídas ao tamanho/notional; inclui `no_route_or_illiquid`, mecânica restrita e invalidação. Falha técnica e schedule drift ficam em categorias próprias, reportadas para viés de missingness.

## 6. Manifesto e trilha de auditoria

Antes da primeira cotação econômica, gravar atomicamente um manifesto com: timestamps UTC de início/fim, SHA-256 do pré-registro base e deste adendo, git commit do coletor, configuração efetiva (URLs/endpoints sem segredos, redes, páginas, ordenação, timeouts, retries/backoff, TTLs, orçamento, limites de cobertura) e versões do runtime. O helper `write_execution_manifest` prepara os hashes e a configuração; a integração deve gravar o manifesto **antes** de qualquer quote.

Persistir métricas consolidadas suficientes para auditoria: contagens por rede/ciclo/página e classe de falha, status e latências brutas agregadas por página, extrema e quantis apenas quando N adequado, cobertura de `pool_created_at`, duplicatas por página consecutiva, truncamentos, horários, configuração e hashes. Descartar respostas e dados brutos depois da atualização das métricas. Uma amostra de 2–3 latências não deve ser rotulada p95.

## 7. Pendências para início

- Início UTC exato (`TODO_CONGELAR_NO_START`).
- Commit/tag remoto com timestamp verificável antes da primeira chamada econômica (`TODO_CONGELAR_NO_START`).

Semântica do cap: 16.8 req/min inclui margem operacional de retry estimada, mas uma falha em toda quote elegível poderia elevar a tentativa real até 28 req/min se cada uma recebesse retry. O scheduler deve priorizar TTL e não garantir que o limite de retries de pior caso caiba quando ocorrer avalanche; excedentes expiram e são registrados. Não alegar cobertura executável completa nesse cenário.
