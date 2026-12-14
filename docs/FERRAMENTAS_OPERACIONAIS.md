# Ferramentas Operacionais do Projeto CryptoBot

Este documento resume as ferramentas dos repositórios em `ferramentas/` disponibilizadas para uso direto no projeto por meio do ambiente `.venv_tools`, do pacote Python `tools/` e da CLI unificada `tools_cli.py` (ou wrapper `.\ferramentas.ps1`).

## Como Executar

No PowerShell, na raiz do projeto (`C:\Users\USER\Projects\cryptobot`):

```powershell
.\ferramentas.ps1 status
```

Ou diretamente via Python:

```powershell
.\.venv_tools\Scripts\python.exe tools_cli.py status
```

---

## Ferramentas Operacionais no Ambiente `.venv_tools`

| Ferramenta | Módulo | O que faz | Comando de Exemplo |
|---|---|---|---|
| **CCXT** | `tools.market` | Consulta tickers, especificações de contratos KuCoin Futures e candles OHLCV em +100 exchanges (padrão `kucoinfutures`). Veja [`docs/KUCOIN_FUTURES_API.md`](KUCOIN_FUTURES_API.md). | `.\ferramentas.ps1 ticker SOL/USDT:USDT` / `.\ferramentas.ps1 kucoin-contract SOL/USDT:USDT` |
| **TA-Lib** | `tools.indicators` | Calcula indicadores técnicos (EMA 9/21/50, RSI 14, MACD, Bollinger, ATR, ADX) e padrões de candles. | `.\ferramentas.ps1 indicators SOL/USDT:USDT --tf 5m --limit 200` |
| **QuantStats** | `tools.metrics` | Calcula Sharpe, Sortino, Calmar, Max Drawdown, Win Rate, Profit Factor, VaR/CVaR e gera tear sheet HTML. | `.\ferramentas.ps1 report --db data/bot.db --html logs/quantstats_report.html` |
| **Riskfolio-Lib** | `tools.portfolio` | Otimiza alocação de portfólio (HRP, Mean-Variance, CVaR) entre múltiplos ativos. | `.\ferramentas.ps1 optimize --symbols BTC/USDT,ETH/USDT,SOL/USDT --model HRP` |
| **QuantLib** | `tools.pricing` | Precifica opções europeias (Black-Scholes-Merton) e calcula gregas (Delta, Gamma, Vega, Theta, Rho). | `.\ferramentas.ps1 price-option --spot 150 --strike 160 --rate 0.05 --vol 0.7 --days 30 --type call` |
| **VectorBT** | `tools.backtest_vbt` | Backtest vetorizado rápido de cruzamento de médias móveis (uso apenas pesquisa/interno — Commons Clause v1.0). | `.\ferramentas.ps1 backtest-vbt SOL/USDT:USDT --tf 1h --limit 500 --fast 10 --slow 30` |
| **NautilusTrader** | `tools.nautilus_bridge` | Motor determinístico orientado a eventos (Rust/Cython/Python) com paridade entre backtest e execução real. | `.\ferramentas.ps1 nautilus-check` |
| **HftBacktest** | `tools.hft_bridge` | Simulador HFT com reconstrução de Order Book L2/L3, modelagem de latência e posição na fila. | `.\ferramentas.ps1 hft-check` |
| **Grid Expert** | `tools.grid_expert` | Especialista em Grid Trading (regime ADX/CHOP/KER/Hurst, skew GLFT, plano ATR/break-even e backtest). Veja [`docs/GRID_TRADING_EXPERT.md`](GRID_TRADING_EXPERT.md). | `.\ferramentas.ps1 grid-regime SOL/USDT:USDT` / `.\ferramentas.ps1 grid-plan SOL/USDT:USDT` / `.\ferramentas.ps1 grid-backtest SOL/USDT:USDT` |

---

## Repositórios que Exigem Ambiente Isolado / Toolchain Dedicado

Estes repositórios estão catalogados em `tools/registry.py` (`REQUER_AMBIENTE_ISOLADO`) porque exigem Docker, Python <= 3.12, compiladores C++/Rust/Cython, Postgres/Redis, PyTorch/GPU, chaves de API LLM ou Node.js/Electron (`pnpm`):

- **Freqtrade + FreqAI** (`GPL-3.0`, Python 3.12 / Docker)
- **Hummingbot** (`Apache-2.0`, Cython / Docker / Conda)
- **Jesse** (`MIT`, Postgres + Redis / Docker)
- **OpenAlice** (`AGPL-3.0`, Node.js >= 22 + `pnpm` + Electron)
- **Microsoft Qlib** (`MIT`, C++ / LightGBM / PyTorch)
- **FinRL** (`MIT`, PyTorch + Stable-Baselines3)
- **FinGPT** (`MIT`, PyTorch + Transformers + GPU)
- **Microsoft RD-Agent** (`MIT`, Docker + Qlib + LLM API)
- **AI Hedge Fund** (`MIT`, `langchain-*` + LLM API)
- **OpenBB** (`Apache-2.0`, SDK modular pesado em venv dedicado)
