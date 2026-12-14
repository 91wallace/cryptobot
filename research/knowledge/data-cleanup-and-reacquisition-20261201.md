# Política de Dados e Registro de Limpeza — 2026-12-01

## Política Permanente

**Ciclo obrigatório:** `coletar -> processar -> pesquisar -> consolidar -> descartar`.

- **Acumular conhecimento, não dados brutos.**
- Datasets brutos, candles históricos, snapshots de mercado, logs on-chain, arquivos Parquet, bancos temporários e caches devem ser descartados imediatamente após a consolidação das métricas, conclusões e relatórios.

## Itens Descartados na Limpeza (2026-12-01)

| Categoria | Caminho Removido | Consolidação Preservada | Reprodução Depende de Nova Aquisição |
| :--- | :--- | :--- | :--- |
| Forex & Cripto Histórica (`fimathe_ca_c1`) | `backtests/fimathe_ca_c1/datasets/` (HistData XAU/EUR/GBP + Binance USDM BTC/ETH/BNB) | `backtests/fimathe_ca_c1/results/` (`phase_1_summary.json`, `phase_2_summary.json`, `phase_3_summary.json`) | Sim — reaquisição via HistData / Binance USDM (`ccxt`) |
| Candles Multi-TF (`apex_dinamics`) | `backtests/apex_dinamics/datasets/` (Binance USDM & KuCoin Futures) | `backtests/apex_dinamics/results/` | Sim — reaquisição via Binance USDM / KuCoin Futures |
| Candles Grid (`grid_expert`) | `backtests/grid_expert/datasets/` (Binance USDM BTC/ETH/BNB/SOL) | `backtests/grid_expert/results/` e `reports/` | Sim — reaquisição via Binance USDM |
| Quant Lab Datasets | `research/quant_lab/datasets/` (`broad_spot_1d`, `derivatives_positioning`, `microstructure`, `q11_intraday`, `q12_*`, parquets/csvs raiz) | `research/quant_lab/reports/*.md`, `research/quant_lab/artifacts/*.json`, `docs/quant-lab/` | Sim — reaquisição via Binance Spot/USDM/L2 e KuCoin Futures |
| Quant Lab DeFi Bruto | `research/quant_lab/artifacts/defi/onchain_events.sqlite`, `d02_pumpfun_launch_cohorts.jsonl.gz`, `d01_*.jsonl`, `d02_*.jsonl` | `research/quant_lab/reports/defi-*.md` e `research/quant_lab/artifacts/defi/*.json` | Sim — reaquisição on-chain (Solana/BNB RPC/indexers) |
| Ledger Bruto Q12 | `research/quant_lab/artifacts/q12_cap8_reference_ledger.jsonl` | `research/quant_lab/artifacts/q12_results.json`, `q12_candidate_validation.json`, `reports/q12_candidate_validation_20261130.md` | Sim — re-execução de `run_q12.py` após reaquisição de candles |
| Cache de Backtest | `data/backtest_cache/` (`SOLUSDT_*.csv`) | N/A (cache de download) | Sim — reaquisição via exchange |
| Captura HFT Bruta | `data/hft_capture/*.npz` e `data/hft_capture/*.parquet` | `data/hft_capture/viability_report.json` e `metadata.json` | Sim — nova captura em tempo real KuCoin Futures |
| Caches Python | `__pycache__/` e `.pytest_cache/` (fora de `.venv_tools/` e `ferramentas/`) | N/A | Não (gerados automaticamente em execução) |

## Preservação Confirmada

- **Operacional / VPS / Grid / Shadows / Dashboard:** `data/bot.db`, `data/grid_paper_state.json`, `data/grid_paper_shadows_state.json`, `data/grid_paper.lock`, `logs/grid_paper_*.jsonl` preservados integralmente.
- **Validação Prospectiva:** `research/quant_lab/prospective/` preservado integralmente.
- **Código, Ferramentas e Documentação:** `core/`, `strategies/`, `tui/`, `tools/`, `ferramentas/`, `.venv_tools/`, `docs/`, `.codex/checkpoints/` preservados integralmente.
