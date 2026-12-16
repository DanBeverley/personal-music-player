# Standard YouTube segmented audio study

December 16, 2026 · local isolated Windows worktree · [attempts](segmented-cold.csv) · [planned IDs](segmented-panel.txt) · [long mix samples](segmented-mixes.csv) · [previous direct delivery study](COLD_START_403.md)

## Decision

Prototype a standard YouTube HLS audio path for cold starts in staging. The selected HLS variant was format 234 from the existing pinned extractor. The prototype consumes the finite media playlist and reads the listed audio segments sequentially. No Music fallback, hidden retry, cache lookup, browser cookies, credential or provider switch was used. No deployment. Keep the direct path available as a control.

## What a 403 means here

On the direct route, the diagnostic pass revisited recordings with earlier failures. Nine decoded fully and three returned HTTP 403. All three received matching YouTube player responses with status OK and stream data. The first media request reached googlevideo.com, where the server returned zero bytes, no redirect and no explicit error reason. This localizes rejection to media delivery. The evidence cannot distinguish a signature policy, a server-side experiment, rate limiting or network-related enforcement. No account challenge appeared on these three requests.

Neatie's classify_stream_failure in ingestion/python_proxy/auralis_backend/api/stream_sources.py groups HTTP 401, 403, 429 and explicit sign-in challenges under source_blocked. The verification message overstates what an empty 403 proves. A better diagnostic would separate explicit recording restrictions, explicit verification requests, rate limits and unexplained media rejection. Do not mark a recording permanently unavailable solely because a media request returned 403.

One different recording, 4U-05g1l3zU, explicitly required age confirmation during extraction. No media request was made. The harness halted at selection 96 and resumed at 97 after inspection. The restricted ID was retained as a failed start and never retried.

## Cold holdout

The preselected 149 cold requests produced zero 403s, 148 full decodes and one age restriction. All 5,173 audio segments and 296 seek checks on playable recordings succeeded. Median first frame was 1.905 seconds, p95 was 2.566 seconds and the maximum was 4.800 seconds. Three starts exceeded three seconds. Median seek time was 23.5 ms, p95 133 ms. There were no retries on failed media responses.

For 0/149 cold selections the one-sided 95% exact binomial upper bound is 1.9905% under independent trials. Conditional on reaching media delivery, 0/148 gives 2.0038%. Those bounds assume independent trials, which a shared provider and network may violate. The observed 403 rate met the target. The stricter goal of zero failed starts did not.

After the original panel finished, a [separate extension](segmented-extension.txt) covered all 64 remaining eligible recordings in the shuffled pool. It returned 0/64 403s, 64 complete decodes and 128 successful seeks. First frame median was 1.842 seconds, p95 4.222 seconds, maximum 6.849 seconds. Two outliers spent over five seconds between extraction and first frame.

Across these two disjoint panels the observed result was 0/213 cold selections with a 403, 212/213 full decodes, 7,466 segments and 424/424 successful seek probes. Pooled first-frame median 1.899 seconds, p95 2.628 seconds, eight starts over three seconds. Median seek 24 ms, p95 131 ms. The 0/212 media-only upper bound would be 1.403% under independence. This pooled statistic is descriptive because the extension was added later.

The panel used six archived radio lists. It excluded the preceding local study and pilot IDs, admitted tracks with catalog lengths below ten minutes, deduplicated video IDs, shuffled with seed 20261216 and fixed the first 149 IDs before requests began. The list includes 105 art tracks, 37 official music videos and seven user uploads. One machine, one network, one test window. A shared process and HTTP connection pool were warm. Media and extraction caches were cold. A four-second pause separated accelerated reads.

A fresh extraction identified the HLS playlist. The harness verified the expected video ID, requested the playlist, decoded every segment with PyAV and checked duration within two seconds. It then fetched the segments covering 50% and 93% again using the original playlist and decoded a frame from each. Startup ends at the first decoded frame, including extraction. Seek timings include a fresh media request and decoding. The tests do not measure speaker latency, real-time stalls, or on-device playback. The harness counted provider 403s during extraction and media delivery, including follow-up requests.

## Comparison and compatibility

Direct Opus (251) had 2/10 403s. The initial segmented trials decoded 11/11. In a separate comparison on previously failing recordings, the direct AAC path succeeded on 9/12 and segmented delivery on 12/12. These were sequential runs on a selected high-risk set, not a randomized estimate of the improvement. The direct median on successes was 1.156 seconds. Test order and time may influence the difference.

For the three recordings denied by direct delivery, a local Chromium prototype repackaged AAC into fragmented MP4 with FFmpeg stream copy, appended fragments to a MediaSource buffer in sequence and verified the muted playback clock advanced. Times were 2.338, 1.869 and 1.927 seconds from extraction start. Each maintained one continuous buffered range, matched duration and passed two buffered browser seeks plus two fresh upstream seek checks. The test performed full accelerated decoding in PyAV. It did not listen in real time or use the Flutter app.

Long-form probes covered the start, 1%, 25%, 50%, 75%, 93% and the final segment. Paradise started in 2.137 seconds, Nokia in 2.021 seconds. Each test sampled 13 segments. Long playback continuity remains unverified. Nokia has 3,511 segments, so a real-time test needs to address playlist expiry and the cost of seeking deep into the mix.

## Integration constraints

The first panel made 455 observed extractor calls and 5,617 media requests, including 296 repeated seek probes. Media payloads totaled 562,256,743 bytes for about 8.92 decoded hours. Excluding test seeks, that is about 36 media requests per full song, compared with one retained file request for a typical successful direct start. The per-request overhead is real. The media payload is still approximately one recording per full play. These figures are local observations, not a cloud invoice.

An app implementation would need a session-scoped segment index, bounded read-ahead and prompt cancellation on skips. Keep signed media URLs on the backend. Serve native HLS where supported and validate fragmented MP4 for other web clients. Measure end-to-end startup, session expiry, data transferred on skips, background behavior and concurrent load before a release. Keep private or restricted media out of recovery attempts. Separate backend verification errors from media denials in telemetry.

## Audit

Run `python -B tools/audit_segmented_cold.py` from the isolated checkout. The offline audit checks the ordered sample against both planned ID lists, excludes diagnostic overlap, checks request counts, completion, seeks and durations, and reports the observed rate and an independent-trial upper bound. The experiment harnesses are beside the checkout in hold16.py, rest16.py, diag403.py, extra16.py, room16.py, paired16.py, mix16.py and export16.py. The exported evidence contains no signed media URLs or credentials.

