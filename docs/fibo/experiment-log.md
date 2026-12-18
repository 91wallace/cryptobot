# Fibonacci retracement - KuCoin Futures (Bloco 1)

## Identificacao

- **Familia:** fibo-retracement (pesquisa de cunho estatistico, sem fork de estrategia de producao).
- **Periodo dos dados:** 2025-01-01 00:00 UTC a 2026-12-17 (ultima barra fechada).
- **Ativos:** BTC, ETH, SOL, XRP, DOGE em USDT perp (KuCoin Futures), M15 e H1.
- **Spec congelada:** `spec_hash = 4c9d768ab966fe2e18e6494df29e72294916d3b720916bd52920fc6dc1935bd8`.
- **Bootstrap:** B = 10.000, semente 20250101, blocos de semana de calendario.
- **Codigo:** `research/fibo_retracement/` (84 testes unitarios/nulos verdes).
- **Saidas:** `research/fibo_retracement/output/` (T1-T12 + `RELATORIO_BLOCO1.md` + `reproducibility.json`).
- **Dados brutos (cache compartilhado KuCoin Futures):** `data/market_cache/kucoin_futures/`
  (candles M15/H1, funding real e metadados dos 5 pares; reutilizavel por outras estrategias).
- **Arquivamento:** commit `e970a8e` preserva codigo, relatorio e tabelas como evidencia negativa
  documentada. Os `trade_log_{S0,S1,S2}.csv` (~200 MB, reproduziveis) foram removidos do disco.

## Dados

- M15: 68.733 de 68.734 barras por par (1 barra faltante = 0,0015%; maior lacuna = 1). H1: 100% das barras.
- Funding: 2.148 liquidacoes por par, cobertura 100%. A KuCoin mudou os horarios de liquidacao (+4h durante ~167 dias); os timestamps reais foram usados, sem assumir grade fixa.
- Sem barras com volume zero ou planas relevantes (DOGE M15: 1 e 1). G9 passa.

## Resultado principal (S0, familia primaria)

Nenhuma variante Fibonacci e significativa. Em R por trade:

| Variante | TF | n | E_bruta | E_liquida | PF | IC95 E_liq | p_bruto | p_adj |
|---|---|---|---|---|---|---|---|---|
| F0382_A | M15 | 2071 | +0,0124 | -0,0341 | 0,916 | [-0,076; +0,007] | 0,947 | 1,0 |
| F0382_B | M15 | 1865 | +0,0207 | -0,0307 | 0,944 | [-0,083; +0,021] | 0,877 | 1,0 |
| F050_A | M15 | 3460 | +0,0230 | -0,0556 | 0,898 | [-0,094; -0,018] | 0,999 | 1,0 |
| F050_B | M15 | 3088 | +0,0463 | -0,0366 | 0,945 | [-0,087; +0,013] | 0,926 | 1,0 |
| F0618_A | M15 | 4625 | +0,0232 | -0,1146 | 0,844 | [-0,159; -0,068] | 1,000 | 1,0 |
| F0618_B | M15 | 4226 | +0,0688 | -0,0731 | 0,911 | [-0,128; -0,017] | 0,993 | 1,0 |
| F0382_A | H1 | 633 | -0,0053 | -0,0265 | 0,933 | [-0,098; +0,044] | 0,757 | 1,0 |
| F0382_B | H1 | 563 | +0,0021 | -0,0217 | 0,959 | [-0,117; +0,074] | 0,669 | 1,0 |
| F050_A | H1 | 887 | -0,0212 | -0,0583 | 0,892 | [-0,129; +0,015] | 0,941 | 1,0 |
| F050_B | H1 | 786 | +0,0102 | -0,0301 | 0,953 | [-0,124; +0,066] | 0,733 | 1,0 |
| F0618_A | H1 | 1123 | +0,0287 | -0,0313 | 0,953 | [-0,126; +0,071] | 0,731 | 1,0 |
| F0618_B | H1 | 1027 | +0,0547 | -0,0083 | 0,989 | [-0,117; +0,107] | 0,562 | 1,0 |

- **E_bruta** e positiva em 10 das 12, no maximo +0,069R, mas tambem nao sobrevive ao Holm. No diagnostico secundario de E_bruta (mesmo bootstrap semanal, fora da familia formal), o menor p e 0,0044 (F0618_B M15) e `12 x 0,0044 = 0,053 > 0,05`.
- **Custos** dominam: 0,021R (F0382_A H1) a 0,142R (F0618_B M15) por trade, majoritariamente maker+taker; slippage e funding sao secundarios (T4).
- **Retracoes mais profundas** tem E_bruta maior porem stop mais apertado, notional maior para o mesmo risco e, portanto, arraste de custo proporcionalmente maior.

## Diagnostico de pico local (T7)

- Nenhum pico significativo apos Holm (m=6 por timeframe): menor p_bruto = 0,0231 (nivel 0,618, alvo A, M15) -> p_adj = 0,139.
- Curva dos 7 niveis nao monotonica em nenhum alvo/timeframe.
- Rotulo resultante: **"Sem edge significativo"** (nao ha G2 nem pico).

## Gates (T12)

- **G1** Amostra: passa em todas. **G9** Dados: passa em todas.
- **G2, G3, G6, G7, G8:** falham em todas as 17 variantes, nos dois timeframes.
- **G5:** passa apenas em P033_B (M15), um placebo com E_liq = +0,0085R e p = 0,368.
- **G4:** falha em todas as variantes Fibonacci; passa apenas em BASE_B (H1), que tem E_liq = +0,0204R em S0, +0,0109R em S1 e +0,0117R em S2, mas p_bruto = 0,299 e IC95 [-0,09; +0,10] -> G2/G3 falham.
- **Classificacao:** No-Go para todas as variantes, em M15 e H1, nos tres cenarios.

## Melhores numeros (nao significativos)

| Variante | TF | E_liquida | p_bruto | Observacao |
|---|---|---|---|---|
| P033_B (placebo) | M15 | +0,0085 | 0,368 | melhor da cesta |
| BASE_B (baseline) | H1 | +0,0204 | 0,299 | unico baseline positivo |
| F0618_B (Fibonacci) | H1 | -0,0083 | 0,562 | melhor Fibonacci |

## Decisao

**No-Go no Bloco 1.** Nenhuma variante sobrevive aos gates. O Bloco 2 (replay M1, S3/S4/S5, TP parcial, auditoria de 20 trades) nao deve ser iniciado sob a regra de execucao em 2 blocos.

Caveat de poder: os intervalos sao largos (SE de 0,019R a 0,057R), entao um efeito pequeno (< 0,1R) nao pode ser descartado; porem o desenho buscava `E_liq >= 0,05R`, e o ponto estimado e negativo ou proximo de zero em todas as variantes.
