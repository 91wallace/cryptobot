---
trigger: always_on
description: Usar obrigatoriamente o Kaggle MCP (skill kaggle-mcp-runner) para pesquisas, backtests pesados e processamento intensivo, evitando carga alta no ambiente local.
---

# Regra de Execucao Pesada e Pesquisa via Kaggle MCP

Toda pesquisa quantitativa e trabalho computacionalmente pesado neste projeto **deve ser executado no ambiente Kaggle por meio do MCP oficial do Kaggle**, seguindo rigorosamente as guardrails da skill `kaggle-mcp-runner` (`/root/.agents/skills/kaggle-mcp-runner/SKILL.md`).

## 1. Quando Usar Kaggle (Padrao Obrigatorio)

Despachar para o Kaggle sempre que a tarefa envolver:
- Execucao de ondas/familias do Quant Lab (`research/quant_lab/`), backtests longos, multi-ativo ou multi-janela.
- Varreduras de parametros (`VectorBT`, `NautilusTrader`, `HftBacktest`), otimizacoes, walk-forward e simulacoes bootstrap/Monte Carlo em larga escala.
- Treino, avaliacao ou inferencia de modelos de Machine Learning / Deep Learning / NLP (`LightGBM`, `PyTorch`, `Qlib`, etc.).
- Processamento, agregacao ou engenharia de features sobre datasets grandes de mercado ou L2/ticks.

## 2. Protecao do Ambiente Local e da VM

- **Evitar carga alta local:** nao rodar loops longos, grids massivos de backtest, coleta/processamento pesado de dados ou suites longas de integracao diretamente neste ambiente local ou na VM de producao (`oracle-vm`).
- **Permitido localmente:** edicao de codigo, compilacao estatica (`py_compile`), auditoria (`system1_audit.py`), validacao pre-voo (`preflight_job.py`), testes unitarios/smoke leves e operacoes de controle/status do bot em producao.

## 3. Excecoes Permitidas (Quando Kaggle Nao For Possivel)

Execucao local (ou na VM) so e permitida quando houver impedimento objetivo para rodar no Kaggle, como:
- Dependencia de estado local/privado indisponivel no Kaggle (ex.: banco operacional `data/bot.db`, acesso autenticado/IP restrito ou daemon WebSocket em tempo real).
- Falha de autenticacao/quota do Kaggle, bloqueio de rede exigida pela tarefa ou incompatibilidade tecnica do runtime Kaggle com alguma biblioteca indispensavel.

Em qualquer excecao:
1. Informar explicitamente o motivo pelo qual o Kaggle nao e viavel antes de executar localmente.
2. Rodar com o menor escopo/amostra suficiente para nao sobrecarregar o ambiente.

## 4. Guardrails Obrigatorias do `kaggle-mcp-runner`

Antes de qualquer despacho via Kaggle MCP:
1. **Pre-flight local obrigatorio:** executar `python3 /root/.agents/skills/kaggle-mcp-runner/scripts/preflight_job.py <job_dir>` e exigir codigo de saida `0` (usar `--allow-public` ou `--skip-summary-check` somente com autorizacao explicita do usuario).
2. **Privacidade e segredos:** manter notebooks e datasets novos como privados (`is_private: true`), respeitar `KAGGLE_PROTECTED_SLUGS` e nunca expor `KAGGLE_API_TOKEN`, `kaggle.json` ou credenciais em codigo, logs ou artefatos.
3. **Hardware e rede:** iniciar com CPU (`enable_gpu: false`, `enable_tpu: false`), habilitar GPU/TPU apenas quando necessario (verificando quota antes) e usar `enable_internet: false` em jobs offline.
4. **Orcamento de contexto e disco:** o script no Kaggle deve gerar resumo compacto (`report.md` ou `metrics.json`, <= 50-100 KB para leitura no contexto); downloads para disco acima de 20 MB (ou tamanho desconhecido) exigem confirmacao explicita do usuario.
5. **Polling e falhas:** no maximo 1-2 checagens rapidas por turno; em falha, ler apenas o final do log e limitar a 1-2 correcoes pontuais antes de reportar a causa raiz.
6. **Politica de dados:** retornar apenas conhecimento consolidado (metricas, relatorios, parametros), sem acumular datasets brutos localmente.
