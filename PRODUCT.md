# CryptoBot Apex Dinamics

> Especificação de regras de negócio, escopo, requisitos e critérios de aceitação do robô algorítmico.

---

## 1. Problema e Objetivo

Operações manuais em mercados futuros de criptoativos (KuCoin Futures) exigem monitoramento contínuo e são vulneráveis a hesitações e desvios de risco. O **CryptoBot** resolve isso executando a estratégia mecânica **Apex Dinamics (canais dinâmicos de oscilação, expansão matemática por níveis e rompimento)** com proteção automática (Stop Loss dinâmico, Break-even e Circuit Breaker).

---

## 2. Público e Funções

* **Trader/Operador:** Monitora status de execuções, PnL em tempo real, saldo e logs através da interface móvel ou terminal SSH.
* **Agente Autônomo / System 1:** Supervisiona integridade do processo, audita saídas e mantém sincronia entre a exchange e o banco de dados local.

---

## 3. Fluxos de Operação (MVP)

1. **Ciclo de Análise e Entrada:**
   - Coleta de candles (`5m`) do par alvo (`SOL/USDT:USDT`).
   - Identificação do canal de referência e zona neutra da estratégia Apex Dinamics.
   - Rompimento confirmado gera ordem a mercado com cálculo de lote baseado no risco máximo por trade.
2. **Ciclo de Gestão de Risco:**
   - Stop Loss posicionado no extremo oposto do canal.
   - Stop Loss dinâmico / trailing conforme o preço avança no subciclo.
   - Encerramento parcial / total no alvo Take Profit projetado.
3. **Ciclo de Circuit Breaker:**
   - Em caso de 3 stops consecutivos ou perda limite diária, pausa as operações automaticamente por um período de segurança definido em `data/bot.db`.
4. **Ciclo de Observabilidade:**
   - Armazenamento em SQLite (`data/bot.db`).
   - Apresentação visual no topo do Dashboard Web (`web_dashboard.py`) e Terminal TUI (`tui/app.py`).

---

## 4. Fora de Escopo

* Trading com múltiplos pares simultâneos no mesmo processo (cada processo cuida de um par isolado).
* Modificações de código em tempo de execução sem auditoria do System 1.
* Operações alavancadas acima do limite estipulado no `.env` (máximo `5x Cross`).

---

## 5. Requisitos e Regras de Negócio

* **Moeda Alvo:** `SOL/USDT:USDT` (KuCoin Futures).
* **Timeframe:** `5m`.
* **Margem / Alavancagem:** Cross Margin 5x.
* **Persistência:** SQLite (`data/bot.db`) para ordens, estado, dia e circuit breaker.
* **Integridade Contábil:** PnL diário e acumulado de 30 dias calculado em USDT e %.

---

## 6. Critérios de Aceitação

* **Execução Segura:** O bot deve rodar em background gerenciado por PID (`data/bot.pid`).
* **Visualização:** Gráfico no topo do Dashboard Mobile com ordens ativas sobrepostas (Entrada, Stop, Alvo).
* **Auditoria Contínua:** Comandos sugeridos ou executados são auditados pelo System 1 (`system1_audit.py`).
