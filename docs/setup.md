# Setup e Evidências da Adoção do Vibe Coding Toolkit

## 1. Contexto e Fontes

* **Repositório do Toolkit:** `https://github.com/soumatheusgomes/vibe-coding-toolkit`
* **Data da Adoção:** 19/10/2026
* **Ambiente Alvo:** VM Oracle Linux (`/home/opc/cryptobot`)
* **Stack:** Python 3.9, ccxt, SQLite, Textual, Streamlit, Plotly

---

## 2. Matriz de Componentes e Decisões

| Componente | Ação / Razão | Escopo | Estado e Evidência |
|---|---|---|---|
| **`AGENTS.md`** | Unificado com as diretrizes do System 1, regras de VM Oracle e convenções de continuidade do toolkit. | Projeto | Concluído e verificado. |
| **`CLAUDE.md`** | Criado apontando canonicamente para `@AGENTS.md`. | Projeto | Concluído. |
| **`PRODUCT.md`** | Criado a partir do template do toolkit especificando o robô Fimathe, regras e critérios de aceite. | Projeto | Concluído. |
| **`README.md`** | Atualizado com mapa de comandos, documentação e links. | Projeto | Concluído. |
| **`docs/architecture.md`** | Documentação técnica da stack, módulos e fluxo de dados. | Projeto | Concluído. |
| **`docs/design.md`** | Diretrizes visuais, tokens e layout mobile-first / TUI. | Projeto | Concluído. |
| **`docs/onboarding.md`** | Guia de preparação local, venv e inicialização. | Projeto | Concluído. |
| **`docs/quality.md`** | Comandos de testes, compilação estática e auditoria System 1. | Projeto | Concluído. |
| **`impeccable`** | Instalado via `npx impeccable install` com design hook e engine `linux-x64`. | Projeto (`.agents`) | Instalado e ativo. |
| **`tests/test_core_smoke.py`** | Criado smoke test automatizado para verificar integridade de `BotDataFetcher` e `BotSnapshot`. | Projeto (`tests/`) | Executado e passando (2/2). |
| **Next.js / Drizzle** | Declarado **não aplicável** (o projeto é um robô de trading em Python + Streamlit). Preservado sem substituições artificiais. | - | Dispensado conforme diretriz do toolkit. |

---

## 3. Evidências de Checagens Executadas

1. **Testes pytest:**
   - Comando: `PYTHONPATH=.:core:strategies:tui ./.venv/bin/pytest tests/test_core_smoke.py`
   - Resultado: 2 passed em 0.30s.
2. **Compilação Estática:**
   - Comando: `py_compile` em `main.py`, `web_dashboard.py`, `dashboard.py`, `tui/fetcher.py` e `tui/app.py`.
   - Resultado: `ALL PASSED`.
3. **Serviço do Dashboard:**
   - Comando: `systemctl status cryptobot-dashboard.service`
   - Resultado: Ativo e respondendo HTTP 200 na porta 8501.
