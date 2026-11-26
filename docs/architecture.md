# Arquitetura e Código

## 1. Stack Tecnológica Real

* **Linguagem / Runtime:** Python 3.9 (Ambiente Virtual Linux x86_64).
* **Conector de Mercado:** `ccxt` (KuCoin Futures / Contratos Perpétuos).
* **Persistência Local:** SQLite 3 (`data/bot.db`).
* **Interface Terminal (TUI):** `textual` e `rich`.
* **Interface Web Mobile:** `streamlit` e `plotly`.
* **Gerenciador de Processos:** Systemd (`cryptobot-dashboard.service`) e scripts Bash de PID (`data/bot.pid`).

---

## 2. Mapa de Diretórios e Código

```text
/home/opc/cryptobot/
├── core/                  # Módulos centrais de execução
│   ├── exchange.py        # Wrapper ccxt para KuCoin Futures, candles e ordens
│   ├── paper.py           # Simulador de paper trading
│   ├── trailing.py        # Lógica de trailing stop e break-even
│   └── database.py        # Funções utilitárias de banco
├── strategies/            # Estratégias operacionais
│   └── fimathe.py         # Algoritmo Fimathe (canais, subciclos, rompimento)
├── tui/                   # Camada de observabilidade e dashboards
│   ├── fetcher.py         # Coletor unificado de snapshot do robô e mercado
│   ├── app.py             # Aplicação TUI interativa (Textual)
│   └── plain_view.py      # Visão direta para scripts e stdout
├── data/                  # Banco SQLite (bot.db) e PIDs
├── logs/                  # Logs rotacionados de execução (bot.log)
├── tests/                 # Suíte de testes automatizados pytest
├── main.py                # Loop principal de execução do robô
├── web_dashboard.py       # Dashboard web responsivo mobile-first
└── system1_audit.py       # Auditoria estática pré/pós execução do System 1
```

---

## 3. Limites e Fluxo de Dados

1. **Exchange (`core/exchange.py`):**
   - Único ponto de contato com a API da KuCoin.
   - Trata chamadas com retry exponencial e normalização de precisão de lotes/preços.
   - Especificação completa de endpoints REST/WebSocket, autenticação, rate limits e códigos de erro em [`docs/KUCOIN_FUTURES_API.md`](KUCOIN_FUTURES_API.md).
2. **Estratégia (`strategies/fimathe.py`):**
   - Recebe DataFrame de candles normalizado.
   - Computa canais e emite sinais puros sem interagir diretamente com a rede.
3. **Persistência (`data/bot.db`):**
   - Tabela `estado`: chave-valor com posição aberta, estado diário e circuit breaker.
   - Tabela `ordens`: log imutável de ordens emitidas e preenchidas.
4. **Camada de Apresentação (`web_dashboard.py` / `tui/`):**
   - Consome `tui/fetcher.py`.
   - Consulta o SQLite em modo somente leitura (`mode=ro`).

---

## 4. Decisões Arquiteturais Registradas

* **Decisão 1:** Manter o banco em SQLite local simples sem dependência de serviço externo para garantir resiliência máxima na VM.
* **Decisão 2:** O Dashboard Web opera em processo isolado (`cryptobot-dashboard.service`) na porta 8501 para não interferir na latência do loop principal em `main.py`.
