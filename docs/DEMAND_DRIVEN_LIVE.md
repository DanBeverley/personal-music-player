# Live staging comparison · 16 December 2026

**Keep isolated.** This test supports removing speculative audio work. It cannot establish a reduction in provider blocks or a production latency improvement.

## Scope

Local Windows staging used the frozen working build from the prior experiment and its demand-driven candidate. The deployed guard39 release is different. The Singapore staging disk shares production egress, so these tests used workstation egress. Each playback arm ran a new loopback API, runtime directory and helper with no production database, credentials, scheduler or remote cache. API lifespan hooks were disabled. The standard default client used yt-dlp 2026.08.19, EJS 0.8.0 and bgutil 1.3.2. Process boot was excluded. First frame is time from the initial two-byte media request through the first decoded audio frame using PyAV. This excludes phone output, WAN between device and API, Search ranking and resolving an unknown recording ID. Video IDs were known. Sample size is small.

## Cold playback and the failed attempts

| Measure | Frozen local control | Candidate |
| --- | ---: | ---: |
| Standard tracks started within 3 s | 7/8 | 8/8 |
| Long mixes started within 3 s with corrected range reader | 2/2 | 2/2 |
| Combined median among starts | 1.301 s | 1.322 s |
| Slowest successful start | 1.663 s | 2.342 s |
| Full decodes within 2 seconds of declared duration | 9/10 | 10/10 |
| Successful seeks to 50% and 93% | 18/18 | 20/20 |
| Median time to decoded seek frame | 111 ms | 111.5 ms |
| 403-affected starts including first long-form trials | 2/12 | 2/12 |
| Media 403 responses across those starts | 6 | 6 |

The main ten pairs use eight standard tracks and two long mixes with a corrected 8 MiB range reader. Every failed start is retained. For the provider rate, also count both earlier long attempts per arm since the initial two-byte check preceded the reader. Each arm started 10/12 within 3 seconds. The control failed jWwdHeJ8XeU and Paradise, the candidate failed Paradise and Nokia. Each failed request ended at media preflight with three upstream 403s and a 502 from the API. No explicit sign-in challenge was observed. Multiple responses within one attempt are correlated. Successful retries do not erase earlier rejections.

Fairy and both lyric versions completed on both arms. With the corrected reader, Paradise (3,327 s) started in 1.373 vs 0.911 s, Nokia by Orion (bfWrTdB5VHg, 24,572 s) in 1.475 vs 1.165 s. Both completed and sought successfully on both arms. This was accelerated decoding. It does not prove stall-free real-time playback.

Two additional observations matter. A separate unpaired open-ended Paradise control started in 2.292 s and was stopped after five minutes without completing. The initial range harness reopened overlapping reads on decoder seeks. I stopped that Nokia control after roughly 95 minutes of decoded content and 584 observed calls. The corrected harness buffers the active range and caps requests. Nokia then used 58 and 57 observed calls. The two manual stops are incomplete measurements, not application decode errors.

## Queue and recommendations

A headless Chromium harness used real audio elements and API requests for three paired transitions from Duality. It sought to the final 15 seconds and used prepare_session plus media loading on control and stage_next on candidate. All six advanced. Median successor ready time was 1,087 vs 1,059 ms. End to play promise resolution was 0–1 ms. This isolates a single successor. It does not measure speaker silence, the whole Flutter queue scheduler, multi-track caching, mobile backgrounding or quick skips.

Six fresh radio pools of 50 entries each were fetched once and replayed through get_related_tracks with guest histories and either zero or eight synthetic familiar IDs. All 12 ordered lists matched, with 25 slots filled and four familiar selections per seeded queue. Fourteen evenly sampled fixture queries used fresh first-page song inventories. Both builds produced identical top fives, with 12/14 strict normalized title and first-artist hits. Both missed whole lotta love and excitin under that rule. Neither ranking parity nor synthetic history measures satisfaction with new recommendations.

## Request counts and cost

Counts observe requests.Session.send and yt-dlp urlopen outside loopback. They exclude helper internals, metadata fixture acquisition and local calls. They are application-level observations, not packet or billing records.

| Paired workload | Control | Candidate |
| --- | ---: | ---: |
| Ten cold starts with decode and seeks | 178 | 166 |
| Three two-track browser handoffs | 39 | 36 |
| One five-result browse followed by full top-result playback and seeks | 42 | 9 |
| Total for this mix | 259 | 211 |

The 18.5% reduction includes variable retries. The saved 33 calls on Search accounted for 69% of the difference. Across all playback harness runs, including early attempts and the redundant reader, 1,124 external calls were observed. Do not extrapolate that diagnostic total to users.

The Search case used Bohemian Rhapsody. Sequential preparation completed in 8.925 s on control. Candidate cache checks finished in 38 ms. We waited a further second on each arm before selecting the top result. Pre-tap provider calls fell from 36 to zero, but the warmed control decoded in 10 ms vs 1,075 ms cold on candidate. This compares completed preparation states, not equal dwell. The candidate also avoids the local speculative prepare calls in the Flutter client. For 100 identical cold searches a day with half abandoned and half playing the top result, the measured pattern projects to 3,900 vs 450 observed calls daily, or 103,500 fewer over 30 days. Caching, clicks, overlap and retries can materially change this. Prior offline catalog tests saved 700 simulated audio lookups over five 28-day histories. Those are not HTTP counts.

No additional cloud resources were provisioned. With the same always-on VM, budget zero fixed compute savings until it can be downsized. For scale, 1,000 four-minute plays at 128 kbps relay about 3.58 GiB on either build. At the [Google Cloud Premium Tier Asia rate](https://cloud.google.com/vpc/network-pricing) of $0.12 per billable GiB this is about $0.43 before any free allowance. Saving 10 GiB of billable outbound transfer would save about $1.20. Audio fetched into a VM is inbound. Reducing it does not directly save outbound charges. No billing, CPU, real idle-day or user traffic data were collected.

## Decision

Preserve the candidate in isolation. Measure short versus long Search dwell on-device and repeated open-ended streaming on separate staging egress before a release decision. Collect actual hourly idle and active counters before sizing infrastructure. Raw per-attempt data are in [the CSV](demand-driven-live.csv). Harnesses and raw local output remain in the worktree parent.
