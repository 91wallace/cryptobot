# Preparação e Onboarding Local

## 1. Pré-requisitos do Ambiente

* **Sistema Operacional:** Oracle Linux 9 / RHEL compatível (Linux x86_64).
* **Python:** 3.9+ instalado no sistema.
* **Node.js / npx:** 20+ para ferramentas e hooks (`impeccable`).

---

## 2. Configuração do Ambiente Virtual

```bash
# Navegar até a raiz
cd /home/opc/cryptobot

# Criar e ativar venv (se necessário)
python3 -m venv .venv
source .venv/bin/activate

# Instalar dependências
pip install -r requirements.txt
```

---

## 3. Variáveis de Ambiente (`.env`)

Copie `.env.example` para `.env` e preencha as credenciais da API da KuCoin:

```ini
KUCOIN_API_KEY=
KUCOIN_API_SECRET=
KUCOIN_API_PASSPHRASE=
MODO_PAPER=false
SYMBOL=SOL/USDT:USDT
TIMEFRAME=5m
MERCADO_TIPO=futures
MARGIN_MODE=cross
ALAVANCAGEM_MAX=5
```

---

## 4. Inicialização dos Serviços

* **Robô em Background:** `./start_bot.sh`
* **Checagem de Status:** `./status_bot.sh`
* **Dashboard Web (Systemd):**
  ```bash
  sudo systemctl restart cryptobot-dashboard.service
  sudo systemctl status cryptobot-dashboard.service
  ```
