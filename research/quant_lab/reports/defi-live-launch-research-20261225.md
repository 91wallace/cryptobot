# Pesquisa DeFi — Deteccao em Tempo Real, Custos e Viabilidade de Entrada em Lancamentos Solana/BSC

**Data:** 2026-12-25 / 2026-12-26 (UTC)  
**Baseline de codigo:** `0cea824`  
**Escopo e seguranca:** pesquisa experimental 100% somente leitura via WebSockets/RPC publicos e Jupiter Quote API (`v1`/`v2`). Zero carteiras, chaves privadas, assinaturas, ordens reais ou alteracao de estrategias de producao.

---

## 1. Resumo Executivo

Investigamos a deteccao em tempo real e a viabilidade economica de operar lancamentos de tokens DeFi nos primeiros segundos/minutos de vida (foco principal em Solana/Pump.fun e descoberta paralela em BSC Four.meme/PancakeSwap). Ao longo de 6 etapas incrementais — do radar ao vivo (`<= 180s` e `<= 3s`) ate a implementacao de decodificacao binaria e por instrucao on-chain — concluimos que:

1. **Deteccao sub-3s e viavel tecnicamente**, mas **nao gera vantagem economica** isoladamente: mais de `90%` dos tokens criados nao recebem demanda externa subsequente (`1` unica transacao ou spam de bots), enquanto tokens com entrada imediata em *bonding curve* partem com **`~-5,5%` de friccao inicial** (`~3,5%` curva/impacto + `2,0%` slippage conservador a `100 bps`/perna + `~$0,0126` rede).
2. **Stop loss em memecoins nao garante teto de perda:** em 4 testes distintos com paradas rápidas por *gap* de liquidez, ordens configuradas em `-20%` fecharam entre **`-31,58%`** e **`-90,90%`**.
3. **Filtro adaptativo pré-pump reduziu ~99% do ruído** (`206` de `208` tokens descartados antes da entrada), mas a reconstrucao de compradores unicos em tempo real (`unique_buyers >= 5`) via RPC publica gratuita da Solana esbarra em saturacao de transacoes dummy de `5.000` lamports no `getSignaturesForAddress` e `HTTP 429` em `getTokenLargestAccounts`.

---

## 2. Infraestrutura Desenvolvida no Repositorio

Todos os modulos de producao abaixo foram validados com `py_compile`, suíte `unittest` (`16/16` testes verdes), commitados no Git e sincronizados com `oracle-vm`:

| Arquivo | Funcao | Commit |
|---|---|---|
| `research/quant_lab/defi/live_launch_radar.py` | Radar WebSocket ao vivo (Solana Pump.fun + BSC Four.meme/PancakeSwap V2-V3) com teto rigido `<= 180s` e resolucao em chamada unica `getTransaction`. | `d07d4a5`, `ace8460` |
| `research/quant_lab/defi/test_live_launch_radar.py` | 7 testes unitarios (limite de 180s, poda, timestamp on-chain, decodificadores Solana/BSC). | `d07d4a5` |
| `research/quant_lab/defi/pumpfun_decoder.py` | Decodificador binario de `BondingCurve` (discriminador `17b7f83760d8ac60`), guarda de `account_lamports` (curvas Mayhem/custom), `Create`/`CreateV2`, transacoes v1 (`loadedAddresses`, `BuyV2`/`SellV2`) e metricas de compradores unicos / `creator_sold`. | `cd71b7b`, `60b7569`, `0cea824` |
| `research/quant_lab/defi/test_pumpfun_decoder.py` | 4 testes unitarios cobrindo curvas validas/Mayhem, dev buy na criacao, exclusao de criador/falhas/transferencias e rotas v2 com `loadedAddresses`. | `cd71b7b`, `60b7569`, `0cea824` |

*(Scripts experimentais de simulacao e seus logs JSON permanecem isolados no diretorio de scratch da sessao, sem poluir o codigo de producao.)*

---

## 3. Resultados Empiricos Consolidados (Etapas 1 a 6)

### 3.1 Radar Ao Vivo e Latencia Real
* **Janela `10s..180s`:** captura funcional em Solana e BSC (`10` lancamentos Pump.fun filtrados de `13.016` mensagens + `3` PancakeSwap V2 em 22s).
* **Janela estrita `<= 3,0s`:** com resolucao concorrente de `getTransaction` (evitando bloqueio da fila WebSocket), `3` de `10` lancamentos resolvidos obtiveram cotacao Jupiter em `2,50s..2,95s` desde o `blockTime`. No lote completo `<= 3,0s`, `7` candidatos foram descartados por ultrapassarem `3,0s` durante a consulta (`3,26s..4,09s`) e `5` entraram entre `2,84s` e `2,95s`.

