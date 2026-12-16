# Cold YouTube starts, 16 December 2026

[Per-attempt evidence](cold-start-403.csv) · [Earlier full playback study](STANDARD_CONTINUITY.md)

## Decision

Keep the dependency pin and the current production configuration. No tested change has established a first-attempt rejection probability below 2%. Do not classify a recording as permanently unavailable based on these media responses.

| Local staging sample | First media 403 | Verified starts | Median time to prefix on successes |
| --- | ---: | ---: | ---: |
| August 19 pin | 0/12 | 12 | 1.323 s |
| December 12 release | 9/12 | 3 | 3.639 s |
| August, new recordings | 3/13 | 10 | 1.290 s |
| August, extractor pool enabled | 3/3 | 0 | — |
| August, spaced full reads | 2/7 | 5 | 1.275 s |
| August, 64 KiB then remainder | 0/9 | 8 | 1.251 s |
| August, single exact-length read | 1/2 | 1 | 1.369 s |

The 64 KiB arm had one 403 on the second request. TR19QSL7WuQ received HTTP 206 at 1,236 ms and HTTP 403 at 1,263 ms on the same URL while requesting the rest. Its time to prefix is excluded from successful-start latency. The relevant first-acquisition result is **1/9 affected**, despite zero opening 403s. A prefix check alone would have reported a false success. No retry was involved.

Only the first two rows are matched. Order alternated within pairs. The December arm selected TVHTML5 on 11 tracks and VISIONOS on one. All nine failures used TVHTML5. August selected VISIONOS throughout. December used 60 extractor calls versus 25 on August. The release, EJS version and selection changed together. The paired result is sufficient to reject this upgrade here. It cannot isolate one causal code change.

## What failed

For the opening failures the media server returned an empty HTTP 403 after successful extraction in the new August samples. The rejected URLs had roughly six hours remaining, no observed rewrite or redirect, and format 140. The captured fields lack an explicit reason. Given Up and I Need You each played in both arms of the earlier continuity study. Creep and pHAgYVeuFfw had earlier rejections and started here. These reversals weaken permanent track blocking as an explanation. Session reuse failed on the first fresh instance and the next two reused starts. Time of day, traffic history, network, track mix and test ordering remain confounded.

## Method and limits

Windows staging with no production access, account, Music fallback, media cache or retry. Unique IDs from six saved radio pools within each arm. Each test exercised the backend extractor and media validator directly. A start required a decodable first audio frame. Timings end at the validated prefix before decoding. These timings exclude the UI, audible playback and remote API transport. Status records the final validation response. The one successful two-call long validation also required a successful opening response. The small-read continuation is recorded separately as nextStatus.

The paired pilot used independent HTTP calls. Subsequent panels used the backend HTTP session. Rapid runs closed the stream after prefix validation and paused two seconds. The remaining panels read the entire file into memory, checked byte count and decoded duration within two seconds, then waited 15 seconds between tracks. Playback was accelerated. The small-read run requested 64 KiB followed by the remaining bytes on the same URL. Archived successful 256 KiB probes covered just two long mixes. These two sizes are distinct. No seek or device benchmark was repeated here.

New-track and pooled runs stopped at three denials. The spaced run stopped at two and the small-read run at the first rejection or failed check, with a limit of 12. The exact-length arm requested byte zero through the advertised final byte in one request, keeping the original URL and all other headers. Its panel targeted 149 different short recordings excluding all preceding IDs in this study, with a stop on the first rejection or failed check. These are screening tests with early stopping. Pooling their rates or extrapolating them to production would mislead.

A [similar upstream report](https://github.com/yt-dlp/yt-dlp/issues/17395) describes intermittent media failures with different clients. A [separate API issue](https://github.com/yt-dlp/yt-dlp/issues/18222) occurs before a usable URL is obtained. Neither establishes the reason for these specific media responses.

## Release criterion

Use a predeclared sample, record the first rejection even if renewal succeeds, and report all other failures separately. For independent observations the one-sided 95% exact upper bound drops below 2% at 0/149, 1/236 or 2/313. Choose the sample size before running. Bursts can correlate failures, so repeat across separate time windows and evaluate the intended network separately. Keep a matched control and record request load before each play. A reduction in exposed playback failures alone cannot pass this test.

