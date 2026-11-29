# Fase 3 — Frente B: Eficiência de Capital & Viabilidade Econômica do Funding Carry

> **Aviso:** All APY yield rates (0%-8%) are hypothetical stylized benchmarks, NOT current verified exchange offers.

## 1. Decisão Econômica Consolidada (`CARRY_MA21_THR1.0bps`)

| Ativo | Papel | Carry 0% Net% | Carry 4% Idle Net% | Caixa 4% Full Net% | Incr. vs Caixa 4% | Incr. Pós-IR 15% | Não-Atômico Net% | Veredito Econômico |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | PRIMARY | 2.1327 | 13.3736 | 14.7136 | -1.3401 | -0.8626 | 0.1426 | ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS |
| SOL | PRIMARY | 3.0264 | 14.1815 | 14.7136 | -0.5321 | -0.0465 | 1.9187 | ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS |
| BTC | EXPLORATORY_SECONDARY | 1.956 | 13.3716 | 14.7136 | -1.342 | -0.8932 | -0.5018 | ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS |

## 2. Cenários de Remuneração do Capital Ocioso (0% a 8% APY com Lag T+1 24h, Haircut 5% & Transfer 2 bps)

| Ativo | APY Hip. | Carry 0% Net% | Carry+Idle Net% | Carry+Idle CAGR% | Caixa Full Net% | Incremental% | Yield Ganho$ | Transfer Cost$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 0% | 2.1327 | 2.1327 | 0.6048 | 0.0 | 2.1327 | 0.0 | 0.0 |
| ETH | 2% | 2.1327 | 7.4708 | 2.0799 | 7.1765 | 0.2943 | 57.0983 | 3.7167 |
| ETH | 4% | 2.1327 | 13.3736 | 3.6514 | 14.7136 | -1.3401 | 116.2278 | 3.8189 |
| ETH | 6% | 2.1327 | 19.4824 | 5.2174 | 22.6219 | -3.1395 | 177.4202 | 3.9226 |
| ETH | 8% | 2.1327 | 25.8006 | 6.778 | 30.9121 | -5.1115 | 240.7072 | 4.0278 |
| SOL | 0% | 3.0264 | 3.0264 | 0.8555 | 0.0 | 3.0264 | 0.0 | 0.0 |
| SOL | 2% | 3.0264 | 8.3044 | 2.3055 | 7.1765 | 1.1278 | 56.8917 | 4.1117 |
| SOL | 4% | 3.0264 | 14.1815 | 3.8619 | 14.7136 | -0.5321 | 115.7842 | 4.2331 |
| SOL | 6% | 3.0264 | 20.2616 | 5.413 | 22.6219 | -2.3603 | 176.7084 | 4.3561 |
| SOL | 8% | 3.0264 | 26.5478 | 6.9588 | 30.9121 | -4.3643 | 239.6947 | 4.4807 |
| BTC | 0% | 1.956 | 1.956 | 0.555 | 0.0 | 1.956 | 0.0 | 0.0 |
| BTC | 2% | 1.956 | 7.3777 | 2.0547 | 7.1765 | 0.2012 | 57.9297 | 3.7126 |
| BTC | 4% | 1.956 | 13.3716 | 3.6509 | 14.7136 | -1.342 | 117.9729 | 3.8165 |
| BTC | 6% | 1.956 | 19.5802 | 5.242 | 22.6219 | -3.0416 | 180.1644 | 3.9221 |
| BTC | 8% | 1.956 | 26.007 | 6.828 | 30.9121 | -4.9051 | 244.5391 | 4.0293 |

## 3. Execução Não-Atômica Spot + Perpetual

| Ativo | Atômico? | Transições | Fill Parcial Net% | Falha Perna Net% | Max Naked Delta$ | Cap 5% Violado? | Ajustado Não-Atômico% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | False | 20 | 0.1726 | 0.2126 | 484.0803 | True | 0.1426 |
| SOL | False | 20 | 1.9487 | 2.194 | 504.56 | True | 1.9187 |
| BTC | False | 20 | -0.4718 | -0.4756 | 461.7818 | True | -0.5018 |