### 3.2 Decomposicao de Custos ($10.00 USDC, 100 bps/perna)
Medicao ao vivo comparando baseline liquido vs. Pump.fun:
* `USDC -> SOL -> USDC` (`$10`): retorno esperado de **`$9.9992` (`-0,008%`)**.
* `USDC -> token -> USDC` e `SOL -> token -> SOL`: retorno esperado de **`~96,49%` (`-3,51%`)** antes de slippage e taxa de rede, devido as taxas da *bonding curve* + *price impact*.
* Somando `100 bps` de slippage por perna (`otherAmountThreshold` encadeado) + `210.000` lamports (`10.000` base + `200.000` prioridade, `~$0,0126` a `$0,0129`), o custo conservador imediato de ida e volta na curva e **`~-5,55%`** (`~$9.44` em `$10.00`).

### 3.3 Quadro Comparativo das Simulacoes ($10.00 USDC por par, Jupiter Quote API)

| Experimento | Filtro de Entrada | TP / SL / Janela | Pares | Desfecho | PnL Liquido Conservador |
|---|---|---|---:|---|---:|
| 1. Sem filtro de saida | `10s..180s`, sem checar venda | Alvo >$10, sem SL (`60s`) | `1` | `0/9` polls com rota de venda (`NO_ROUTES_FOUND`) | N/A (travado) |
| 2. Ida e volta simples | `10s..180s`, RT ativo | Alvo >$10, sem SL | `1` | Alvo atingido na saida imediata (`$10.2541` bruto) | `+$0.2541` bruto (`+2,54%`)* |
| 3. Alvo +10% sem SL | `10s..180s`, RT ativo | TP +10%, sem SL (`120s`) | `1` | Caiu a `-18,12%` e fechou em `30,1s` a `$11.5057` bruto | `+$1.5057` bruto (`+15,06%`)* |
| 4. Lote 5 pares (c/ taxas) | `10s..180s`, RT ativo | TP +10%, sem SL (`90s`) | `5` | `1` TP (`+99,68%` outlier), `3` timeout (`-5,55%`), `1` queda `-66,72%` | **`+$1.6267` (`+3,25%`)** (`-$8.34` sem outlier) |
| 5. Lote 5 pares TP100/SL20 | `10s..180s`, RT ativo | TP +100%, SL -20% (`120s`) | `5` | `0` TP, `0` SL, `5` timeout parados (`-5,05%..-5,64%`) | **`-$2.7390` (`-5,48%`)** |
| 6. Lote estrito <=3,0s | `<= 3,0s` desde `blockTime` | TP +100%, SL -20% (`120s`) | `5` | `7` descartados >3s; `0` TP, `0` SL, `5` timeout (`-5,36%..-5,70%`) | **`-$2.7371` (`-5,47%`)** |
| 7. Regra pos-5m no lucro | `10s..180s`, RT ativo | TP +20%, SL -20%, apos `300s` fecha so se lucro (`480s`) | `5` | `0` TP, `0` lucro pos-5m, `4` abertos negativos (`-5,76%..-11,92%`), `1` SL com gap **`-90,90%`** | **`-$12.0135` (`-24,03%`)** |
| 8. Adaptativo momentum | `sigs >= 5`, `RT >= $9.20`, `deg50 < 8%`, `mom(8s) >= +1%` | TP +20%, SL -20% (`180s`) | `1/5` (`99` triados) | `98/99` rejeitados; `1` aprovado (`+33%` em `Pump.fun Amm`), pico `+8,15%`, SL gap **`-56,18%`** | **`-$5.6176` (`-56,18%`)** |
| 9. Adaptativo pre-pump | `sigs >= 6`, `err <= 2`, `mom(6s) in [+0,02%, +3%]` | TP +20%, SL -20% (`180s`) | `2/5` (`208` triados) | `206/208` rejeitados; `1` timeout (`-5,59%`), `1` SL gap **`-31,58%`** | **`-$3.7167` (`-18,58%`)** |
| 10. Decodificador on-chain | `ext_SOL >= 0.5`, `unique_buyers >= 5`, `dev_sold=False`, `top <= 45%` | TP +20%, SL -20% (`180s`) | `0/5` (`213` curvas) | `209` (`98,1%`) sem inflow >= 0.5 SOL; `4` promovidos rejeitados (whale unica, dump ou saturacao RPC) | **`$0.00`** (bloqueado por RPC publica) |

*\*Sem desconto de taxa de rede nos pilotos unitarios iniciais 2 e 3.*

