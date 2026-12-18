# Relatório - Bloco 1: Retrações de Fibonacci em Futuros Perpétuos KuCoin

**Data da execução:** 2026-12-17
**Spec congelada:** `4c9d768ab966fe2e18e6494df29e72294916d3b720916bd52920fc6dc1935bd8`
**Bootstrap:** B = 10.000, semente 20250101, blocos de semana de calendário
**Período:** 2025-01-01 00:00 UTC → 2026-12-17 (última barra fechada)

---

## 1. Resumo executivo

**Classificação: No-Go no Bloco 1.** Nenhuma das 17 variantes (14 Fibonacci/placebo + 3 baselines)
apresenta expectativa líquida positiva e estatisticamente significativa na cesta, em M15 ou H1.
As 12 hipóteses da família primária têm `p_adj = 1,0` após Holm-Bonferroni (m = 12).

O achado central é econômico: existe um resquício de edge **bruto** em várias variantes
(E_bruta entre +0,01R e +0,07R), mas ele é da mesma ordem de grandeza dos **custos**
(0,02R a 0,14R por trade). O resultado líquido é negativo em **todas as 12** variantes
primárias. Mesmo o edge bruto não sobrevive à multiplicidade: o menor p do diagnóstico de
E_bruta é 0,0044 (F0618_B M15) e `12 × 0,0044 = 0,053 > 0,05`.

---

## 2. Dados e qualidade (T1)

| TF | Barras por par | Faltantes | Maior lacuna | Funding |
|---|---|---|---|---|
| M15 | 68.733 de 68.734 | 1 (0,0015%) | 1 barra | 100% (2.148 cortes) |
| H1 | 17.183 de 17.183 | 0 | 0 | 100% (2.148 cortes) |

- Nenhuma série excluída (limite: 0,5% de barras faltantes).
- DOGE M15 é a única série com 1 barra de volume zero e 1 barra plana.
- A KuCoin deslocou os horários de liquidação de funding em +4h por ~167 dias em 2025-2026.
  Os timestamps reais foram usados integralmente; a grade nunca foi assumida fixa.
- **G9: passa** para os dois timeframes.

---

## 3. Resultados por variante (T2)

### 3.1 Família primária - S0 (R por trade)

| Variante | TF | n | E_bruta | E_líquida | E_oport. | PF | Ret. líq. % | Max DD % | IC95 E_líq. | p_bruto | p_adj |
|---|---|---|---|---|---|---|---|---|---|---|---|
| F0382_A | M15 | 2.071 | +0,0124 | -0,0341 | -0,0025 | 0,916 | -69,95 | 86,65 | [-0,076; +0,007] | 0,947 | 1,0 |
| F0382_B | M15 | 1.865 | +0,0207 | -0,0307 | -0,0021 | 0,944 | -56,74 | 76,45 | [-0,083; +0,021] | 0,877 | 1,0 |
| F050_A | M15 | 3.460 | +0,0230 | -0,0556 | -0,0069 | 0,898 | -190,87 | 211,54 | [-0,094; -0,018] | 0,999 | 1,0 |
| F050_B | M15 | 3.088 | +0,0463 | -0,0366 | -0,0041 | 0,945 | -110,90 | 159,58 | [-0,087; +0,013] | 0,926 | 1,0 |
| F0618_A | M15 | 4.625 | +0,0232 | -0,1146 | -0,0191 | 0,844 | -511,91 | 571,43 | [-0,159; -0,068] | 1,000 | 1,0 |
| F0618_B | M15 | 4.226 | +0,0688 | -0,0731 | -0,0111 | 0,911 | -297,97 | 449,01 | [-0,128; -0,017] | 0,993 | 1,0 |
| F0382_A | H1 | 633 | -0,0053 | -0,0265 | -0,0025 | 0,933 | -16,69 | 27,42 | [-0,098; +0,044] | 0,757 | 1,0 |
| F0382_B | H1 | 563 | +0,0021 | -0,0217 | -0,0018 | 0,959 | -12,26 | 37,14 | [-0,117; +0,074] | 0,669 | 1,0 |
| F050_A | H1 | 887 | -0,0212 | -0,0583 | -0,0077 | 0,892 | -51,21 | 57,53 | [-0,129; +0,015] | 0,941 | 1,0 |
| F050_B | H1 | 786 | +0,0102 | -0,0301 | -0,0035 | 0,953 | -23,17 | 52,94 | [-0,124; +0,066] | 0,733 | 1,0 |
| F0618_A | H1 | 1.123 | +0,0287 | -0,0313 | -0,0052 | 0,953 | -34,65 | 73,75 | [-0,126; +0,071] | 0,731 | 1,0 |
| F0618_B | H1 | 1.027 | +0,0547 | -0,0083 | -0,0013 | 0,989 | -8,38 | 53,76 | [-0,117; +0,107] | 0,562 | 1,0 |

`E_oportunidade = ΣR_líquido / sinais válidos (§3.2)`, sinais não preenchidos contam 0R.

### 3.2 Melhores números (nenhum significativo)

| Variante | TF | E_líquida | p_bruto | Natureza |
|---|---|---|---|---|
| P033_B | M15 | **+0,0085** | 0,368 | placebo (melhor da cesta) |
| BASE_B | H1 | **+0,0204** | 0,299 | baseline (único baseline positivo) |
| F0618_B | H1 | -0,0083 | 0,562 | melhor Fibonacci |

Nenhum atinge G2/G3: os IC95% cruzam ou ficam abaixo de zero e os p não sobrevivem ao Holm.

