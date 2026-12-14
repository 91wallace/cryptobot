# TRADING_TOOLS_CATALOG.md — Catálogo Técnico do Ecossistema de Trading e Inteligência Financeira

**Data da Análise:** 2026-11-25  
**Escopo:** 18 repositórios clonados em `ferramentas/` (análise estática de código-fonte, licenças, estrutura de diretórios e metadados de build).

---

## 1. Sumário Navegável

1. [Sumário Navegável](#1-sumário-navegável)
2. [Resumo Executivo](#2-resumo-executivo)
3. [Metodologia de Investigação](#3-metodologia-de-investigação)
4. [Inventário dos 18 Repositórios](#4-inventário-dos-18-repositórios)
5. [Especificações Técnicas Individuais (18 Projetos)](#5-especificações-técnicas-individuais-18-projetos)
6. [Matrizes Comparativas Globais](#6-matrizes-comparativas-globais)
7. [Mapeamento de Funcionalidades Sobrepostas](#7-mapeamento-de-funcionalidades-sobrepostas)
8. [Catálogo Consolidado de Capacidades](#8-catálogo-consolidado-de-capacidades)
9. [Proposta de Arquitetura Integrada](#9-proposta-de-arquitetura-integrada)
10. [Análise de Compatibilidade de Licenças](#10-análise-de-compatibilidade-de-licenças)
11. [Riscos, Limitações e Recomendações Técnicas](#11-riscos-limitações-e-recomendações-técnicas)
12. [Referências Verificáveis & Pendências](#12-referências-verificáveis--pendências)

---

## 2. Resumo Executivo

Este catálogo consolida a investigação técnica de **18 projetos** do ecossistema open-source e source-available de trading algorítmico, inteligência artificial financeira, dados de mercado, backtesting, gestão de risco e análise quantitativa.

**Principais conclusões arquiteturais:**
- **Núcleo de Execução e Backtest Determinístico:** `NautilusTrader` (Rust/Cython/Python, LGPL-3.0) destaca-se pela paridade entre backtest e produção orientada a eventos; `Freqtrade` (Python, GPL-3.0) oferece o pacote mais completo "pronto para uso" em cripto com ML (`FreqAI`); `Hummingbot` (Python/Cython, Apache-2.0) lidera em *market making* e arbitragem multi-exchange.
- **Conectividade Padronizada:** `CCXT` (MIT) é o padrão de fato para normalização REST/WebSocket em exchanges cripto, sendo dependência direta de `Freqtrade`, `Jesse` e diversos adaptadores.
- **IA, LLMs e Agentes:** `OpenAlice` (TypeScript/Node/Electron, AGPL-3.0) implementa orquestração de agentes orientada a arquivos e pacotes de corretoras (`uta-broker-*`); `Microsoft Qlib` (MIT) e `RD-Agent` (MIT) cobrem pesquisa quantitativa e automação de experimentos; `FinRL` (MIT) foca em RL; `FinGPT` (MIT) em LLMs financeiros; `AI Hedge Fund` (MIT) em simulação multiagente educacional/experimental.
- **Atenção Crítica a Licenças:** `OpenAlice` (AGPL-3.0), `Freqtrade` (GPL-3.0) e `VectorBT` (Apache-2.0 + **Commons Clause v1.0**, que restringe venda/serviço comercial) impõem restrições severas caso incorporados diretamente em produtos comerciais fechados.

---

## 3. Metodologia de Investigação

1. **Clonagem local (`--depth 1`)** dos 18 repositórios em `ferramentas/`.
2. **Inspeção direta** de `LICENSE*`, `pyproject.toml`, `package.json`, `Cargo.toml`, estrutura de diretórios e módulos principais.
3. **Classificação rigorosa:** funcionalidades verificadas no código-fonte/estrutura foram separadas de recursos não verificados ou experimentais. Nenhum benchmark ou rentabilidade foi presumido sem evidência.

---

## 4. Inventário dos 18 Repositórios

| # | Projeto | Categoria | Branch @ Commit | Licença (Arquivo) | Linguagens Principais |
|---:|---|---|---|---|---|
| 01 | **NautilusTrader** | Motor / Backtest | `develop@cd46084` | LGPL-3.0 (`LICENSE`) | Rust, Cython, Python |
| 02 | **Freqtrade + FreqAI** | Motor / ML | `develop@590cb97` | GPL-3.0-only (`LICENSE`) | Python (>=3.12) |
| 03 | **Hummingbot** | Market Making / Arb | `master@3351ada` | Apache-2.0 (`LICENSE`) | Python, Cython |
| 04 | **Jesse** | Motor / Backtest | `master@5b97b13` | MIT (`LICENSE`) | Python |
| 05 | **OpenAlice** | Agentes IA / Trading | `master@91a316d` | AGPL-3.0 (`LICENSE`) | TypeScript, Node, Electron |
| 06 | **Microsoft Qlib** | Pesquisa Quant / IA | `main@5435523` | MIT (`LICENSE`) | Python, C++ |
| 07 | **FinRL** | Reinforcement Learning | `master@5df023e` | MIT (`LICENSE`) | Python |
| 08 | **FinGPT** | LLM Financeiro | `master@464916b` | MIT (`LICENSE`) | Python |
| 09 | **Microsoft RD-Agent** | Pesquisa Autônoma IA | `main@484776c` | MIT (`LICENSE`) | Python |
| 10 | **AI Hedge Fund** | Multiagentes LLM | `main@5c553b5` | MIT (`LICENSE`) | Python |
| 11 | **OpenBB** | Dados / Inteligência | `develop@f0f1852` | Apache-2.0 (`LICENSE`) | Python, TypeScript |
| 12 | **CCXT** | Conectividade Exchanges | `master@f79f999` | MIT (`LICENSE.txt`) | JS/TS, Python, PHP, Go, C#, Java |
| 13 | **VectorBT** | Backtest Vetorizado | `master@9ac1b69` | Commons Clause v1.0 (`LICENSE.md`) | Python, Numba, Rust |
| 14 | **HftBacktest** | HFT / Order Book | `master@5f3ec40` | MIT (`LICENSE`) | Rust, Python |
| 15 | **Riskfolio-Lib** | Risco / Portfólio | `master@344b899` | BSD-3-Clause (`LICENSE.txt`) | Python |
| 16 | **QuantLib** | Precificação / Quant | `master@b54c7c5` | BSD-style (`LICENSE.TXT`) | C++ |
| 17 | **QuantStats** | Métricas / Relatórios | `main@d1a214f` | Apache-2.0 (`LICENSE.txt`) | Python |
| 18 | **TA-Lib** | Indicadores Técnicos | `main@6435b2a` | BSD-style (`LICENSE`) | C |

---

## 5. Especificações Técnicas Individuais (18 Projetos)

### 01. NautilusTrader (`ferramentas/nautilus_trader`)
- **Identificação:** `nautechsystems/nautilus_trader` | Branch `develop@cd46084` | Licença: **LGPL-3.0** | Linguagens: Rust (`crates/`), Cython/Python (`python/`).
- **Visão Geral:** Plataforma de trading algorítmico orientada a eventos com paridade determinística entre backtest e execução real.
- **Arquitetura & Módulos:** Núcleo em Rust (`crates/`) para latência ultra-baixa, barramento de mensagens, cache, `ExecutionEngine`, `RiskEngine`, `Portfolio`, `DataEngine` e adaptadores para exchanges (Binance, Bybit, OKX, Interactive Brokers, etc.).
- **Capacidades:** Backtest orientado a eventos (L1/L2/L3, ticks, barras), simulação de latência e liquidez, multiativo, multi-exchange, reconciliação de ordens/posições, kill switch.
- **Reaproveitamento:** Uso como biblioteca/motor principal (LGPL-3.0 permite uso em serviço/aplicação mantendo alterações no próprio Nautilus sob LGPL).

### 02. Freqtrade + FreqAI (`ferramentas/freqtrade`)
- **Identificação:** `freqtrade/freqtrade` | Branch `develop@590cb97` | Licença: **GPL-3.0-only** | Python `>=3.12`.
- **Visão Geral:** Bot completo de trading cripto com backtesting, otimização (Hyperopt) e módulo de ML adaptativo (`FreqAI`).
- **Arquitetura & Módulos:** `freqtrade/` (bot, exchange via `ccxt`, strategy, optimize, freqai, rpc/telegram/api), `ft_client/`, `docker/`.
- **Capacidades:** Paper trading (dry-run), live trading, trailing stop, ROI tables, proteção contra drawdown/stoploss, UI Web + API REST + Telegram.
- **Limitações/Licença:** **GPL-3.0** exige que qualquer código derivado ou linkado diretamente seja também GPL-3.0. Melhor usado como **serviço independente** via API REST/RPC.

### 03. Hummingbot (`ferramentas/hummingbot`)
- **Identificação:** `hummingbot/hummingbot` | Branch `master@3351ada` | Licença: **Apache-2.0** | Python, Cython.
- **Visão Geral:** Framework especializado em *market making*, arbitragem e gestão de liquidez em CEXs e DEXs.
- **Arquitetura & Módulos:** `hummingbot/` (connectors, core, strategy, client), `controllers/`, `scripts/`.
- **Capacidades:** Conectores nativos CEX/DEX, estratégias V2 com `controllers`, paper trading, CLI interativa, Docker.
- **Reaproveitamento:** Licença Apache-2.0 amigável para uso comercial e integração por adaptadores/serviço.

### 04. Jesse (`ferramentas/jesse`)
- **Identificação:** `jesse-ai/jesse` | Branch `master@5b97b13` | Licença: **MIT** | Python.
- **Visão Geral:** Framework para desenvolvimento, backtest e otimização de estratégias cripto com sintaxe limpa.
- **Arquitetura & Módulos:** `jesse/` (strategies, indicators, modes/backtest_mode, services, store).
- **Capacidades:** Backtest multi-timeframe, otimização genética/Optuna, métricas detalhadas, suporte a live trading (via plugin/módulo).
- **Reaproveitamento:** Licença MIT; excelente referência de API de estratégia e métricas.

### 05. OpenAlice (`ferramentas/OpenAlice`)
- **Identificação:** `TraderAlice/OpenAlice` | Branch `master@91a316d` | Versão `0.95.0` | Licença: **AGPL-3.0** | TypeScript, Node.js, Electron, Turborepo.
- **Visão Geral:** *"File-based trading agent engine"* — motor de orquestração de agentes de IA para pesquisa financeira e execução via pacotes de corretoras (`packages/uta-broker-*`).
- **Arquitetura & Módulos:** `apps/`, `packages/` (inclui `cli`, `uta-broker-*`), `services/`, `scripts/`, `plans/`.
- **Limitações/Licença:** **AGPL-3.0** — se modificado e exposto em rede/SaaS, exige abertura do código-fonte. Ideal apenas como **serviço isolado** ou referência arquitetural.

### 06. Microsoft Qlib (`ferramentas/qlib`)
- **Identificação:** `microsoft/qlib` | Branch `main@5435523` | Licença: **MIT** | Python, C++.
- **Visão Geral:** Plataforma de pesquisa quantitativa orientada a IA (Alpha factors, modelos ML/DL, backtest de portfólio).
- **Arquitetura & Módulos:** `qlib/` (`data`, `model`, `strategy`, `backtest`, `contrib`, `workflow`).
- **Capacidades:** Pipeline completo de dados → features (Alpha158/Alpha360) → modelos (LightGBM, PyTorch, Transformers) → backtest e análise de portfólio.

### 07. FinRL (`ferramentas/FinRL`)
- **Identificação:** `AI4Finance-Foundation/FinRL` | Branch `master@5df023e` | Licença: **MIT** | Python.
- **Visão Geral:** Framework de *Deep Reinforcement Learning* (DRL) para finanças (PPO, A2C, DDPG, SAC, TD3 via Stable-Baselines3/ElegantRL).
- **Arquitetura & Módulos:** `finrl/` (`meta/env_*`, `agents/`, `applications/`).

### 08. FinGPT (`ferramentas/FinGPT`)
- **Identificação:** `AI4Finance-Foundation/FinGPT` | Branch `master@464916b` | Licença: **MIT** | Python.
- **Visão Geral:** Ecossistema de LLMs open-source especializados em finanças (análise de sentimento, notícias, RAG financeiro, fine-tuning LoRA).
- **Arquitetura & Módulos:** `fingpt/`, `finogrid/`, `scripts/`.

### 09. Microsoft RD-Agent (`ferramentas/RD-Agent`)
- **Identificação:** `microsoft/RD-Agent` | Branch `main@484776c` | Licença: **MIT** | Python.
- **Visão Geral:** Automação do ciclo de Pesquisa e Desenvolvimento (R&D) com agentes LLM para gerar hipóteses, implementar fatores/modelos e validar no Qlib.
- **Arquitetura & Módulos:** `rdagent/` (`app`, `components`, `core`, `scenarios`), `web/`.

### 10. AI Hedge Fund (`ferramentas/ai-hedge-fund`)
- **Identificação:** `virattt/ai-hedge-fund` | Branch `main@5c553b5` | Licença: **MIT** | Python.
- **Visão Geral:** Simulador educacional/experimental de um fundo de investimento com múltiplos agentes LLM especializados (Valuation, Sentiment, Fundamentals, Technicals, Risk Manager, Portfolio Manager).
- **Arquitetura & Módulos:** `hedge_fund/` (agentes e grafo de decisão). **Não indicado para execução real direta**, mas útil como padrão de orquestração multiagente.

### 11. OpenBB (`ferramentas/OpenBB`)
- **Identificação:** `OpenBB-finance/OpenBB` | Branch `develop@f0f1852` | Licença: **Apache-2.0** | Python, TypeScript.
- **Visão Geral:** Plataforma aberta de dados financeiros, fundamentalistas, macroeconômicos e notícias com arquitetura modular de provedores.
- **Arquitetura & Módulos:** `openbb_platform/` (core + extensões de provedores), `cli/`, `desktop/`.

### 12. CCXT (`ferramentas/ccxt`)
- **Identificação:** `ccxt/ccxt` | Branch `master@f79f999` | Licença: **MIT** | JS/TS, Python, PHP, Go, C#, Java.
- **Visão Geral:** Biblioteca padrão de conectividade unificada para +100 exchanges de criptomoedas (REST e WebSocket via `ccxt.pro`).

### 13. VectorBT (`ferramentas/vectorbt`)
- **Identificação:** `polakowo/vectorbt` | Branch `master@9ac1b69` | Licença: **Apache-2.0 + Commons Clause v1.0** | Python, Numba, Rust.
- **Visão Geral:** Backtesting vetorizado de altíssima velocidade usando NumPy/Numba para varredura massiva de parâmetros.
- **Limitação:** **Commons Clause v1.0** proíbe vender o software ou oferecê-lo como serviço comercial.

### 14. HftBacktest (`ferramentas/hftbacktest`)
- **Identificação:** `nkaz001/hftbacktest` | Branch `master@5f3ec40` | Licença: **MIT** | Rust, Python.
- **Visão Geral:** Simulador de alta frequência com reconstrução de Order Book (L2/L3), modelagem de latência de rede/ordem e posição na fila (*queue position*).
- **Módulos:** `hftbacktest/` (Rust), `py-hftbacktest/` (bindings Python), `collector/`, `connector/`.

### 15. Riskfolio-Lib (`ferramentas/Riskfolio-Lib`)
- **Identificação:** `dcajasn/Riskfolio-Lib` | Branch `master@344b899` | Licença: **BSD-3-Clause** | Python.
- **Visão Geral:** Otimização avançada de portfólio e gestão de risco quantitativa (Mean-Risk, HRP, HERC, NCO, Black-Litterman, CVaR, CDaR, Entropic Risk).

### 16. QuantLib (`ferramentas/QuantLib`)
- **Identificação:** `lballabio/QuantLib` | Branch `master@b54c7c5` | Licença: **BSD-style** | C++.
- **Visão Geral:** Biblioteca padrão da indústria para modelagem matemática financeira, curvas de juros, derivativos, opções e precificação de instrumentos.

### 17. QuantStats (`ferramentas/quantstats`)
- **Identificação:** `ranaroussi/quantstats` | Branch `main@d1a214f` | Licença: **Apache-2.0** | Python.
- **Visão Geral:** Geração de métricas estatísticas de performance (Sharpe, Sortino, Calmar, VaR, drawdown) e relatórios HTML visuais (*tear sheets*).

### 18. TA-Lib (`ferramentas/ta-lib`)
- **Identificação:** `TA-Lib/ta-lib` | Branch `main@6435b2a` | Licença: **BSD-style** | C.
- **Visão Geral:** Biblioteca clássica em C com +150 indicadores técnicos (RSI, MACD, Bollinger, ATR, etc.) e reconhecimento de padrões de candlestick.

---

## 6. Matrizes Comparativas Globais

| Projeto | Execução Live | Backtest | IA / LLM / ML | Dados / Order Book | Risco / Portfólio | Licença Comercial-Friendly? |
|---|---|---|---|---|---|---|
| **NautilusTrader** | Sim (Nativo) | Eventos (Determinístico) | Extensão | L1/L2/L3 | Engine de Risco | Sim (LGPL-3.0) |
| **Freqtrade** | Sim (`ccxt`) | Eventos | FreqAI (ML) | OHLCV | Básico (Stoploss/ROI) | Restrita (GPL-3.0) |
| **Hummingbot** | Sim (Nativo) | Limitado | Não nativo | L1/L2 | Inventário / Spread | Sim (Apache-2.0) |
| **Jesse** | Plugin/Módulo | Eventos | Não nativo | OHLCV | Básico | Sim (MIT) |
| **OpenAlice** | Sim (Brokers) | Não focado | Agentes LLM | Via adaptadores | Via agentes | Restrita (AGPL-3.0) |
| **Qlib** | Não direto | Portfólio | ML / DL | Séries / Fatores | Otimização básica | Sim (MIT) |
| **FinRL** | Parcial | Gym Env | DRL | OHLCV / Fatores | Via recompensa | Sim (MIT) |
| **FinGPT** | Não | Não | LLM / LoRA / RAG | Notícias / Sentimento | Não | Sim (MIT) |
| **RD-Agent** | Não | Via Qlib | Agentes R&D | Via Qlib | Não | Sim (MIT) |
| **AI Hedge Fund** | Não | Simulação | Multiagentes LLM | Via APIs | Agente de Risco | Sim (MIT) |
| **OpenBB** | Não | Não | Extensões | Macro / Fund / News | Não | Sim (Apache-2.0) |
| **CCXT** | Sim (API) | Não | Não | REST / WS | Não | Sim (MIT) |
| **VectorBT** | Não | Vetorizado (Rápido) | Não | OHLCV | Métricas básicas | **Não** (Commons Clause) |
| **HftBacktest** | Connector Rust | HFT L2/L3 | Não | L2/L3 Tick | Fila / Latência | Sim (MIT) |
| **Riskfolio-Lib** | Não | Não | Não | Retornos | Avançado (HRP/CVaR) | Sim (BSD-3) |
| **QuantLib** | Não | Não | Não | Curvas / Preços | Precificação / Greeks | Sim (BSD) |
| **QuantStats** | Não | Não | Não | Retornos | Métricas / Tear sheets | Sim (Apache-2.0) |
| **TA-Lib** | Não | Não | Não | OHLCV | Não | Sim (BSD) |

---

## 7. Mapeamento de Funcionalidades Sobrepostas

- **Conectividade Cripto:** `CCXT` (MIT) vs conectores próprios de `NautilusTrader` e `Hummingbot`. *Recomendação:* usar `CCXT` para cobertura ampla de exchanges e `NautilusTrader` quando latência/determinismo forem críticos.
- **Backtesting:** `VectorBT` (vetorizado rápido, porém Commons Clause) vs `NautilusTrader` (eventos determinístico, LGPL-3.0) vs `HftBacktest` (microestrutura L2/L3, MIT). *Recomendação:* `NautilusTrader` para validação pré-produção e `HftBacktest` apenas para estratégias de book/alta frequência.
- **Indicadores Técnicos:** `TA-Lib` (C, padrão de mercado) vs indicadores internos de `Jesse`/`VectorBT`. *Recomendação:* `TA-Lib` como biblioteca base.
- **Métricas & Relatórios:** `QuantStats` (Apache-2.0) sobrepõe relatórios básicos de `Jesse`/`Freqtrade`. *Recomendação:* `QuantStats` como camada padrão de reporting.

---

## 8. Catálogo Consolidado de Capacidades

| ID | Domínio | Capacidade | Projetos Responsáveis | Mecanismo de Integração |
|---|---|---|---|---|
| `CAP-01` | Conectividade | Execução e dados padronizados em +100 exchanges cripto | `CCXT` | Biblioteca Python/TS |
| `CAP-02` | Execução | Motor determinístico orientado a eventos (L1/L2/L3) | `NautilusTrader` | Biblioteca / Motor |
| `CAP-03` | Execução | Market making e arbitragem multi-exchange | `Hummingbot` | Serviço / Controllers |
| `CAP-04` | Dados | Dados fundamentalistas, macro e notícias | `OpenBB` | SDK / API REST |
| `CAP-05` | Análise Técnica | +150 indicadores técnicos e padrões de candles | `TA-Lib` | Biblioteca C/Python |
| `CAP-06` | Quant / IA | Pesquisa de fatores Alpha e modelos ML/DL | `Qlib`, `RD-Agent` | Pipeline Python |
| `CAP-07` | IA / NLP | Análise de sentimento e notícias com LLMs | `FinGPT` | Modelos / Scripts |
| `CAP-08` | Orquestração IA | Agentes autônomos e multiagentes | `OpenAlice`, `AI Hedge Fund` | Serviço isolado / Referência |
| `CAP-09` | Backtest HFT | Simulação de order book L2/L3 e latência | `HftBacktest` | Biblioteca Rust/Python |
| `CAP-10` | Risco / Portfólio | Alocação HRP, CVaR, Black-Litterman | `Riskfolio-Lib` | Biblioteca Python |
| `CAP-11` | Relatórios | Métricas Sharpe/Sortino/Drawdown e Tear Sheets | `QuantStats` | Biblioteca Python |

---

## 9. Proposta de Arquitetura Integrada

```mermaid
flowchart LR
    D["Dados: CCXT (Mercado) + OpenBB (Macro/News)"] --> F["Features & IA: TA-Lib + Qlib / FinGPT"]
    F --> R["Risco & Portfólio: Riskfolio-Lib"]
    R --> E["Execução & Backtest: NautilusTrader"]
    E --> M["Observabilidade & Relatórios: QuantStats"]
```

- **Separação de responsabilidades:** Dados (`CCXT` + `OpenBB`) alimentam a camada de sinais (`TA-Lib` + `Qlib`/`FinGPT`), passam pelo filtro de risco (`Riskfolio-Lib`) e executam no `NautilusTrader` (com paridade entre simulação e produção).
- **Licenciamento limpo:** A arquitetura acima utiliza exclusivamente **MIT, BSD, Apache-2.0 e LGPL-3.0**, evitando GPL/AGPL (`Freqtrade`, `OpenAlice`) e Commons Clause (`VectorBT`) no núcleo proprietário.

---

## 10. Análise de Compatibilidade de Licenças

- **Permissivas (MIT / BSD / Apache-2.0):** `CCXT`, `Jesse`, `Qlib`, `FinRL`, `FinGPT`, `RD-Agent`, `AI Hedge Fund`, `HftBacktest`, `Hummingbot`, `OpenBB`, `QuantStats`, `Riskfolio-Lib`, `QuantLib`, `TA-Lib`. Permitem uso comercial, modificação e distribuição com atribuição.
- **Copyleft Fraco (LGPL-3.0):** `NautilusTrader`. Permite uso em sistema proprietário desde que modificações no próprio Nautilus permaneçam LGPL-3.0.
- **Copyleft Forte (GPL-3.0 / AGPL-3.0):** `Freqtrade` (GPL-3.0) e `OpenAlice` (AGPL-3.0). Não devem ser linkados como biblioteca em código fechado; usar apenas como **processos/serviços independentes**.
- **Restritiva Comercial (Commons Clause v1.0):** `VectorBT`. Proíbe comercialização direta ou como serviço.

---

## 11. Riscos, Limitações e Recomendações Técnicas

1. **Não misturar GPL/AGPL no mesmo processo** do motor proprietário.
2. **Evitar `VectorBT` em produtos comerciais** devido à Commons Clause v1.0.
3. **Priorizar `NautilusTrader` + `CCXT` + `TA-Lib` + `QuantStats` + `Riskfolio-Lib`** como stack base de produção e pesquisa.

---

## 12. Referências Verificáveis & Pendências

- **Evidências locais:** Todos os 18 repositórios clonados em `ferramentas/` com arquivos `LICENSE*`, `pyproject.toml`, `package.json` e árvores de diretórios verificados em `2026-11-25`.
- **Pendências:** Benchmarks de latência e throughput em hardware específico não foram executados (escopo estritamente investigativo, sem instalação/execução de serviços).
