# DeFi Research Lab — D01 discovery handoff

**As of:** 2026-11-30 17:50 UTC  
**Status:** `D01_DATA_ACCESS_CONFIRMED_PILOT_DESCRIPTIVE_ONLY`  
**Code baseline:** `63a1dffd76922e2a0b4fdaa3976fe05cf058240f`  
**Local preservation checkpoint:** `.codex/checkpoints/defi-d01-start-20261130-144330/`

## Operational recovery (read-only)

- The SSH alias `oracle-vm` connected successfully. `grid-paper-runner.service` is absent from systemd (`Unit ... could not be found`), but a direct process is running: PID `1805537`, since 2026-11-28 17:40:53 UTC, command `tools/grid_paper_runner.py --ws --interval 60`.
- Remote paper state: v15.0.0, SOL/USDT:USDT, KuCoin Futures, 11 Shadows, $100 simulated capital per Shadow. Hash `2809c7397597fb52` belongs to Shadow F (Dynamic Cap 8), not to the whole service. Heartbeat `2026-11-30T17:45:20.889600Z`; 2,991 cycles; uptime about 51.5h.
- At the heartbeat, Shadow equities ranged from $99.6241 to $100.917. These are short paper observations, not monthly performance. No Shadow had open slots or pending orders.
- Summary from state file: A +$0.9170 / +0.9170%, 12 cycles, DD -1.01%; B L20 +$0.5962 / +0.5962%, 8 cycles, DD -1.52%; B2 L10 +$0.2055 / +0.2055%, 4 cycles, DD -1.62%; D Dynamic Grid duplicates B; E1/E2/E3 each duplicate B2's ledger. C EMA200 no-grid has equity $99.6241 and realized plus unrealized PnL -$1.2591 (equity also includes margin accounting); reported max DD field is 0.0, so treat it as unusable. F/G/H remain flat at $100 with no fills.
- The seven active legacy Shadow records show maker/taker fills, 0–1 stopouts, 0 liquidations, and no active positions. Available fee totals range $0.1069–$0.3604; funding is near zero where present. F/G/H have no costs because there have been no trades.
- Ledger contains 32 `cycle_error` events in total, most recent at `2026-11-30T13:08:08Z`, a KuCoin Futures kline request error with `consecutive_errors: 1`; service continued publishing heartbeats afterwards. The available JSONL summary did not show explicit disconnect/reconnect events. No exact monthly net return, risk-adjusted statistics, or complete per-Shadow slippage attribution can be inferred from this state snapshot.
- No action was taken against the process, service, VM or operational database.

## TSMOM prospective status

- Frozen manifest is intact with 15 cohorts and freeze `2026-11-29T13:27:27Z`.
- First eligible daily candle opened 2026-11-30 and closes 2026-12-01T00:00Z. At local inspection the checkpoint had no processed candle, zero observation rows, and zero observations across cohorts. Status: `AWAITING_FIRST_ELIGIBLE_CLOSE`; there is no prospective PnL yet.
- Local checkpoint and manifest copies were saved before this work. No files in the prospective ledger/checkpoint were edited.

## Free data and tools verified

| Source | Access / evidence | Use and limits |
|---|---|---|
| GeckoTerminal public API v2 | Live HTTP 200 for Solana and BSC new-pool lists; up to 20 pools returned in a probe. Pool detail also responded. | Free discovery and limited OHLCV history (documentation says up to six months); 30 calls/minute public limit. OHLCV cannot reconstruct exact historical reserves or executable swaps. New pool listing may be inconsistent with pool-detail token price; observed in sample. |
| Jupiter Swap API v2 `/swap/v2/order` | Live HTTP 200 for a 0.01 SOL quote to USDC; request ~0.34s, nonzero route. Keyless API documentation states 0.5 req/s. | Executable-oriented route quote, but not a fill, not historical data and not a second independent DEX. Current pilot does not submit transactions. |
| BNB public JSON-RPC `bsc-dataseed-public.bnbchain.org` | `eth_chainId` responded `0x38` (56) in ~0.53s. | Read-only chain access. BNB docs state 10k requests per 5 minutes on listed public RPCs; `eth_getLogs` disabled on those endpoints, so not a practical archive/indexer by itself. |
| Pump.fun Developer API | Official docs say keyed read-only API, free for approved organizations; approval/key required, 2 req/s and 50k/day default. | Not immediately usable without approved credentials; public on-chain program/event data remains alternative for D02, subject to indexing requirements. |
| Dune | Not yet probed. | Defer until D01 history requirement is determined; avoid building on a possibly gated free tier. |

