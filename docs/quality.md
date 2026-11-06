# Garantia de Qualidade e Testes

## 1. Comandos Canônicos de Verificação

### A. Testes Unitários e Smoke
```bash
PYTHONPATH=.:core:strategies:tui ./.venv/bin/pytest tests/test_core_smoke.py
```

### B. Compilação Estática (Sintaxe e Imports)
```bash
PYTHONPATH=.:core:strategies:tui ./.venv/bin/python3 -c "
import py_compile
py_compile.compile('main.py', doraise=True)
py_compile.compile('web_dashboard.py', doraise=True)
py_compile.compile('dashboard.py', doraise=True)
py_compile.compile('tui/fetcher.py', doraise=True)
py_compile.compile('tui/app.py', doraise=True)
print('Static compilation: ALL PASSED')
"
```

### C. Auditoria Pré-execução System 1
```bash
python3 system1_audit.py cmd "<comando>"
python3 system1_audit.py code "<snippet>"
```

---

## 2. Regras de Qualidade e Linhas de Código

* **Auditoria Contínua:** Comandos com caminhos inexistentes ou executáveis fora de PATH são barrados pelo System 1.
* **Resiliência a Falhas:**
  - O SQLite é acessado com timeout de conexão e proteção de leitura (`file:...mode=ro`).
  - O coletor `fetcher.py` mantém fallbacks de cache para cotações e saldos caso haja timeout na API.
* **Isolamento de Processo:**
  - O dashboard web não bloqueia nem compete com a thread do robô.
