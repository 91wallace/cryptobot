# Estado Atual — Apex Dinamics (Fase 2 Concluída — Diagnóstico Negativo Fundamentado)

- **Fase Atual:** Fase 2 concluída (`backtester v2.0.0`, 48 experimentos ordenados + Event Study + OOS + Estresse).
- **Conclusão Objetiva:** **Não foi encontrada evidência estatística convincente de vantagem econômica sustentável nos rompimentos Fimathe de 5m em `SOL/USDT:USDT`.**
  - O **Event Study causal (`1.935` sinais em 70%)** mostrou expectativa bruta estatisticamente indistinguível de zero em todos os horizontes (`5m` a `240m`, ICs de 95% cruzando zero) e estritamente negativa após custos taker (`-0.12%` a `-0.16%`, `p = 0.000`).
  - Embora `CAND_PRIMARY` (`E0 + X6_chan_proj_last + M3_ema200_4h_slope + Q4_economic_channel`, hash `9ec85ffdbca61c93`) tenha alcançado `+73.31%` (`PF 1.421`) no desenvolvimento (`Dev 50%`), **falhou fora da amostra em `Val (20%)`: `-15.94%`, `PF 0.596`, `expR -0.4275` (`46` trades)**, falhou em `2/4` janelas Walk-Forward e ficou negativo sob `fees 2x` (`-7.73%`) e seleção adversa (`-13.12%`).
- **Isolamento do Grid Expert:** `grid-paper-runner.service` intacto na Oracle VM (`PID 1805537`), 0 alterações no Grid Expert e 23/23 testes Grid passando.
- **Segurança & Capital Real:** **Não autorizado.** Instância legada da Apex permanece desligada (`MODO=live` não reiniciado).
- **Recomendação para Fase 3:** **Não avançar para paper trading nem otimização de parâmetros no setup atual `5m Fimathe`.** Eventual Fase 3 só se justifica se mudar estruturalmente o horizonte (ex.: Event Study comparativo em `15m / 1h / 4h` para reduzir ruído microestrutural) **ou** decidir formalmente pelo arquivamento/encerramento da linha Apex Dinamics priorizando o Grid Expert.
