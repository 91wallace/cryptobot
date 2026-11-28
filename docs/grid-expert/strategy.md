# Grid Expert — Especificação Consolidada (`GE_V2_CONSOLIDATED`)

- **Configuração Congelada:** [`backtests/grid_expert/configs/ge_v2_consolidated.json`](../../backtests/grid_expert/configs/ge_v2_consolidated.json) (Hash SHA-256: `8dff2e1b91761ccb`)
- **Motor:** `backtests/grid_expert/engine.py` (`v2.1.0`) + `tools/grid_expert.py`
- **Seletor Direcional:** EMA `200` no timeframe `4h` (velas fechadas alinhadas sem look-ahead ao `15m`), distância mínima `0.30%`, inclinação mínima `0.05%` em `3` velas, confirmação de `2` velas fechadas.
- **Grade:** Largura `6 × ATR(14)` (`±6×ATR` em torno do preço), espaçamento `max(1.0 × ATR(14), 0.35%)`, `max_levels = 20` (com `max_levels = 10` avaliado na ablação com Sharpe `1.23` em 24m).
- **Stop & Cooldown:** Stop adaptativo `2.0 × ATR(14)` fora das bordas da grade (`lower - 2×ATR` / `upper + 2×ATR`), cooldown progressivo `4 × min(4, consec_stops)` velas de 15m (resetado ao fechar ciclo lucrativo).
- **Drenagem & STANDBY:** Ao sair da direção ativa (`LONG`/`SHORT`), entra em `draining = True`, bloqueia novas entradas e aguarda fechamento dos slots ou stop.
- **Alavancagem & Solvência:** `3x`, margem de manutenção `0.5%`, encerramento imediato (`bankrupt = True`, `equity = 0.0`) em caso de liquidação.
