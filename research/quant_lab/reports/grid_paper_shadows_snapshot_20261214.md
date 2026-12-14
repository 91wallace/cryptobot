# Grid paper shadows - detailed snapshot 2026-12-14

Read-only consolidation of `data/grid_paper_shadows_state.json` on `oracle-vm`.

- Runner: Grid Paper Runner v15.0.0 (execution model 15.0.0)
- Exchange/symbol: kucoinfutures / SOL/USDT:USDT
- Running since: 2026-11-28T14:18:35.524779+00:00 | last heartbeat: 2026-12-14T10:45:42.984457+00:00
- Observation cycles: 22510 | consecutive errors: 0 | circuit breaker: False
- Known limitation: Public market data only; exact limit-book FIFO queue position unavailable.

## Aggregate

- 11 shadows | capital 1100.00 USDT | equity MTM 1231.0765 USDT | net +11.9160%
- Fees 4.9831 USDT | funding -0.42686 USDT
- Cycles 463 | maker fills 1323 | taker fills 42
- Post-only rejections 31777 | liquidations 0 | circuit breakers 0

## Per shadow

| Shadow | Dir | Equity | Net % | Realized | Unreal. | Fees | Funding | Cycles | Stops | Maker/Taker | PO rej | MaxDD % | Blocked risk/exec | Open/Pending |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|
| Shadow C: EMA 200 4h No-Grid 3x | SHORT | 124.5989 | +24.60 | -1.3902 | 25.9891 | 0.5397 | -0.14760 | 1 | 0 | 0/3 | 0 | 0.0 | 0/0 | 0/0 |
| Shadow H: L10 + Fixed_8 | SHORT | 112.5178 | +12.52 | 12.5178 | 0.0000 | 0.3572 | -0.02739 | 30 | 0 | 103/0 | 3854 | -3.56 | 11193/26 | 0/9 |
| Shadow B2: Consolidated L10 | SHORT | 111.8697 | +11.87 | 11.8697 | 0.0000 | 0.4461 | -0.02764 | 32 | 1 | 103/5 | 3854 | -3.55 | 11937/26 | 0/9 |
| Shadow E1: L10 + D1 (4b/0.05%) | SHORT | 111.8697 | +11.87 | 11.8697 | 0.0000 | 0.4461 | -0.02764 | 32 | 1 | 103/5 | 3854 | -3.55 | 11937/26 | 0/9 |
| Shadow E2: L10 + D2 (2b/0.10%) | SHORT | 111.8697 | +11.87 | 11.8697 | 0.0000 | 0.4461 | -0.02764 | 32 | 1 | 103/5 | 3854 | -3.55 | 11937/26 | 0/9 |
| Shadow E3: L10 + D3 (4b/0.10%) | SHORT | 111.8697 | +11.87 | 11.8697 | 0.0000 | 0.4461 | -0.02764 | 32 | 1 | 103/5 | 3854 | -3.55 | 11937/26 | 0/9 |
| Shadow A: EMA Base L20 | SHORT | 110.6664 | +10.67 | 10.6664 | 0.0000 | 0.7899 | -0.02513 | 106 | 0 | 293/7 | 1857 | -2.95 | 4654/26 | 0/14 |
| Shadow B: Consolidated L20 | SHORT | 109.3732 | +9.37 | 9.3732 | 0.0000 | 0.4945 | -0.03122 | 59 | 1 | 152/6 | 4519 | -3.91 | 0/26 | 0/13 |
| Shadow D: Dynamic Grid Levels | SHORT | 109.2722 | +9.27 | 9.2722 | 0.0000 | 0.6386 | -0.02870 | 113 | 1 | 271/6 | 5005 | -3.35 | 0/26 | 0/18 |
| Shadow F: Dynamic Cap 8 | SHORT | 108.5846 | +8.58 | 8.5846 | 0.0000 | 0.1895 | -0.02813 | 13 | 0 | 46/0 | 563 | -3.75 | 0/26 | 0/7 |
| Shadow G: Dynamic Cap 8 + Fixed_8 | SHORT | 108.5846 | +8.58 | 8.5846 | 0.0000 | 0.1895 | -0.02813 | 13 | 0 | 46/0 | 563 | -3.75 | 0/26 | 0/7 |

## Markouts (mean %, by horizon)