---

## 4. Mecanica de Criacao e Viabilidade com 0,1 SOL (Pump.fun vs. Raydium)

* **Transacao real inspecionada (`548T8huqznTKCUhK`, `2EMe3pStMmsr...`):** `CreateV2` + `InitializeMint2` + `MintTo` (`1.000.000.000` tokens) + `SetAuthority` (revogacao imediata) custou **`0,003061 SOL`** (~`$0,19`).
* **Curva inicial:** reservas virtuais de `30 SOL` e `1.073.000.000` tokens; `793.100.000` tokens disponiveis na curva ate a graduacao em `~85 SOL` (versus `0,15 SOL` de taxa de protocolo + *rent*, totalizando `0,18–0,20 SOL` apenas para abrir uma pool CPMM na Raydium).
* **Simulacao com `0,1 SOL` no Pump.fun:** apos `~0,0031 SOL` de criacao e `~0,001 SOL` de prioridade, restam `~0,0959 SOL` (`~0,0947 SOL` liquidos), comprando **`~3.377.858` tokens (`0,34%` do supply)**, avancando **`0,11%`** da curva e movendo o preco em `+0,63%`. Sem fluxo externo posterior, o ativo permanece imovel.

---

## 5. Gargalos Tecnicos Descobertos e Estado Atual

1. **Curvas Mayhem / customizadas sem SOL real:** o campo `real_sol_reserves` da conta `BondingCurve` pode registrar valores como `5,32 SOL` enquanto `account_lamports` contem apenas `0,00086 SOL` (*rent*). Resolvido aplicando `min(r_sol, max(0, account_sol - 0.002))`.
2. **Transacoes v1 e swaps roteados:** swaps modernos usam `maxSupportedTransactionVersion: 1`, `loadedAddresses`, e instrucoes `BuyV2`/`SellV2`/`BuyExactQuoteInV3` em que o `fee_payer` tem `sol_delta ~ 0`. Resolvido usando `curve_pda` como contraparte de SOL e tokens.
3. **Limite estrutural da RPC publica gratuita:**
   * `getTokenLargestAccounts` retorna **`HTTP 429`** na `api.mainnet-beta.solana.com` e `solana-rpc.publicnode.com` retorna **`HTTP 403`**.
   * Curvas com entrada real de SOL recebem imediatamente dezenas de transacoes dummy de `5.000` lamports (`logs: []`, `NO_TOKEN_CHANGE`) enviadas por bots, saturando o topo de `getSignaturesForAddress` e impedindo reconstruir `unique_buyers >= 5` em tempo real via polling `getTransaction` a 2–3 req/s.

---

## 6. Prompt Estruturado de Continuidade (Handoff Tecnico)

> **Contexto:** Estamos no repositorio `/root/Projects/cryptobot`, onde ja implementamos `research/quant_lab/defi/live_launch_radar.py` (radar WebSocket <= 180s) e `research/quant_lab/defi/pumpfun_decoder.py` (decodificador binario de `BondingCurve` com guarda por lamports + decodificador de instrucoes v1 `BuyV2`/`SellV2`/`loadedAddresses`, com 16 testes unitarios passando).  
> **Evidencia acumulada:** Testamos ao vivo entradas simuladas de `$10 USDC` no Pump.fun com taxas e slippage (`100 bps`/perna -> `-5,55%` friccao inicial), mostrando que: (a) lancamentos aleatorios sem filtro ficam imoveis (`-5,5%`) ou sofrem despejos que rompem stops de `-20%` (`-31,6%` a `-90,9%`); (b) filtros simples por `getSignaturesForAddress` sofrem saturacao por bots de transacoes vazias de `5.000` lamports; e (c) `getTokenLargestAccounts` na RPC publica gratuita retorna `HTTP 429`.  
> **Objetivo da proxima etapa:** Escolha e execute **uma** destas frentes somente leitura:  
> 1) Integrar um provedor RPC/indexer dedicado (ou stream Geyser/Helius/Shyft via variavel de ambiente) para ler `getTokenLargestAccounts` + `unique_buyers >= 5` nos primeiros 10s sem saturacao de 429 e testar o sinal congelado `D02-SOL-BUYERS5-10S-001` em coorte prospectiva com PnL executavel real; OU  
> 2) Migrar o foco de entrada para **pools ja graduadas/AMM (`AMM_DEX`: PumpSwap / Raydium / Meteora / PancakeSwap)** onde a friccao inicial e menor (`~0,5%–2,4%`) e ha historico de candles/volume para validar momentum sem depender de sniping sub-10s na bonding curve.
