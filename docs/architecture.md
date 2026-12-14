# Arquitetura e Código

## 1. Stack Tecnológica Real

* **Linguagem / Runtime:** Python 3.9 (Ambiente Virtual Linux x86_64).
* **Conector de Mercado:** `ccxt` (KuCoin Futures / Contratos Perpétuos).
* **Persistência Local:** SQLite 3 (`data/bot.db`).
* **Interface Terminal (TUI):** `textual` e `rich`.
* **Interface Web Mobile:** `aiohttp` + HTML/CSS/JS (`fast_dashboard.py`); `web_dashboard.py` (Streamlit/Plotly) é a superfície legada.
* **Gerenciador de Processos:** `run_production.py` (supervisor multiprocesso), Systemd (`cryptobot-dashboard.service`) e scripts Bash de PID (`data/bot.pid`).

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
├── runtime/               # Isolamento de processos, IPC e supervisão
│   ├── ipc.py             # Fila limitada (descarta snapshot antigo) + feed
│   ├── workers.py         # Entrypoints dos processos de trading e dashboard
│   ├── supervisor.py      # Watchdog do dashboard e shutdown gracioso
│   └── settings.py        # Configuração do runtime (env)
├── main.py                # Loop principal de execução do robô
├── fast_dashboard.py      # Servidor web aiohttp (HTML/CSS/JS + API/WebSocket)
├── run_production.py      # Entrypoint de produção (supervisor dos 2 processos)
├── web_dashboard.py       # Dashboard web legado (Streamlit)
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
4. **Camada de Apresentação (`fast_dashboard.py` / `tui/`):**
   - Consome `tui/fetcher.py` para histórico e o snapshot IPC do motor para estado ao vivo.
   - Consulta o SQLite em WAL: leitores do dashboard nunca bloqueiam a escrita do motor.

---

## 4. Decisões Arquiteturais Registradas

* **Decisão 1:** Manter o banco em SQLite local simples sem dependência de serviço externo para garantir resiliência máxima na VM.
* **Decisão 2:** O Dashboard Web opera em processo isolado (`cryptobot-dashboard.service`) na porta 8501 para não interferir na latência do loop principal em `main.py`.

---

## 5. Runtime de Produção (Isolamento de Processos)

Entrypoint único: `python run_production.py` (ou `--self-test` para validar a inicialização conjunta sem exchange).

```text
run_production.py (Supervisor)
├── processo "cryptobot-trading"  → runtime/workers.py::run_trading_worker
│     main.Bot: exchange, estratégia, ordens, SQLite (WAL)
└── processo "cryptobot-dashboard" → runtime/workers.py::run_dashboard_worker
      fast_dashboard (aiohttp): HTML/CSS/JS + /api/status + /ws/status
      ↑ SnapshotFeed (IPC)      ↓ SnapshotPublisher (IPC)
      └──── multiprocessing.Queue(maxsize=DASHBOARD_SNAPSHOT_QUEUE) ────┘
```

* **Isolamento real:** trading e dashboard são processos distintos (`multiprocessing` com contexto `spawn`), sem GIL nem event loop compartilhados. Uma UI lenta, uma leitura de histórico ou uma serialização JSON não atrasam envio/cancelamento de ordens.
* **IPC não bloqueante:** o motor publica snapshots leves (heartbeat, preço/saldo em cache, posição, PnL, circuit breaker, pendência) com `put_nowait`. Se a fila encher, o snapshot mais antigo é descartado; o motor nunca espera o dashboard.
* **Resiliência:** watchdog reinicia apenas o dashboard (com limite/backoff configurável). Se o motor sair, **não** há restart automático: o código de saída é registrado e o dashboard permanece para inspeção.
* **Shutdown gracioso:** `SIGINT`/`SIGTERM` → `stop_event` compartilhado → o motor termina o ciclo, cancela ordens pendentes de entrada, preserva o stop protetivo de posição aberta e fecha a conexão; o dashboard encerra o `AppRunner` e o feed.
* **WebSocket protegido:** `/ws/status` com limite de clientes, throttle por cliente, timeout de envio, heartbeat e remoção automática ao desconectar. O polling HTTP de 60s continua como fallback.
* **Segurança:** rotas protegidas por Bearer token e/ou Basic Auth (`DASHBOARD_API_TOKEN`, `DASHBOARD_USER`/`DASHBOARD_PASSWORD`), comparação em tempo constante, `/health` público, validação de input no endpoint de controle e nenhuma credencial hardcoded. Sem credenciais configuradas a autenticação fica desabilitada (adequada só para localhost).
