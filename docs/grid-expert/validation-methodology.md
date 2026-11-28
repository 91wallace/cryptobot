# Metodologia de Validação — Fase 12 (`v2.2.0`)

- **Motor `v2.2.0`:** arrays NumPy pré-extraídos mantendo paridade matemática com `v2.1.0`, adicionando `Dynamic Grid Levels`, `margin_reserve_pct`, `economic_filter` e métricas completas de eficiência de capital.
- **Estresse Probabilístico:** `30` sementes reproduzíveis (`101..130`) em `M2T`, `FillProb` e cenários combinados adversos, reportando mediana, média, percentis `p05/p25/p75/p95`, pior caso e `%` lucrativas.
- **Classificação:** `GE_CONSOLIDATED_L10` atingiu todos os limiares quantitativos de pesquisa em estresse e multiativos (`PAPER_TRADING_CANDIDATE`, Shadow B2).
