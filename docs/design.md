# Design e Interface

## 1. Direção Visual e Experiência

* **Público:** Operador visualizando o robô prioritariamente por smartphone (navegação móvel rápida) ou terminal SSH.
* **Paleta de Cores:** Dark mode inspirado em terminais profissionais de trading (Binance / Bybit):
  - Fundo principal: `#0b0e14`
  - Cards e containers: `#181a20`
  - Bordas e divisores: `#2b313a`
  - Long / Lucro: `#0ecb81` (Verde esmeralda)
  - Short / Prejuízo / Stop: `#f6465d` (Vermelho)
  - Entrada / Alerta: `#f0b90b` (Amarelo Binance)
  - Textos secundários: `#848e9c`

---

## 2. Layout Mobile-First (`web_dashboard.py`)

1. **Header de Topo:**
   - Exibição de par (`SOL/USDT`), timeframe (`5m`), status de execução (badge verde/vermelho pulsante) e cotação atual.
2. **Gráfico Prioritário no Topo:**
   - Candles interativos Plotly dimensionados para tela de smartphone.
   - Linhas horizontais dinâmicas com anotações claras de Entrada, Stop Loss e Take Profit.
   - Botão rápido de atualização e timestamp UTC.
3. **Card Hero da Posição Ativa:**
   - Badge LONG / SHORT, tempo decorrido, PnL Não Realizado com destaque visual e grid 2x2 com preços-chave.
4. **Resumo Operacional (KPIs):**
   - Win/Loss rate, Patrimônio total com saldo livre/em margem, PnL de hoje e acumulado dos últimos 30 dias.
5. **Abas Inferiores:**
   - Histórico diário detalhado, log de ordens recentes, visão TradingView completa e logs do robô.

---

## 3. Terminal TUI (`tui/app.py`)

* Utiliza biblioteca Textual com grid responsivo de 4 cards superiores (Status, PnL, Posição e Circuit Breaker) e painéis divididos para livro de ordens recentes e logs com auto-scroll.
