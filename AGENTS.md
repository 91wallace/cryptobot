# System 1 & Laya Core Operational Directives

Este projeto opera sob o paradigma de cognição em dois sistemas: **System 1 (Decisão Rápida & Auditoria Contínua)** e **System 2 (LLM / Raciocínio Profundo)**, compatibilizado com os padrões de harness do Vibe Coding Toolkit.

---

## 1. Produto e Stack

* **Produto e Escopo:** [`PRODUCT.md`](PRODUCT.md)
* **Arquitetura de Código:** [`docs/architecture.md`](docs/architecture.md)
* **Design & Interfaces:** [`docs/design.md`](docs/design.md)
* **Critérios de Qualidade & Testes:** [`docs/quality.md`](docs/quality.md)
* **Stack:** Python 3.9, Textual (TUI), Streamlit + Plotly (Web), SQLite (`data/bot.db`), ccxt (KuCoin Futures).

---

## 2. Comandos Canônicos

* **Iniciar o robô:** `./start_bot.sh`
* **Status completo:** `./status_bot.sh`
* **Parar o robô:** `./stop_bot.sh`
* **Executar testes:** `PYTHONPATH=.:core:strategies:tui ./.venv/bin/pytest tests/test_core_smoke.py`
* **Compilação estática:** `PYTHONPATH=.:core:strategies:tui ./.venv/bin/python3 -m py_compile main.py web_dashboard.py dashboard.py`
* **Auditoria System 1:** `python3 system1_audit.py cmd "<comando>"` ou `python3 system1_audit.py code "<snippet>"`
* **Dashboard Web:** `sudo systemctl restart cryptobot-dashboard.service` ou `./dashboard_web.sh restart`

---

## 3. Princípio Intrínseco do System 1 (Pré-LLM)

Antes de propor qualquer alteração extensa, pesquisa cega ou planejamento:
1. **Decisões Tipadas Fechadas:** Priorize classificações categóricas e evite explicações prolixas desnecessárias.
2. **Descoberta Comportamental:** Utilize o motor comportamental `jg` (Jevgrep) antes de buscas de texto bruto genéricas.

---

## 4. Auditoria Obrigatória Pós-LLM (Anti-Alucinação Operacional)

A LLM **nunca** deve afirmar que um comando ou script "vai funcionar de primeira" sem que o **System 1** tenha auditado:

### A. Auditoria de Comandos de Terminal
Antes de sugerir um comando para o usuário ou executá-lo:
* **Validação de PATH:** Verificar se os binários e executáveis realmente existem no ambiente local (`shutil.which` / runtime).
* **Validação de Sistema Operacional:** Bloquear ou converter comandos incompatíveis com o ambiente (ex.: comandos Linux rodando no Windows/PowerShell sem adaptação).
* **Validação de Caminhos:** Checar se diretórios e arquivos referenciados existem no disco antes de declarar como prontos.
* **Ferramenta de Auditoria:** O script `system1_audit.py` deve ser acionado para obter a decisão (`PASS`, `CAUTION` ou `REJECT`).

### B. Auditoria de Código e Lógica
* Qualquer snippet sugerido (Python, JSON, etc.) deve passar por validação de sintaxe e compilação estática (`compile()`, `json.loads`) antes de ser entregue.
* Caso haja erros ou alertas de runtime, o agente deve corrigir a proposta internamente antes de emitir a resposta final.

---

## 5. Diretriz de Acesso e Operação na VM Oracle

* **Host SSH:** `oracle-vm` (endereço, usuário e chave configurados privadamente em `~/.ssh/config`).
* **Diretório do Projeto Remoto:** `/home/opc/cryptobot`
* **Ambiente Virtual Remoto:** `/home/opc/cryptobot/.venv`
* **Controle de Execução:** Utilizar diretamente os comandos e scripts remotos (`start`, `status`, `stop` ou `ssh oracle-vm "..."`).
* **Relatório de Status (`status`):** Sempre que o usuário perguntar `status`, mostrar obrigatoriamente o **PnL em porcentagem (%) de cada dia** e o **total acumulado dos últimos 30 dias** (em USDT e %).
* **Sincronização de Código:** Para atualizar código na VM sem usar GitHub, enviar arquivos via `scp <arquivo> oracle-vm:/home/opc/cryptobot/<caminho>` ou pacote `.zip`.

---

## 6. Acordos de Trabalho & Continuidade

* Completar tarefas autorizadas com a menor mudança suficiente, preservando alterações locais, segurança e regras existentes.
* Em caso de bloqueio ou erro, reportar a causa verificada, o que foi concluído e a ação necessária para retomar.
* Manter a documentação sincronizada com modificações de comportamento, schema ou comandos.
* **Checkpoint Obrigatório:** Sempre que fizermos alterações no código ou configuração, criar um checkpoint (commit/tag git ou backup datado) antes ou imediatamente após a mudança para permitir rollback seguro em caso de problemas.
* **Sincronização Obrigatória com a VM:** Todas as alterações realizadas localmente devem ser refletidas na VM (`oracle-vm:/home/opc/cryptobot`) via `scp` e os serviços afetados (bot e/ou dashboard) devem ser reiniciados e validados.
* **Política Permanente de Dados de Pesquisa:** Seguir estritamente o ciclo **coletar -> processar -> pesquisar -> consolidar -> descartar**. Acumular conhecimento (relatórios, métricas consolidadas, parâmetros e código), nunca dados brutos (datasets históricos, candles, logs on-chain, snapshots de mercado, arquivos Parquet ou bancos temporários). Registrar no relatório/conhecimento quando a reprodução de uma pesquisa depender de nova aquisição de dados.
* **Execução Pesada e Pesquisas no Kaggle (Obrigatório):** Pesquisas quantitativas, backtests pesados, varreduras de parâmetros e cargas intensivas devem ser executadas no ambiente Kaggle via Kaggle MCP (`kaggle-mcp-runner`), evitando processamento pesado neste ambiente ou na VM de produção, salvo impedimento técnico justificado (ver [`.agents/rules/kaggle_research_offload.md`](.agents/rules/kaggle_research_offload.md)).
* **Fork Obrigatório de Estratégia:** Toda alteração de lógica de estratégia (sinal, direção, stop, sizing, grade, filtros ou regra de execução que mude decisões) deve criar um **novo fork**: nova classe, novo `name` e novo `strategy_id` versionado (ex.: `_V2`), mantendo a estratégia anterior registrada, documentada e inalterada para comparação e rollback. Nunca reutilizar `name` ou `strategy_id` existentes; o `StrategyRegistry` recusa a substituição. Refatoração sem mudança de comportamento só pode editar a estratégia existente com teste de equivalência; correção de defeito que altere resultados históricos também preserva a versão anterior. Registrar o fork em `docs/<familia>/experiment-log.md` e, se houver hipótese de pesquisa, no catálogo/pré-registro do Quant Lab.
