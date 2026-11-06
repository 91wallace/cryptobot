---
trigger: always_on
description: Exibir PnL diário em porcentagem e PnL acumulado dos últimos 30 dias sempre que o usuário pedir status.
---

# Regra de Relatório de Status (`status`)

Sempre que o usuário perguntar `status` (ou variações como `stauts`, `como está o bot`, `status do bot`):
1. Execute `./status_bot.sh` (ou consulte os dados via `tui/fetcher.py`).
2. Mostre **obrigatoriamente**:
   - O **PnL de cada dia** em USDT e em **porcentagem (%)**.
   - O **PnL total acumulado dos últimos 30 dias** em USDT e em **porcentagem (%)**.
   - O estado atual do processo, saldo, posição aberta e circuit breaker.
