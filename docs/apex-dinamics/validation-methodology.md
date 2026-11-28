# Metodologia de Validação Causal — Apex Dinamics (Fase 1, `v1.0.0`)

- **Motor Independente:** `backtests/apex_dinamics/engine.py` (`v1.0.0`), completamente desacoplado do motor do Grid Expert (`backtests/grid_expert/engine.py` e serviço `grid-paper-runner.service`).
- **Causalidade de Pivôs Fractais:** pivô no índice `i` confirmado apenas após o fechamento de `i + janela_pivo` (`t >= i + 4`); validada **invariância por prefixo** exata (`0/30` divergências em amostragem histórica + teste automatizado alterando barras futuras).
- **Modelos de Execução Contrafactuais (`LIMIT_RETESTE`):**
  - Criação estritamente no fechamento da barra de sinal (`t`), elegível somente a partir de `t + 1` até `t + 4`.
  - **`F0_optimistic_touch`:** toque OHLC otimista no nível, sem checagem de cruzamento `postOnly`.
  - **`F1_min_penetration`:** penetração mínima de `0.01%` além do nível e rejeição `post_only` quando `open[t+1]` cruza o nível.
  - **`F2_conservative_vol_prob`:** preenchimento probabilístico condicionado (`70%` em penetração / `25%` em toque), preenchimentos parciais proporcionais ao volume da barra e contingência taker (`10%`).
- **Ambiguidade Intrabar:** modo `conservative` testa stop antes de alvo/trailing na mesma barra e contabiliza `intrabar_ambiguity_bars`; comparado ao modo `optimistic`.
- **Auditoria Laya BM25:** classificada como **não reproduzível historicamente** (`laya_trade_feedback.jsonl` com 1.230 linhas e corpus mutável em `.system1-reflexive/data/default_memory.json` sem *snapshots* pontuais no tempo — risco severo de look-ahead se aplicado retrospectivamente).
- **Dataset Auditado (`24m` SOL/USDT:USDT 5m):** `210.240` candles (`2024-11-28 19:35Z` a `2026-11-28 19:30Z`), `0` duplicatas, `0` lacunas, `0` NaNs, `2.189/2.189` eventos de funding 8h (`100.0%` de cobertura), proxy histórico `binanceusdm` para KuCoin Futures.
- **Protocolo Cronológico de Divisão (sem otimização na Fase 1):**
  - **Desenvolvimento (50%):** `105.120` barras (`2024-11-28 19:35Z` a `2025-11-28 19:30Z`).
  - **Validação (20%):** `42.048` barras (`2025-11-28 19:35Z` a `2026-04-23 19:30Z`).
  - **Walk-Forward:** 4 janelas rolantes/ancoradas dentro dos primeiros 70% (`Dev + Val`).
  - **Holdout Final (30%):** `63.072` barras (`2026-04-23 19:35Z` a `2026-11-28 19:30Z`), intocado para seleção de parâmetros (com registro explícito de exposição prévia ao período recente `2026-10-29..2026-11-25` em live).
