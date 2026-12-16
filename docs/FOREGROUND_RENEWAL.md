# Foreground renewal and AAC replay

16 December 2026 · Isolated local staging · [Attempt data](foreground-renewal.csv)

## Decision

Keep both switches off in production pending device and independent egress validation. Prioritize standard renewal and reuse of existing verified audio. This pass shows recovery from one natural rejection. It does not show that the probability of a provider rejection fell.

Both arms use the demand-driven worktree from the [previous comparison](DEMAND_DRIVEN_LIVE.md). The base arm leaves the new switches off. The renewal arm enables NEATIE_FOREGROUND_RENEWAL=1. The independent offline test toggles NEATIE_SHARED_AAC_REPLAY=1. No production credentials, databases, caches, deployments or shared GCP egress were used.

## Live results

Ten paired cold starts per arm used known IDs, alternating order, a fresh API and helper per attempt, Android-style headers and accelerated PyAV decoding. The first eight short tracks and Paradise were fully decoded. Nokia was sampled for 35 seconds and sought twice in each ordinary run. Startup includes the initial byte probe to first decoded frame. No physical phone or speaker timing is implied.

| Metric | Base | Renewal |
| --- | ---: | ---: |
| Started within 3 seconds | 10/10 | 10/10 |
| Median startup | 1.323 s | 1.413 s |
| Slowest startup | 1.614 s | 2.309 s |
| Natural media 403s | 0 | 1 |
| Failed starts | 0 | 0 |
| Complete decodes attempted and passed | 9/9 | 9/9 |
| Seeks passed | 20/20 | 20/20 |
| Median seek | 153 ms | 186 ms |
| Observed external requests | 84 | 89 |

The natural 403 on myQBdmtYQ8A occurred before audio was sent. The first and renewed requests used the same host, VISIONOS label, format 140 and opening range. The first link indicated 21,598 seconds of remaining validity. A different link returned 206. The same play decoded all 180.35 seconds and sought successfully. This contradicts a simple expiration explanation for this incident. The provider's internal reason remains unknown.

## Controlled rejection tests

The first test supplied a synthetic rejected URL locally instead of making the first extraction. All subsequent extraction, media and seek requests were live. The synthetic step omits the time and cost of a real failed extraction. Counts of upstream 403s exclude simulated responses. Each route still has at most three resolution attempts. An identical rejected URL is skipped. No extra discovery work is enabled.

| Track | Base | Renewal |
| --- | --- | --- |
| Fairy | Failed after 7.389 s | 1.851 s |
| jWwdHeJ8XeU | Failed after 6.763 s | 1.956 s |
| Paradise | 7.146 s | 2.111 s |

Base received five subsequent Music 403s and used 100 observed requests. Renewal used 31 with no additional 403s. One successful Music delivery accounted for 70 of the base requests. This is a failure-scenario comparison, not an estimate of total production savings.

A separate test raised one local 403 at the seek check after a real prefix succeeded. With renewal, Paradise started in 2.593 s and Nokia in 2.760 s. Both decoded completely (3,327.07 and 24,572.05 seconds) and passed seeks at 50% and 93%. These tests address validation before playback. They do not resolve a denial that occurs after audio has been delivered.

## Replay during outage

The same generated 180-second AAC file was saved through ReplayStore. Each trial used a fresh memory cache and simulated an offline resolver. Base attempted the provider and failed 5/5. Shared replay restored the file on 5/5 with zero provider calls, a median 47.1 ms to decode in the local test client, matching full-file bytes and both ranges. This requires an existing compatible verified file. The local store has a 32 MiB per-file limit, a 256 MiB total budget and a 24-hour lifetime. Neither long mix fits. No new background downloads were added.

The enabled regression run passed 144 tests. The scripts pass2.py, expired.py, seektest.py and outage.py and sanitized JSON summaries are in the worktree parent. Total observed external calls in the three network panels were 389, excluding loopback and helper internals.

## Limits and next decision

No client can guarantee that an upstream provider will authorize an uncached recording. Preserve the bounded retry, never replay a rejected URL, and fail promptly if no valid source remains. Keep explicit verification challenges separate from media errors. For an uncached recording denied by both routes, offer the original YouTube page as a user-selected fallback. That UI is a proposal only. Test real Android and desktop sessions with independent staging egress before release.
