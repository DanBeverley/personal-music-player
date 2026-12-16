# HLS cold starts, verified replay and concurrency

16 December 2026 · isolated demand-driven checkout · [measurements](hls-replay-benchmark.csv) · [earlier comparison](INTEGRATED_HLS.md)

## What changed

- P0 reuses the anonymous extractor pool for standard HLS format 234, returns the playlist inline to MSE clients and shares validated sessions across overlapping requests for the same recording for 90 seconds. Native playlist redirects remain. A fatal segment error disqualifies a session from reuse. Explicit restrictions stop acquisition. Direct AAC remains the fallback for eligible startup failures.
- P1 captures only fragments listeners requested. A complete set is reordered and remuxed without re-encoding. A single worker checks the index and decodes the full file before publishing for replay. In-progress spools share a 512 MiB process budget. Verification requires extra temporary disk space. Cache admission can be skipped under load or low disk space. A skipped or partially played recording may remain cold.
- P2 exercised simultaneous starts, the Flutter browser handoff, long recordings, process restart and damaged data. No physical Android or iOS device was connected.

Use the [integrated setup](INTEGRATED_HLS.md) with NEATIE_DIRECT_POOL=1, NEATIE_HLS_POOL=1, NEATIE_HLS_SHARE=1, NEATIE_SHARED_AAC_REPLAY=1, NEATIE_HLS_CAPTURE=1, NEATIE_CONTINUITY=1 and a private NEATIE_VERIFIED_REPLAY_DIR. Capture and sharing exclude configured cookies. Replay uses the existing hot and disk caches or the larger continuity store. Disable HLS_POOL, HLS_SHARE or HLS_CAPTURE individually with the NEATIE_ prefix and value 0. No main checkout or deployment changes.

## Expanded local run with real upstream audio

The expanded16 series used 150 distinct previously playable public IDs from the [archived study](segmented-cold.csv), excluding known restricted entries. The loopback API and helper started with an empty media runtime. The process stayed warm and each video started cold. Eight seconds separated trials after accelerated decode, seeks and immediate replay. This sample favors known playable recordings. It measures this workstation during one window. It does not represent an unfiltered search sample, the production network, playback at speaker output or typical real-time listening.

| Metric | Result |
| --- | ---: |
| First decoded audio including fallback, median / p95 / worst | 1.390 / 2.104 / 7.295 s |
| Starts under 2.5 s | 145/150 |
| HLS extraction median / p95 | 0.941 / 1.315 s |
| Upstream HTTP 403 / API 403 | 0/150 each |
| HLS full accelerated decode with duration checks | 149/150 |
| Direct fallback first frame only | 1/150 |
| Segment probes at 50% and 93% | 298/298, median 17 ms, p95 32 ms |
| Verified immediate replays with full decode and late seek | 149/149, zero upstream requests |
| Observed external HTTP events | 6,615 including 6,011 media-host events |
| Media bytes observed | 565,123,523, about 3.77 MB per attempt |

Zero observed 403s gives an exact one-sided 95% upper bound of 1.98% **if** these were independent representative trials. They share time, network and provider state. This is encouraging evidence for the target, with no guarantee of a sustained sub-2% rate. Separate preflight captest returned an API 403 on 3dm_5qWWDV8 after four YouTube HTTP 200 responses and no media request. Neatie classified it as restricted. The precise challenge is unknown. The same ID played in the archive. A second pilot check16 succeeded. Including both pilots gives one API rejection in 152 distinct cold attempts and zero observed upstream HTTP 403s.

On 9-mrvuIwh-8 the player responses were OK. A media 302 preceded the opening failure. Neatie returned 204 to request AAC fallback. AAC started, but that branch of the harness stopped after one frame. The original row stays incomplete. After the run, the relay was updated to follow up to two validated HTTPS Googlevideo redirects with a header allowlist. The separate redirect16 retry started in 2.531 s and completed HLS, both seeks, replay and replay seek. This retry had no redirect. Redirect handling was exercised offline only. The failed-session guard was also tested separately from the running panel.

## Comparison and cost

For the same 150 IDs the earlier standalone HLS study had median 1.902 s and p95 2.628 s, 150 completions and 6,304 observed requests. This integrated run was faster on 143 IDs with a median paired improvement of 515 ms. The earlier study used a different harness and time window. No causal estimate for pooling alone is available. The earlier 20-track current-build comparison had 4 upstream denials and 16 full decodes. It is a separate baseline.

The new sample averaged 44.1 external request events per attempt including probes, about 4.9% above the archived standalone count. An immediate repeat of the 149 completed recordings avoided another acquisition. If each repeated cold run would cost the same, serving every second play locally would halve upstream traffic for those pairs. Disk, verification CPU and downstream delivery still cost resources. No cloud bill was measured.

## Offline controls

- previous150 and current150 ran the same API with prior HLS behavior emulated by disabling capture and sharing and restoring the MSE redirect, then with the new settings. Each used 150 independent cache keys over ten generated tones. Each completed 150 decodes and 300 seeks with 5,520 simulated origin events and 513,501,898 media bytes. Median / p95 start was 24 / 160 ms before and 21 / 186 ms after. Tone synthesis affected the tail. All 150 new replays decoded and sought with zero origin calls.
- beforeStress and afterStress each used eight waves of eight simultaneous listeners with tones prepared before measurement. All 64 plays and 128 seeks passed per arm. Same-track waves fell from about 1,287 to 161 events and 32 to 4 extractions, with median startup 126.5 to 72.5 ms. Distinct-track waves stayed around 1,157 events with median 126 to 98 ms. Concurrent log appends collided on at least one line, so treat counts as approximate. Earlier prevStress and capStress included tone generation and showed a worse distinct-track p95 of 729 ms vs 523 ms.
- q2 used the compiled Flutter browser audio client against local fixtures, five desktop and five Pixel 5 emulations in Chromium. All ten successors matched and were adopted. Median ready time was 367.5 ms. Median / maximum ended-to-play promise delay was 4.5 / 7 ms. This does not measure audible silence.
- long16 used 396 and 4,084 segments, about 39 min 42 s and 6 h 49 min. Both fully decoded, sought twice, replayed fully and matched a late range with zero replay origin calls. Verification took 3.2 and 24.3 s. restart16 replayed and sought all 19 intact disk entries without origin access. The deliberately corrupted twentieth entry failed closed with the origin offline.

## Reading the data

Times are milliseconds except duration, decoded and verifyTime in seconds. Percentiles use nearest rank. Use fallbackMs when first is empty on the 204 row. The 403 column counts upstream events. status is the Neatie API response. Blank values mean unmeasured. In q2, first identifies the first fixture and gap measures the handoff. Stress request counts appear once per wave. replayMs includes fetching the local file before decoding. The live seek probes decode the first frame of the target segment, with recent segments potentially cached. The local harness files live beside this checkout in the isolated experiment directory, including livecheck16.py, fixtureBatch.py, stressReady16.py, duration16.py, restart16.py, q2.py and metrics16.py.

Offline regression command from ingestion/python_proxy

```sh
python -B -m pytest -q test_hls_capture.py test_segmented_cold.py test_continuity.py test_demand_driven.py test_stream_longform.py test_stream_prepare_latency.py
```

90 passed with one warning. Keep isolated pending real-device, unfiltered selection and target-network evidence.
