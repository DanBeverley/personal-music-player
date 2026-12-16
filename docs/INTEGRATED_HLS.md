# Integrated cold playback comparison

16 December 2026 · isolated demand-driven worktree · [attempt data](integrated-hls.csv) · [earlier extractor experiment](SEGMENTED_COLD.md)

## Scope and decision

HLS is the primary cold path for the demand-driven web client. Existing verified local recordings and pinned representations retain priority. Standard AAC is the startup fallback. Keep the candidate isolated pending tests on the target network, real mobile devices and concurrent sessions. The earlier 213-selection study used a standalone extractor. It is separate from this API comparison.

Build the web client with `flutter build web --release --no-pub --dart-define=NEATIE_DEMAND_DRIVEN=true --dart-define=NEATIE_HLS_PRIMARY=true`. Run the API with NEATIE_DEMAND_DRIVEN=1, NEATIE_HLS_PRIMARY=1, NEATIE_STANDARD_ONLY=1, NEATIE_DIRECT_CLIENT=default, NEATIE_AAC_PLAYBACK=1 and NEATIE_FOREGROUND_RENEWAL=1. Keep Opus preference disabled for this comparison. Disable NEATIE_HLS_PRIMARY at both ends to return to the previous transport. The web directory contains hls.js 1.6.13 light and its Apache license. Native HLS clients use the browser player. The MSE path uses one controller per audio element and keeps it when adopting a staged successor.

Only an active play or admitted immediate successor may start a new playlist. The API checks recording identity and duration, a finite unencrypted playlist, allowed media origins and segment framing. It serves opaque session links, keeps four recent fragments per session, and bounds the process-local registry at 32 sessions. A segment denial permits one refresh with matching timings. For a cold opening failure, capable browsers can select the direct route. On a fatal MSE error the bridge can switch back to the file at the current position. Explicit restrictions are propagated. A native HLS player cannot switch file formats midstream through this mechanism.

## API comparison

Twenty identical public recording IDs from the start of the earlier holdout, with arm order alternating. Fresh local API process, helper and empty media runtime per attempt. The control is the local current-build snapshot in the sibling control directory, with the older recommendation and queue behavior. Backend Python files in its auralis_backend directory were checked against the shared checkout. This is not a measurement of the live server.

| Observed | Current | Integrated |
| --- | ---: | ---: |
| Cold starts with upstream 403 | 4/20 | 0/20 |
| Complete decodes | 16/20 | 20/20 |
| Median first frame | 1.227 s | 2.309 s |
| P95 first frame | 1.698 s | 2.618 s |
| Maximum first frame | 1.698 s | 2.708 s |
| Successful seeks on started tracks | 32/32 | 40/40 |
| Median seek | 55.5 ms | 16.5 ms |
| P95 seek | 94 ms | 31 ms |
| Observed upstream request events, all attempts | 164 | 812 |

All four control denials occurred on media requests. HLS needed no AAC fallback in this sample. Zero in 20 has a one-sided 95% independent-trial upper bound of 13.9%. This comparison alone cannot demonstrate a sustained rate below 2%.

Latency includes acquisition to the first PyAV frame on loopback. Full playback is accelerated decode with duration checks. The control uses a two-byte opening range and seeks via a byte reader. The candidate uses the media playlist and probes the segments covering 50% and 93%. Seek time is to a frame in that segment, not sample-accurate audible resumption. Both arms can use recently read bytes, especially on the late seek. Unsuccessful starts have no latency or seek measurement.

## Request costs

Across the same 16 recordings completed by both arms, upstream request events increased from 132 to 633 (4.80×). Client requests at the API increased from 116 to 566. Response bodies sent by the API decreased from 58,300,763 to 56,686,144 bytes (−2.77%). This includes probe and seek behavior. Direct ingest byte counts from a retained iterator were incomplete, so only API delivery bytes are reported. External events count instrumented yt-dlp and Requests calls, which can include overlapping transport layers and redirects. Loopback is excluded. No cloud charges or production bandwidth were measured.

## Queue and fallback

In headless Chromium, seek the incumbent to its last 15 seconds and prepare one successor. Control uses prepare_session, candidate uses stage_next. Measure readiness to canplay, then time from ended to play promise resolution and confirm advancing position. These are not speaker gap measurements.

Three matched scenarios ran. HLS completed all three, with median readiness 1,892 ms and median gap 3 ms. The control completed two with median readiness 1,187.5 ms and gap 0.5 ms. One control incumbent failed with a media 403 before transition. The fourth control hit a sign-in challenge during extraction. Live work stopped, so this is an unmatched observation and the fifth pair did not run. On the two jointly successful scenarios the candidate buffered about 21 seconds of the successor, versus about 180–202 seconds on control. API body bytes across those scenarios were 1,792,172 versus 10,497,284. Each observation includes the incumbent seek.

The live queue harness used the web bridge and real API, not the full Flutter UI. The compiled BrowserAudio harness separately exercised HLS to HLS and forced AAC fallback to HLS with generated audio. A tiny trailing TS fragment initially left Chromium waiting for the end event. The bridge now signals end of stream after the final fragment is buffered to within 50 ms of declared duration. Both cases passed after the fix. The synthetic direct fixture supports HTTP range seeking.

## Validation and limitations

75 targeted backend tests passed. The broad run without two hanging WAL tests had 522 passes, five skips and nine failures in the storage maintenance suite. Its worktree deployment scripts were older than the tests. All 17 maintenance tests including those two passed in a separate temporary copy using the matching current deployment scripts. No deployment scripts were changed in the worktree.

For the local browser fixture, build from app with `flutter build web --no-pub --release -t tool/hls_smoke.dart --output=build/hls-smoke --dart-define=NEATIE_DEMAND_DRIVEN=true`, then run `python tool/check_hls_browser.py` with Playwright Chromium and imageio-ffmpeg. Local benchmark harnesses beside the checkout are compare16.py, queue16.py, resumeQ16.py and sumInt.py.

The session registry needs worker affinity or shared state for multi-worker deployment. HLS does not populate the existing complete AAC replay cache. Prior long-form observations are probes, not complete runs of this integration. Further validation should cover interrupted sessions, actual iOS playback, expiry during long mixes, rapid skips and request volume under concurrent use.

