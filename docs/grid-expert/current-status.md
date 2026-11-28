# Estado Oficial — Grid Expert (`MAINTENANCE_AND_PROSPECTIVE_OBSERVATION`)

## 1. Linha de Base Oficial Congelada

- **Checkpoint de Código:** `f2b8df4`
- **Motor Backtest:** `v2.5.0` (`backtests/grid_expert/engine.py`)
- **Motor Paper Trading:** `v15.0.0` (`tools/grid_paper_runner.py` + `tools/kucoin_ws_engine.py` + `tools/grid_queue_models.py`)
- **CLI Operacional:** `python tools_cli.py grid-paper-status [--report]` e `python tools/grid_paper_runner.py --dashboard [--profile ADAPTIVE]`
- **Modo Operacional Ativo:** **`MAINTENANCE_AND_PROSPECTIVE_OBSERVATION`** (ciclo de desenvolvimento estrutural intensivo encerrado; proibidas novas otimizações retrospectivas, novos indicadores ou Fase 16 sem evidência objetiva de defeito/necessidade técnica).

## 2. Estratégia Principal & Controles Preservados

- **Candidata Principal:** **`GE_DYNAMIC_CAP8`** (Perfil `ADAPTIVE`, Shadow `F` / `shadow_f_dyn_cap8`, hash `2809c7397597fb52`) — único perfil dos 4 consolidados a não disparar o *circuit breaker* de `25%` sob paridade real de risco + `strict_post_only` em SOL 24m (`+109.12%`, `Max DD -24.92%`, `Sharpe 1.34`, `PF 1.425`) e único lucrativo nos 4 ativos em 12m (`SOL +75.01%`, `ETH +69.95%`, `BNB +31.45%`, `BTC +33.37%`).
- **Controle Histórico:** **`GE_CONSOLIDATED_L10`** (Perfil `STANDARD`, Shadow `B2` / `shadow_b2_l10`, hash `acea7854031fdd49`), preservado com os demais 11 Shadows (`A..H`) sem alteração de configuração.
- **Hipótese Defensiva de Pesquisa:** **`AS4` (`Adaptive Spacing`)** preservada apenas como hipótese documentada de pesquisa, **não** promovida automaticamente.
- **Referências Conservadoras de Execução Simulada:** **`volume_ahead`** e **`adverse_queue`** (preenchimentos virtuais nunca devem ser classificados como execuções reais confirmadas).

## 3. Classificação Oficial

- `FUNCTIONALLY_COMPLETE: true`
- `OPERATIONALLY_STABLE: provisional`
- `PROSPECTIVELY_VALIDATED: false`
- `REAL_CAPITAL_AUTHORIZED: false`

## 4. Governança de Janelas Prospectivas

- **Checkpoints Programados:** `24h`, `7d`, `30d`, `60d` e `90d`.
- **Segregação Obrigatória:** resultados sempre separados por versão do motor (`v13.4.0`, `v14.0.0`, `v15.0.0`), configuração, Shadow, modelo de fila, coorte prospectiva e período efetivamente observado, informando explicitamente interrupções, lacunas ou correções.
- **Serviço Persistente (`oracle-vm`):** `grid-paper-runner.service` mantido ativo 24/7 (`--ws --interval 60`), sem alterações de código ou parâmetros durante as janelas de observação salvo defeito operacional/financeiro comprovado.
- **Capital Real:** **Não autorizado.** Não há aprovação automática após 30, 60 ou 90 dias; qualquer decisão futura dependerá de avaliação independente das evidências prospectivas, riscos financeiros e qualidade de execução.
