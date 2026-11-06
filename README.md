# CryptoBot - Fimathe Automated Crypto Trading

Robô algorítmico de alta frequência baseado na técnica Fimathe para pares de criptoativos em KuCoin Futures (SOL/USDT:USDT).

---

## 🎯 Objetivo e Produto

Automatizar operações em contratos perpétuos com gerenciamento estrito de risco:
* Estratégia de canais e subciclos Fimathe (versão `lite-3.8`).
* Gestão dinâmica de ordens, Stop Loss trailing e Take Profit 2 níveis.
* Circuit Breaker contra sequências de perdas.
* Observabilidade completa via **Terminal TUI (Textual)** e **Dashboard Web Mobile (Streamlit)**.

Consulte [`PRODUCT.md`](PRODUCT.md) para especificações completas de regras e escopo.

---

## 🚀 Como Iniciar

### 1. Pré-requisitos
* Python 3.9+ com ambiente virtual `.venv` configurado.
* Chaves de API KuCoin Futures configuradas em `.env`.

### 2. Comandos Canônicos

```bash
# Iniciar o robô em background
./start_bot.sh

# Verificar status com PnL diário e acumulado de 30 dias
./status_bot.sh

# Parar o robô com segurança
./stop_bot.sh

# Abrir o Dashboard TUI (Terminal)
./dashboard.sh
# ou modo texto direto:
./dashboard.sh --plain

# Controle do Dashboard Web Mobile (Porta 8501)
./dashboard_web.sh status
./dashboard_web.sh restart
```

---

## 📚 Documentação do Projeto

* [`PRODUCT.md`](PRODUCT.md): Definição de regras de produto, MVP, fluxos e limites operacionais.
* [`AGENTS.md`](AGENTS.md): Diretrizes do System 1 / System 2, regras de VM Oracle e acordos de trabalho para agentes IA.
* [`CLAUDE.md`](CLAUDE.md): Ponto de entrada canônico que importa as instruções de `AGENTS.md`.
* [`docs/architecture.md`](docs/architecture.md): Arquitetura dos módulos Python, SQLite `data/bot.db`, Exchange e fluxo de dados.
* [`docs/design.md`](docs/design.md): Design tokens e UX do Dashboard Web Mobile e do Terminal TUI.
* [`docs/quality.md`](docs/quality.md): Roteiro de testes, checagens estáticas e critérios de aceitação.
* [`docs/onboarding.md`](docs/onboarding.md): Guia de preparação do ambiente, variáveis e inicialização na VM.
* [`docs/setup.md`](docs/setup.md): Matriz de adoção do Vibe Coding Toolkit e evidências técnicas.
