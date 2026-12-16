# Standard YouTube continuity · 16 December 2026

[Per-attempt CSV](standard-continuity.csv) · [Prior renewal work](FOREGROUND_RENEWAL.md)

## Decision

Keep the changes isolated. Standard-only recovery succeeded in all 24 ordinary starts and all seven final forced range failures. This sample does not show fewer initial 403s. No production VM, account, database or API was used.

## Ordinary cold starts

Local Windows staging, 24 matched IDs per arm. Six previously investigated tracks and 18 selections from six previously fetched radio pools. Both arms used the demand-driven backend and standard foreground renewal with a separate API, helper and empty runtime for each start. The control was frozen before the continuity changes. The candidate was tested during development, with the persistent-link race fix added during the panel and the expiry and compound-failure changes tested separately. Runs overlapped and were not randomized. This is diagnostic evidence, not a release certification.

| Metric | Standard control | Continuity |
| --- | ---: | ---: |
| Cold starts within 3 seconds | 24/24 | 24/24 |
| Median to first decoded frame | 1.313 s | 1.347 s |
| p95 / maximum | 2.795 / 2.806 s | 2.403 / 2.765 s |
| Starts with natural 403 | 1/24 | 2/24 |
| Failed starts | 0 | 0 |
| Complete accelerated decodes | 24/24 | 24/24 |
| 50% and 93% seeks | 48/48 | 48/48 |
| Median seek | 180 ms | 177 ms |
| Observed external request events | 183 | 178 |

All three initial denials occurred on standard client VISIONOS format 140 with 21,598–21,599 seconds of advertised validity. All three renewed successfully on standard YouTube. The control recorded two HTTP events on its one rejected attempt. Count affected starts for the rate. No observed audio route used Music. Raw request observations exclude loopback, include redirect handling and do not measure all helper traffic.

## Interruption tests

A local test adapter returned a single synthetic 403 at the 1 MiB continuation after decoding started. Real provider acquisition and subsequent delivery remained live. The control returned 502 for all seven interrupted ranges. The first prototype completed two of three. On Nokia, asynchronous invalidation allowed an already rejected URL back into the resolver. Explicit renewals now skip persisted lookup. The corrected seven matched tests completed 7/7 and passed 14/14 seeks. Median time to reopened response headers was 1.172 seconds, maximum 1.341. The response stayed on the same session and offset. Audible silence was not measured.

| Long mix | Cold first frame | Recovery | Decoded | Offline restart first frame |
| --- | ---: | ---: | ---: | ---: |
| Paradise | 1.229 s | 1.018 s | 3,327.07 s | 85 ms |
| Nokia 7250 by Orion | 1.330 s | 1.170 s | 24,572.05 s | 341 ms |

On restart with upstream requests blocked, both files fully decoded and passed both seeks with zero upstream requests. Native HLS replay also decoded first, middle and last fragments from both files without upstream calls. The Paradise restart reused the initial successful capture. HLS capture was unit tested. No physical iPhone was tested.

An additional test moved session expiry into the past after 1 MiB. Fairy and Paradise renewed on demand and finished. For another test the harness cut an open HTTP response at 1 MiB and rejected the resumed range. Duality completed. Fairy received another real 403 on the replacement link and failed. After enabling bounded foreground validation on that path, all three stricter tests completed, including an injected first replacement denial and six successful seeks. The three cases are separate from the seven range-boundary tests. All 76 measurements, including failed prototypes, are retained.

## Implementation and limits

- NEATIE_STANDARD_ONLY=1 disables Music acquisition in the isolated resolver. Standard client and provider metadata requests remain separate. Both test arms used this flag. Production settings were untouched.
- NEATIE_CONTINUITY=1 plus standard-only enables continuity. Keep NEATIE_FOREGROUND_RENEWAL=1, NEATIE_SHARED_AAC_REPLAY=1 and NEATIE_DEMAND_DRIVEN=1 for this configuration. A dedicated NEATIE_VERIFIED_REPLAY_DIR is required for local replay.
- For an eligible foreground session, allow one reactive renewal and one request-driven expiry refresh. A new response must match recording, format, codec, content type, length, version or strong validator and prefix fingerprint. Changed or unprovable representations fail closed. The same URL is rejected. Session and per-process limits still apply. No indefinite retry loop.
- Long replay stores contiguous standard AAC bytes consumed during playback in a private single-writer directory, with no extra download. Only completed indexed files with a matching SHA-256 are served. The limit is over 32 through 480 MiB per item, 1 GiB total, 24-hour reuse, and 512 MiB free-space reserve. Interrupted or noncontiguous sessions may never qualify. Expired entries are pruned during reservation. Cookie-backed replay is excluded.
- This is an accelerated media API benchmark using Android-style headers and local decoding. The tests deliberately induced interruptions. They do not estimate natural interruption frequency, real-time lock screen reliability, Singapore egress performance, or 24-hour operational stability. Repeated refusal remains possible. The only measured elimination of upstream exposure was on complete local replay. Use that path before acquiring another URL. Keep the bounded cold-start checks.

Scripts beside the checkout are p3.py, mid3.py, replay3.py, hls3.py, expiry3.py, cut3.py and cut4.py. Temporary long audio files were cleared after validation. The code and diagnostic data remain in the isolated workspace.
