# FIMATHE - ARQUIVADO

**Status: ARQUIVADO.** Não aprovado para paper trading nem para capital real.

## Evidência

- Fase 3 em 730 dias (XAU/USD, EUR/USD, GBP/USD): **0/66 configurações promissoras** (65 sem edge demonstrado, 1 inconclusiva).
- SOL/USDT em 730 dias (fases anteriores): nenhuma configuração promovida; melhor célula PCM em +0,012R. Não é prova de ausência de edge, mas é evidência negativa consistente.
- Exploratório de 90 dias em SOL/USDT (proxy do motor CA+C1, sem bid/ask): 13 a 81 operações por variante; **falhou na porta A10** (n requerido: 177 para TP-1H e 440 para TP-2H com Δ=0,10R). Classificação: INCONCLUSIVO.
- Etapas 4-8 da v1.2.1 (regras completas, execução, motor, V04, porta A10) **canceladas**.
- A v1.2.1 nunca foi implementada integralmente; não há resultado empírico que a valide.

## Referência

- Commit de referência do arquivamento: `122e1ff`
- Especificação: FIMATHE v1.2.1 (documento externo; não congelado neste repositório).
- Módulo puro arquivado: `research/fimathe_v121/` (geometria 6.1-6.3 e pivôs 8.2; 12 testes verdes no momento do arquivamento).

## Exceção de produção

`strategies/fimathe.py` **permanece** no lugar: é importado por `strategies/__init__.py` e `strategies/strategy.py`.

## Por que não há teste confirmatório

Dados históricos com bid/ask separado para SOL/USDT: apenas ~12 meses públicos (bookTicker Binance Futures, 2023-05 a 2024-04), abaixo do mínimo de 3 anos da v1.2.1. Sem dados e sem implementação completa, qualquer número seria exploratório.