| Shadow | 1m | 5m | 15m | 60m |
|---|---:|---:|---:|---:|
| Shadow C: EMA 200 4h No-Grid 3x | - | - | - | - |
| Shadow H: L10 + Fixed_8 | +0.1100 (n=52) | +0.1683 (n=52) | +0.1951 (n=52) | +0.7409 (n=52) |
| Shadow B2: Consolidated L10 | +0.0428 (n=47) | +0.1007 (n=47) | +0.1505 (n=47) | +0.6403 (n=47) |
| Shadow E1: L10 + D1 (4b/0.05%) | +0.0428 (n=47) | +0.1007 (n=47) | +0.1505 (n=47) | +0.6403 (n=47) |
| Shadow E2: L10 + D2 (2b/0.10%) | +0.0428 (n=47) | +0.1007 (n=47) | +0.1505 (n=47) | +0.6403 (n=47) |
| Shadow E3: L10 + D3 (4b/0.10%) | +0.0428 (n=47) | +0.1007 (n=47) | +0.1505 (n=47) | +0.6403 (n=47) |
| Shadow A: EMA Base L20 | +0.0279 (n=143) | +0.0882 (n=143) | +0.1614 (n=143) | +0.3656 (n=143) |
| Shadow B: Consolidated L20 | +0.0949 (n=67) | +0.1470 (n=67) | +0.1677 (n=67) | +0.4101 (n=67) |
| Shadow D: Dynamic Grid Levels | +0.0366 (n=137) | +0.1393 (n=137) | +0.1869 (n=137) | +0.4199 (n=137) |
| Shadow F: Dynamic Cap 8 | -0.0908 (n=22) | +0.0546 (n=22) | -0.2250 (n=22) | +0.0588 (n=22) |
| Shadow G: Dynamic Cap 8 + Fixed_8 | -0.0908 (n=22) | +0.0546 (n=22) | -0.2250 (n=22) | +0.0588 (n=22) |

## Fill latency (raw field unit)

The field is named `fill_latencies_ms`, but the magnitudes are consistent with microseconds (~seconds). Treat as indicative only.

| Shadow | n | median | p90 | max |
|---|---:|---:|---:|---:|
| Shadow C: EMA 200 4h No-Grid 3x | 0 | - | - | - |
| Shadow H: L10 + Fixed_8 | 103 | 8373085 | 56663619 | 139093578 |
| Shadow B2: Consolidated L10 | 102 | 12097267 | 57497697 | 139093578 |
| Shadow E1: L10 + D1 (4b/0.05%) | 102 | 12097267 | 57497697 | 139093578 |
| Shadow E2: L10 + D2 (2b/0.10%) | 102 | 12097267 | 57497697 | 139093578 |
| Shadow E3: L10 + D3 (4b/0.10%) | 102 | 12097267 | 57497697 | 139093578 |
| Shadow A: EMA Base L20 | 284 | 2285538 | 56640325 | 85202814 |
| Shadow B: Consolidated L20 | 146 | 5738610 | 76738402 | 140520626 |
| Shadow D: Dynamic Grid Levels | 265 | 3158924 | 56663619 | 140530695 |
| Shadow F: Dynamic Cap 8 | 46 | 19410680 | 80121472 | 138829913 |
| Shadow G: Dynamic Cap 8 + Fixed_8 | 46 | 19410680 | 80121472 | 138829913 |

## Counterfactual fill models (equity MTM)

| Shadow | base | penetration | sufficient_volume | volume_ahead | adverse_queue |
|---|---:|---:|---:|---:|---:|
| Shadow C: EMA 200 4h No-Grid 3x | 124.5989 | - | - | - | - |
| Shadow H: L10 + Fixed_8 | 112.5178 | 109.4731 | 109.9855 | 109.9855 | 109.4731 |
| Shadow B2: Consolidated L10 | 111.8697 | 109.4731 | 109.9855 | 109.9855 | 109.4731 |
| Shadow E1: L10 + D1 (4b/0.05%) | 111.8697 | 109.4731 | 109.9855 | 109.9855 | 109.4731 |
| Shadow E2: L10 + D2 (2b/0.10%) | 111.8697 | 109.4731 | 109.9855 | 109.9855 | 109.4731 |
| Shadow E3: L10 + D3 (4b/0.10%) | 111.8697 | 109.4731 | 109.9855 | 109.9855 | 109.4731 |
| Shadow A: EMA Base L20 | 110.6664 | 108.8951 | 108.8951 | 108.8951 | 108.3677 |
| Shadow B: Consolidated L20 | 109.3732 | 107.7583 | 107.7583 | 107.7583 | 107.7583 |
| Shadow D: Dynamic Grid Levels | 109.2722 | 107.2954 | 107.4199 | 107.4199 | 107.2539 |
| Shadow F: Dynamic Cap 8 | 108.5846 | 108.0606 | 108.0606 | 108.0606 | 107.7292 |
| Shadow G: Dynamic Cap 8 + Fixed_8 | 108.5846 | 108.0606 | 108.0606 | 108.0606 | 107.7292 |

## Fills by purpose (all shadows)

| Purpose | Maker | Taker |
|---|---:|---:|
| take_profit | 667 | 0 |
| slot_entry | 631 | 1 |
| hard_stop | 0 | 6 |
| position_close | 0 | 1 |
| grid_initialization | 0 | 0 |
| drain | 0 | 0 |
| recenter | 0 | 0 |
| inversion | 0 | 0 |

## Notes

- Equity is mark-to-market of simulated shadows on 100 USDT each; not realized PnL.
- All shadows are currently SHORT and none has liquidations, circuit breakers or active drains.
- Post-only rejections are high relative to fills; the queue-position limitation above applies.
- The state file was read only; the paper runner was not restarted or modified.
