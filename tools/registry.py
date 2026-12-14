"""Registry and runtime probe for quantitative tools and research integrations."""

from __future__ import annotations

import importlib
import importlib.metadata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
FERRAMENTAS_DIR = ROOT_DIR / "ferramentas"


@dataclass(frozen=True)
class ToolEntry:
    id: str
    name: str
    repo_dir: str
    category: str
    license: str
    commercial_ok: bool
    summary: str
    module_check: Optional[str]
    dist_name: Optional[str] = None
    commands: List[str] = field(default_factory=list)
    notes: str = ""


TOOLS_CATALOG: List[ToolEntry] = [
    ToolEntry(
        id="ccxt",
        name="CCXT",
        repo_dir="ccxt",
        category="Conectividade Exchanges",
        license="MIT",
        commercial_ok=True,
        summary="Conectividade unificada REST/WS para +100 exchanges cripto (ticker, OHLCV, ordens).",
        module_check="ccxt",
        dist_name="ccxt",
        commands=[
            "ticker SOL/USDT:USDT --exchange kucoinfutures",
            "kucoin-contract SOL/USDT:USDT",
            "indicators SOL/USDT:USDT --tf 5m --limit 200",
        ],
    ),
    ToolEntry(
        id="ta-lib",
        name="TA-Lib",
        repo_dir="ta-lib",
        category="Indicadores Tecnicos",
        license="BSD-style",
        commercial_ok=True,
        summary="+150 indicadores tecnicos (EMA, RSI, MACD, Bollinger, ATR, ADX) e padroes de candles.",
        module_check="talib",
        dist_name="TA-Lib",
        commands=["indicators SOL/USDT:USDT --tf 5m --limit 200"],
    ),
    ToolEntry(
        id="quantstats",
        name="QuantStats",
        repo_dir="quantstats",
        category="Metricas / Relatorios",
        license="Apache-2.0",
        commercial_ok=True,
        summary="Metricas de performance (Sharpe, Sortino, Calmar, VaR, drawdown) e tear sheets HTML.",
        module_check="quantstats",
        dist_name="quantstats",
        commands=["report --db data/bot.db --html logs/quantstats_report.html"],
    ),
    ToolEntry(
        id="riskfolio-lib",
        name="Riskfolio-Lib",
        repo_dir="Riskfolio-Lib",
        category="Risco / Portfolio",
        license="BSD-3-Clause",
        commercial_ok=True,
        summary="Otimizacao quantitativa de portfolio (HRP, Mean-Variance, CVaR, CDaR, Black-Litterman).",
        module_check="riskfolio",
        dist_name="Riskfolio-Lib",
        commands=["optimize --symbols BTC/USDT,ETH/USDT,SOL/USDT --model HRP --exchange binance"],
    ),
    ToolEntry(
        id="quantlib",
        name="QuantLib",
        repo_dir="QuantLib",
        category="Precificacao / Quant",
        license="BSD-style",
        commercial_ok=True,
        summary="Precificacao de derivativos, opcoes europeias/americanas e gregas (Delta, Gamma, Vega, Theta).",
        module_check="QuantLib",
        dist_name="QuantLib",
        commands=["price-option --spot 150 --strike 160 --rate 0.05 --vol 0.7 --days 30 --type call"],
    ),
    ToolEntry(
        id="vectorbt",
        name="VectorBT",
        repo_dir="vectorbt",
        category="Backtest Vetorizado",
        license="Commons Clause v1.0",
        commercial_ok=False,
        summary="Backtesting vetorizado de alta velocidade com NumPy/Numba para varredura de parametros.",
        module_check="vectorbt",
        dist_name="vectorbt",
        commands=["backtest-vbt SOL/USDT:USDT --tf 1h --limit 500 --fast 10 --slow 30"],
        notes="Uso restrito a pesquisa/uso interno (Commons Clause v1.0 proibe venda/SaaS).",
    ),
    ToolEntry(
        id="nautilus_trader",
        name="NautilusTrader",
        repo_dir="nautilus_trader",
        category="Motor / Backtest Eventos",
        license="LGPL-3.0",
        commercial_ok=True,
        summary="Motor deterministico orientado a eventos (Rust/Cython/Python) com paridade backtest/live.",
        module_check="nautilus_trader",
        dist_name="nautilus-trader",
        commands=["nautilus-check"],
    ),
    ToolEntry(
        id="hftbacktest",
        name="HftBacktest",
        repo_dir="hftbacktest",
        category="HFT / Order Book L2/L3",
        license="MIT",
        commercial_ok=True,
        summary="Simulador HFT com reconstrucao de Order Book L2/L3, latencia e posicao na fila.",
        module_check="hftbacktest",
        dist_name="hftbacktest",
        commands=["hft-check"],
    ),
    ToolEntry(
        id="freqtrade",
        name="Freqtrade + FreqAI",
        repo_dir="freqtrade",
        category="Motor / ML",
        license="GPL-3.0-only",
        commercial_ok=False,
        summary="Bot completo de trading cripto com Hyperopt, FreqAI (ML) e API REST/Telegram.",
        module_check="freqtrade",
        dist_name="freqtrade",
        commands=[],
        notes="Requer ambiente isolado (Python 3.12 / Docker) e licenca GPL-3.0 (usar como servico separado).",
    ),
    ToolEntry(
        id="hummingbot",
        name="Hummingbot",
        repo_dir="hummingbot",
        category="Market Making / Arb",
        license="Apache-2.0",
        commercial_ok=True,
        summary="Framework para market making e arbitragem multi-exchange (CEX/DEX).",
        module_check="hummingbot",
        dist_name="hummingbot",
        commands=[],
        notes="Requer compilacao Cython/Docker ou ambiente Conda dedicado.",
    ),
    ToolEntry(
        id="jesse",
        name="Jesse",
        repo_dir="jesse",
        category="Motor / Backtest",
        license="MIT",
        commercial_ok=True,
        summary="Framework Python para estrategias cripto, backtest multi-timeframe e otimizacao Optuna.",
        module_check="jesse",
        dist_name="jesse",
        commands=[],
        notes="Requer Postgres/Redis e ambiente isolado (Docker ou venv dedicado).",
    ),
    ToolEntry(
        id="openalice",
        name="OpenAlice",
        repo_dir="OpenAlice",
        category="Agentes IA / Trading",
        license="AGPL-3.0",
        commercial_ok=False,
        summary="Engine TypeScript/Node/Electron de agentes de IA orientados a arquivos com broker packs.",
        module_check=None,
        dist_name=None,
        commands=[],
        notes="Projeto Node.js/pnpm/Electron (AGPL-3.0); executar isolado via pnpm/Node >=22.",
    ),
    ToolEntry(
        id="qlib",
        name="Microsoft Qlib",
        repo_dir="qlib",
        category="Pesquisa Quant / IA",
        license="MIT",
        commercial_ok=True,
        summary="Plataforma de pesquisa quantitativa com fatores Alpha158/360 e modelos ML/DL.",
        module_check="qlib",
        dist_name="pyqlib",
        commands=[],
        notes="Requer toolchain C++/LightGBM/PyTorch em ambiente dedicado de pesquisa.",
    ),
    ToolEntry(
        id="finrl",
        name="FinRL",
        repo_dir="FinRL",
        category="Reinforcement Learning",
        license="MIT",
        commercial_ok=True,
        summary="Deep Reinforcement Learning financeiro (PPO, SAC, DDPG, TD3) sobre Gym/SB3.",
        module_check="finrl",
        dist_name="finrl",
        commands=[],
        notes="Requer PyTorch + Stable-Baselines3 em ambiente dedicado de treino.",
    ),
    ToolEntry(
        id="fingpt",
        name="FinGPT",
        repo_dir="FinGPT",
        category="LLM Financeiro",
        license="MIT",
        commercial_ok=True,
        summary="LLMs financeiros open-source para sentimento, noticias, RAG e fine-tuning LoRA.",
        module_check="fingpt",
        dist_name="fingpt",
        commands=[],
        notes="Requer PyTorch/Transformers/GPU e chaves de API/modelos.",
    ),
    ToolEntry(
        id="rd-agent",
        name="Microsoft RD-Agent",
        repo_dir="RD-Agent",
        category="Pesquisa Autonoma IA",
        license="MIT",
        commercial_ok=True,
        summary="Agentes LLM para gerar hipoteses, fatores quantitativos e validar experimentos no Qlib.",
        module_check="rdagent",
        dist_name="rdagent",
        commands=[],
        notes="Requer Docker + Qlib + chave LLM (OpenAI/Azure) em ambiente isolado.",
    ),
    ToolEntry(
        id="ai-hedge-fund",
        name="AI Hedge Fund",
        repo_dir="ai-hedge-fund",
        category="Multiagentes LLM",
        license="MIT",
        commercial_ok=True,
        summary="Simulador multiagente LLM (Valuation, Sentiment, Technicals, Risk, Portfolio).",
        module_check="hedge_fund",
        dist_name="aihf",
        commands=[],
        notes="Requer langchain-* e chaves de API LLM (OpenAI/Anthropic/Google/DeepSeek).",
    ),
    ToolEntry(
        id="openbb",
        name="OpenBB",
        repo_dir="OpenBB",
        category="Dados / Inteligencia",
        license="Apache-2.0",
        commercial_ok=True,
        summary="Plataforma aberta de dados financeiros, macroeconomicos, fundamentalistas e noticias.",
        module_check="openbb",
        dist_name="openbb",
        commands=[],
        notes="SDK modular pesado; instalar em venv isolado se precisar de dados macro/fundamentalistas.",
    ),
    ToolEntry(
        id="notebooklm",
        name="NotebookLM (Gemini Notebook)",
        repo_dir="notebooklm-mcp-cli",
        category="Memoria Cientifica / Pesquisa",
        license="MIT (CLI adapter)",
        commercial_ok=True,
        summary="Recuperacao de pesquisas, fontes citadas e memoria cientifica externa do CryptoBot.",
        module_check="tools.notebooklm_bridge",
        dist_name=None,
        commands=[
            "notebooklm status",
            "notebooklm search <notebook> <pergunta>",
            "notebooklm ask <notebook> <pergunta>",
            "notebooklm publish <notebook> <relatorio.md>",
            "notebooklm usage",
        ],
        notes=("CLI externo notebooklm-mcp-cli via uv; login e quota ainda pendentes. O upstream usa APIs internas "+
               "nao documentadas; termos de uso do NotebookLM aplicam-se separadamente."),
    ),
]


def _get_version(module: Any, dist_name: Optional[str]) -> str:
    if dist_name:
        try:
            return importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            pass
    return getattr(module, "__version__", "instalado")


def probe_tool(entry: ToolEntry) -> Dict[str, Any]:
    """Probe a single tool entry at runtime without fabricating availability."""
    repo_exists = (FERRAMENTAS_DIR / entry.repo_dir).exists()
    status = "REQUER_AMBIENTE_ISOLADO"
    version = "-"
    error: Optional[str] = None

    if entry.module_check:
        try:
            mod = importlib.import_module(entry.module_check)
            version = _get_version(mod, entry.dist_name)
            status = "OPERACIONAL"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

    return {
        "id": entry.id,
        "name": entry.name,
        "repo_dir": entry.repo_dir,
        "repo_exists": repo_exists,
        "category": entry.category,
        "license": entry.license,
        "commercial_ok": entry.commercial_ok,
        "status": status,
        "version": version,
        "summary": entry.summary,
        "commands": entry.commands,
        "notes": entry.notes,
        "error": error,
    }


def probe_all() -> List[Dict[str, Any]]:
    """Return runtime status for all registered tools and research integrations."""
    return [probe_tool(entry) for entry in TOOLS_CATALOG]
