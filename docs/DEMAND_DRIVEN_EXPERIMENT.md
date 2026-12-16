# Demand-driven playback experiment

16 December 2026 · Local worktree only · Default off

## Decision

Continue testing in isolation. P0 preserved catalog eligibility and ranking on the clean fixtures, so P1 through P3 were implemented. The experiment has yet to establish live playback reliability or user satisfaction.

- P0 separates recording identity from confirmed audio availability. The API and recommendation worker can match metadata without requesting audio. Metadata requests still happen.
- P1 keeps web Search preparation cache-only. In the mock Search scenario five speculative preparations fell to zero.
- P2 allows one upcoming track near the end of active playback, at 15 seconds remaining or 30 seconds for tracks of at least 20 minutes. Data saver and repeat can suppress preparation.
- P3 gates fresh background resolution at the API and lets foreground requests share compatible in-flight work within a process. Already dispatched upstream work can still finish.

## Paired replay

The control is the frozen local working copy based on 595ef8d, including uncommitted application changes. The deployed guard39 build differs. The sibling control.zip and baseline-sha256.json identify the snapshot. A diff against Git HEAD includes unrelated work.

Each side used the same 72 recordings from 79 search fixtures, simulated metadata, in-memory source records and stubbed audio. The real matching and ranking code ran locally. Each profile had the same 20 daily candidates before personalization for 28 simulated days. Listening histories were synthetic and updated after ranking.

| Metric | Control | Candidate |
| --- | ---: | ---: |
| Clean eligible recordings | 72 | 72 |
| Incorrect artist, edition or duration admitted | 0/72 | 0/72 |
| Eligible during simulated provider block on fresh catalog | 0 | 72 |
| Eligible with one undisclosed unavailable recording | 71 | 72 |
| Filled Home top-ten slots | 1400 | 1400 |
| Simulated discovery audio calls across five histories | 700 | 0 |
| Expected result in Search top five | 78/79 | 78/79 |
| Local Search ranking median / p95, 395 timings | 3.72 / 6.49 ms | 3.37 / 6.08 ms |

All 140 ordered Home lists and all 79 ordered Search top fives matched. Local ranking times varied between runs. No user-facing latency improvement is established.

| History | Unique ranked tracks | Unique ranked artists | Tracks repeated across adjacent days, summed |
| --- | ---: | ---: | ---: |
| Rotation | 55 | 23 | 61 |
| Sparse | 49 | 22 | 61 |
| Repeat | 49 | 19 | 60 |
| Taste shift | 49 | 19 | 61 |
| Exploration | 59 | 25 | 58 |

Both builds produced the same values. The 700 calls are simulated requests, including repeated recordings. This does not measure total traffic, cost or every scheduled job. A hidden unavailable item remained eligible until playback in the candidate. The injected failure illustrates a risk and gives no population failure estimate.

## Reproduction

Use the same absolute path to the candidate benchmarks/demand_replay.py script for both runs. From each tree's ingestion/python_proxy directory run python -B followed by that path. Set NEATIE_DEMAND_DRIVEN to 0 for the control and 1 for the candidate. Keep NEATIE_ACQUISITION_BUDGET unset. Use empty, separate runtime directories and no live credentials. Read the last JSON line and compare top10 arrays by profile and search.top5 arrays by query. Local outputs are in the worktree parent as control.json and trial.json.

For the web candidate use --dart-define=NEATIE_DEMAND_DRIVEN=true and the matching API and worker switch. The web release compiled with a CupertinoIcons font warning. The offline backend run passed 495 tests with one skip, excluding live probes and using matching local backup utilities in a disposable copy. The focused Flutter suite passed 174 tests. The full Flutter suite passed 265 candidate tests and 255 control tests. Both failed the same personal mix subtitle and continue_listening expectations.

## Remaining gates

Before promotion measure real cold and cached starts, time to first decoded audio after immediate and delayed Search taps, provider blocks, full playback, seeking, and queue transition gaps on phones. Include Fairy, Nokia and Paradise. Compare queue familiar versus discovery balance and next-listen hits against real held-out sessions. Audit idle traffic across a full scheduled refresh cycle. Use separate staging resources and stop on provider verification rejection. See the sibling acceptance.md for thresholds.