### 3.3 Cenários S1/S2 (exemplo F0618_B M15)

| Cenário | E_líquida | PF |
|---|---|---|
| S0 | -0,0731 | 0,911 |
| S1 (slippage 4 bps) | -0,0968 | 0,885 |
| S2 (alvo taker) | -0,1074 | 0,869 |

O custo extra de S1/S2 piora todas as variantes. BASE_B H1 permanece positivo
(+0,0204 / +0,0109 / +0,0117) mas sem significância.

---

## 4. Decomposição de custos (T4, S0)

| Variante | maker_R | taker_R | slippage_R | funding_R | total_R | % do notional |
|---|---|---|---|---|---|---|
| F0382_A M15 | 0,0246 | 0,0163 | 0,0054 | 0,0001 | 0,0465 | 0,062% |
| F050_A M15 | 0,0345 | 0,0330 | 0,0110 | 0,0001 | 0,0786 | 0,069% |
| F0618_A M15 | 0,0501 | 0,0657 | 0,0219 | 0,0001 | 0,1378 | 0,077% |
| F0618_B M15 | 0,0468 | 0,0711 | 0,0237 | 0,0003 | 0,1419 | 0,081% |
| BASE_A M15 | 0,0093 | 0,0700 | 0,0233 | 0,0001 | 0,1027 | 0,126% |

- Taxas dominam; funding é irrelevante no horizonte dos trades.
- Quanto mais profunda a retração (0,618), mais apertado o stop, maior o notional para
  o mesmo risco de 1% e maior o arraste de custos em R. É um trade-off estrutural, não um
  acidente de amostra.

---

## 5. Diagnóstico de pico local (T7)

- Nenhum pico significativo após Holm (m = 6 por timeframe).
  Menor p: 0,0231 (0,618 / alvo A / M15) → p_adj = 0,139.
- A curva dos 7 níveis (0,33 → 0,67) **não é monotônica** em nenhum alvo/timeframe.
- Rótulo: **"Sem edge significativo"**. Não há evidência nem de edge de pullback genérico,
  nem de edge específico da razão áurea.

---

## 6. Gates G1-G9 (T12)

| Gate | M15 | H1 |
|---|---|---|
| G1 Amostra | PASSA | PASSA |
| G2 Significância | FALHA (17/17) | FALHA (17/17) |
| G3 Magnitude | FALHA (17/17) | FALHA (17/17) |
| G4 Custos S1/S2 | FALHA (17/17) | FALHA (16/17; BASE_B passa) |
| G5 Estabilidade | PASSA só P033_B | FALHA (17/17) |
| G6 Consistência entre pares | FALHA | FALHA |
| G7 Concentração | FALHA | FALHA |
| G8 Risco/execução | FALHA | FALHA |
| G9 Dados | PASSA | PASSA |

Zero liquidações em toda a grade. As ambiguidades intrabar ficaram entre 0,6% e 4,2% (M15)
e até 6,1% (F0618_A H1, acima do limite de 5% de G8).

---

## 7. Interpretação e limitações

1. **Sem edge líquido.** Nem a família Fibonacci, nem os placebos, nem os baselines produzem
   expectativa líquida positiva e estável. Apenas 1 de 17 variantes é positiva em cada
   timeframe: P033_B M15 (+0,0085R, p = 0,37) e BASE_B H1 (+0,0204R, p = 0,30); nenhuma é
   significativa.
2. **Custos são o fator decisivo.** O edge bruto, quando existe, é menor que o custo de
   execução. Para a retração 0,618 o custo chega a 0,14R por trade.
3. **Poder amostral.** Mesmo com 4.000+ trades em M15, o SE do E_líquida é ~0,02R; em H1 chega
   a ~0,05R. Um edge de 0,05R em H1 não seria distinguível de zero com este histórico
   (é exatamente a exceção de poder do G2), mas em nenhuma variante o p_bruto chega perto de
   0,05 no líquido.
4. **Sem look-ahead.** O teste de truncagem em t+5 reproduz exatamente os mesmos swings e o
   pipeline usa apenas barras fechadas; os testes nulos (passeio aleatório e embaralhamento
   diário) não rejeitam a hipótese nula.
5. **Diagnóstico secundário.** Não há pico local significativo nem monotonicidade: a hipótese
   "a razão áurea é especial" não recebe suporte, mas o diagnóstico principal já é o No-Go.

---

## 8. Decisão

**No-Go no Bloco 1. O Bloco 2 não deve ser iniciado** (replay M1, S3/S4/S5, TP parcial,
auditoria de 20 trades e tabelas extras ficam condicionados a alguma variante sobreviver ao
Bloco 1, o que não ocorreu).

Se houver interesse em reabrir, as opções seriam: (a) testar um mecanismo de saída
diferente (ex.: trailing ou break-even) como nova família pré-registrada, ou (b) estender o
histórico para 2022-2024 para ganhar poder em H1. Ambas exigem nova spec congelada e nova
execução - nunca ajuste da grade atual.

---

## 9. Reprodução

```bash
py fetch_kucoin_data.py --out-dir ../../data/market_cache/kucoin_futures --start 2025-01-01T00:00:00Z
py -m pytest tests -q
py run_backtest.py --data-dir ../../data/market_cache/kucoin_futures --out-dir output
```

Hashes de código/dados, versões de bibliotecas, semente e `spec_hash` estão em
`reproducibility.json`. Os logs completos de trades (`trade_log_{S0,S1,S2}.csv`, ~200 MB)
foram removidos após o arquivamento; são regenerados pelo comando acima.