No new dependencies were installed. Existing Python stdlib is sufficient for the current read-only adapters. VectorBT/OHLCV was not used to model pool state.

## D01 preregistration and pilot

Frozen pilot: [`D01_PREREGISTER.json`](../defi/D01_PREREGISTER.json). Code: [`d01_quote_pilot.py`](../defi/d01_quote_pilot.py), adapters: [`sources.py`](../defi/sources.py). Append-only snapshots: [`d01_quote_snapshots.jsonl`](../artifacts/defi/d01_quote_snapshots.jsonl).

The initial observation collected 4–5 newly listed pools per network and validated a Jupiter spot quote. GeckoTerminal hit HTTP 429 for BSC when the first implementation queried pool details repeatedly. The pilot was changed to one list request per chain per invocation; later snapshot retrieved 3 Solana and 3 BSC pools successfully, with BNB RPC chainId 56. No automatic retries after 429.

The snapshot shows some very new Solana pools with low reserve and small/zero volume, plus price metadata disagreement between pool-list and detail endpoints. That is a data-quality/risk finding, not an opportunity. No complete independent-pool round trip was priced, no fees or gas fully evaluated, and no D01 route passed the executable-positive criterion. All sizes $5–$500 remain `N/A`; monthly return, opportunity frequency/duration, capital requirement and reuse rate are `N/A` because one-off snapshots cannot establish these.

### Pilot continuation criteria

1. Preserve an explicit point-in-time sample every 60 seconds for 24h only when manually launched, recording both successful and failed/no-route requests; do not deploy a persistent service.
2. Add a Solana route pair on the same token/pair using independent venue quote endpoints (e.g. Jupiter versus Raydium official Trade API), and a BSC route pair (PancakeSwap quoter/staticcall vs another active venue). Validate official contract/program IDs and token decimals before comparison.
3. Simulate the full route at each configured notional ($5…$500), use returned amounts as the next leg's actual input, and include pool fees, network and priority costs, latency and conservative failure probability. Unknown costs mean not profitable/unevaluable.
4. Use historical chain-state reconstruction or transaction-level archives before labeling an historical backtest; GeckoTerminal OHLCV is only a screening/control series.

## D02 and other frontiers

- Pump.fun API access is not available yet without organization approval. GeckoTerminal new-pool feeds are currently the accessible discovery source; they do not provide creator history, mint/freeze authorities, holder concentration or robust sellability checks by themselves.
- Next viable D02 step is read-only Solana/BSC event ingestion plus a launch cohort manifest frozen before signal tests. Include every eligible launch and mark dead, rugged, unsold and unmigrated tokens as total-loss/unsellable outcomes. No returns are calculated from this snapshot.
- D03/D04 are deferred until reliable event timestamp and wallet labeling sources are established; neither is a blocker for continuing D01/D02 independent research.

## Validation and preservation

- `python -m compileall -q research/quant_lab/defi` completed successfully under installed Python 3.13.
- Live endpoint probes confirmed both GeckoTerminal network listings, BNB chainId, and Jupiter route quote. Rates remain provider-controlled and may vary.
- The `jg` executable is absent on PATH. The local `system1_audit.py cmd` returned `PASS` for the selected read-only HTTP probe. Do not interpret that as audit of every future command.
- Existing staged and unstaged edits remain untouched. Dashboard/TUI, operational DB, Grid process, and TSMOM prospective artifacts remain untouched.
- A local dated checkpoint exists; no commit was created because of the shared staged state.
