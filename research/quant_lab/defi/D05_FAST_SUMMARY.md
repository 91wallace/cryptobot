# D05_FAST — Pré-registro Curto de Viabilidade AMM (2h15)

**Arquivo congelado:** `research/quant_lab/defi/D05_FAST_PREREGISTER_01.json`  
**Início UTC:** `TODO_CONGELAR_NO_START`  
**Âncora Git:** `TODO_CONGELAR_NO_START`  
**Referência arquivada:** `research/quant_lab/defi/D05_AMM_PROSPECTIVE_PREREGISTER_01.json` (`SHA-256: 986bf6b9cbb5f75ebc5029ee7110406814a46856a04492c1b8a8e48c073e4800`, mantido separado e intocado).

## Objetivo e População

Gate curto somente leitura para medir liquidez, spread, fricção de ida e volta e armadilhas de saída bloqueada nos primeiros `15` minutos de pools recém-visíveis em Solana e BSC.

- **População:** amostra determinística por snapshot periódico (`P_max = 1`, `T_ciclo = 60 s`, alternância `30 s` Solana/BSC, máx. `1` pool nova por ciclo/rede, sem filtros de liquidez ou volume no discovery). Meta nominal: `~120` pools por rede em `2 h`.
- **Janela:** `2 h` de admissão (`7.200 s`) + `15 min` de drenagem (`900 s`) = **`2 h 15 min` (`8.100 s`)**, encerramento puramente temporal.
- **Cotações:** notional único de **`US$ 10`**, compra + venda do `outAmount` exato nos horizontes **`0, 1, 5, 15 min`** (`8` cotações/pool; `8,0 req/min` nominais e `9,6 req/min` com margem de 20%, abaixo do teto de `20 req/min` por rede).
- **TTLs:** `t0 = 30 s`, `+1 min = 30 s`, `+5 min = 45 s`, `+15 min = 60 s`, com prioridade estrita pelo menor horizonte e máx. `1` retry imediato em `quote_tech_error` quando `remaining_ttl > 10 s`.
- **Cobertura mínima:** `>= 95%` de ciclos válidos de discovery por rede em `2 h` (abaixo disso, sinaliza `coverage_degraded`).
- **Saída bloqueada:** se a compra em `t0` teve cotação válida e a venda em `0, +1, +5` ou `+15 min` falhar por `no_route_or_illiquid`, `token_mechanics_restricted` ou `post_discovery_invalidated`, registrar explicitamente como saída bloqueada na amostra.
- **Classes de falha:** `radar_unavailable`, `quote_tech_error`, `no_route_or_illiquid`, `schedule_drift_expired`, `token_mechanics_restricted`, `post_discovery_invalidated`, além de `unsupported_venue` para pools BSC fora da PancakeSwap V2/V3.
