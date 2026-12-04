# Next Steps

## Pinned checkpoint · Familiar opening

Resume after more Pop-heavy listening is available. The five additional seeds, the prior local ranking, and the Love Options comparison are preserved in the replay. Keep listener feedback separate from replay evidence. [Opening replay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-familiar-early-match-benchmark.json>) · [First-page replay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-familiar-first-page-benchmark.json>)

## Target implementation agreed with the user

This tracker is maintained in the conversation. Include it at the end of task responses, keeping the names, order and current statuses. The delivered Queue and Home details and the stable issue IDs below provide supporting work and acceptance checks. Add newly agreed scope explicitly, and distinguish deployment from real-user acceptance.

| Target | Status |
| --- | --- |
| Hypothesis-driven Home mixes, targeted retrieval, and stage-by-stage diagnostics | **Exploration and refill deployed.** A controlled replay retained all 16 low-evidence ideas for exploration and completed a short 1990s Progressive Rock mix in two batches while keeping the visible cards. Twenty-one focused checks passed on the combined release. Live provider eligibility, promotion and playback remain open. |
| Your Rotation cover art | **Deployed.** Workers AI uses the abstract prompt. AWS verified the three reviewed replacements for Pop, Indie Rock and Alternative Rock on active and ready Home editions. |
| Chart and genre card artwork | **Deployed.** All 12 covers were verified on the public site. Workers AI generated backgrounds for eight recurring genres and four chart formats. Neatie adds the collection title and region. Billboard Hot 100 remains a preview pending a published source. |
| Home quality validation | **Open.** Deterministic fixture scores and snapshot tests passed. Real-account promotions, playback from promoted cards, and a larger randomized blinded listening review remain. Include full-snapshot similarity and provider/worker cost. |
| Android locked-screen playback | **Ready-preload retention deployed.** A regression passes for a late indexed window and natural end while hidden. Verify Chrome and Brave on the affected phone across uncached successors, indexed-window replacement, Pause/resume and seek. |
| Explore chart validation | **Redesign deployed.** Select a saved edition to see named first appearances, returns and exits with previous ranks or last appearances, or switch to the full ranking. The live US chart returned 60 songs and eight saved editions. Physical-device review remains open. |
| TikTok Trending | **Vietnam and Global deployed.** Vietnam shows 25 sounds, 19 marked original, from 1,200 sampled Explore videos. Global Viral shows 25 sounds, none marked original, and dates show when Neatie checked it. Artwork is live on 24 of 25 rows per market. Recurring refresh and rank movement remain open. |
| Skip-aware recommendation learning | **Pending.** Agree the feedback rules and user controls. Distinguish deliberate skips and context changes from interruptions, failed streams and manual browsing, then validate that one accidental skip cannot erase a preference. |
| Frontend redesign | **Deployed.** The unified Your Rotation shelf, Listening Room and full Vinyl are live. Artist actions, saved albums, shared grey Play controls, hover-only card shortcuts with keyboard focus support, animated browse navigation, Search cleanup, Quick Play pagination and the palette changes passed focused checks. Physical-device review remains open. |
| Trending in your country | **Deployed.** YouTube supplies each market. The November 24 public check showed 22 tracks in Vietnam and 20 in the US. Confirm playback and presentation on device. |
| Daily Top 100 Global | **Free video-chart candidate verified.** YouTube Music's Daily Top Music Videos – Global returned 100 entries with durations through a public playlist. Verify exact playable coverage and sustained refresh. A daily worldwide song-stream ranking remains unverified through a supported free automated feed. |
| Daily Top Music Videos - Global | **Published.** The November 24 public edition showed 22 of 100 verified for playback. Device playback and full coverage remain open. |
| Global Weekly Top Songs | **Published.** The November 23 ListenBrainz edition showed 68 of 100 verified for playback in the November 24 public check. Device playback and full coverage remain open. |
| Top 100 Global | **Free candidates researched.** YouTube Music's global Top 100 Music Videos returned 100 entries. ListenBrainz returned 100 weekly community recordings. Deezer returned 100 from two locations with different rankings and has reuse restrictions. Getunes returned 403. Choose scope and confirm playback, recurrence, and distinct content before integration. |
| Deezer integration | **Feasibility pending.** Both public probes returned 100 tracks with durations, but the order differed across locations and no edition date was supplied. Establish which market the endpoint represents and what storage and display the terms permit before publishing a card. |
| Top 100 Country | **Resumable verification deployed.** The November 24 public check reached 92 of 100 playable in Vietnam and 86 of 100 in the US. Full coverage and device playback remain open. |

Public exploration cards share Your Rotation and sit outside the personal mix limit. The API checks providers in the background when a chart request finds an edition due, six hours after the previous source fetch. Home checks for published cards every ten minutes while active, or every twelve seconds during a refresh. Provider rank changes and track verification govern when the visible contents change.

## Your Rotation shelf follow-up

| Item | Pending work |
| --- | --- |
| One Your Rotation shelf | **Deployed.** Published regional and global cards appear alongside personal mixes. The country appears in regional titles. The Home chooser is removed and public cards use separate slots. |
| Return from a collection | **Focused widget check passed.** Home remains mounted with its scroll positions and loaded cards. Returning from detail in the test displayed the cards without another request. |
| Song count and running time | **Deployed.** Mix cards show song count. Collection details include running time when every track has a duration. Chart information retains provider credits. |
| Complete the Top 100 in batches | **Deployed.** Verification resumes by provider edition and rank after service recreation. Cards and collection headers show song counts, with rank coverage available under Chart information. Live completion across countries remains open. |
| Rotation shelf variety | **Deployed.** Small genre interests can earn a personal card from likes or repeat listening. The worker reuses known tracks and can fetch similar recordings before a genre refill. Both saved-account replays retained nine ready mixes and showed five distinct cards across three simulated editions. Pop-heavy K-pop had five of the 12 verified tracks required at the last replay. Production worker refill and signed-in promotion remain open. |

## Listening Room and mobile follow-up

| Item | Status |
| --- | --- |
| Synced lyrics motion | **Local check passed.** The highlight, text shift and follow-scroll animate together. Tap-to-seek, manual scrolling and reduced motion remain available. |
| Lyrics navigation and follow | **Deployed.** Entry centers the Lyrics pane. Progress scrolls within Lyrics while the user can stay in the artist section. The 390 px widget test passed. |
| Behind the Lyrics availability | **Deployed and verified.** Workers AI is the primary song model after the prior model returned 402. Live interpretation completed in 1.76 seconds and song conversation in 11.41 seconds. The configured Workers AI usage limits still apply. |
| Artist search, queue controls and appearance artwork | **Deployed.** Artist top songs appear beside the top result or below it on mobile. The selected queue mode has a clearer highlight. A 160 ms touch hold starts reorder, and a tap leaves playback and order alone. AWS returned both missing Jack J97 covers as valid images. Physical touch review remains open. |
| Search results and Artist Profile redesign | **Deployed.** Search has dedicated song and catalog columns, inline pagination, and related releases when the artist catalog supplies them. Artist Profile fits the portrait and displays the full bio and grouped discography. Fourteen focused checks passed. |
| Browser refresh, Search tabs and artist catalog follow-up | **Local build verified.** Refresh restores the workspace for the same browser tab and account. Search category changes reuse the current results. Artist releases sit below Top songs in the left desktop column. Show all reuses the prepared list, and the header shows available catalog counts and provider-labeled audience metrics. Fifteen focused checks passed. |
| Artist trend feasibility | **Source researched.** ListenBrainz artist rankings remain a source feasibility result. |
| Scrollable Now Playing | **Local check passed at 320 px.** Now Playing scrolls into Sleeves and the current artist's profile. Blurred previews link to each next section. The profile loads as it approaches the viewport and shows its portrait, bio, top songs and albums when available. |
| Sleeves drag and animation | **Local check passed.** The covers follow the pointer and settle into place. Arrows, tap-to-play and upward removal remain available. The fixture passed mouse drag and touch removal. |
| Automatic queue refill | **Local checks passed.** Both List and Sleeves requested a full next page at the browsing threshold. They share the existing refill and playback safeguards. Loading is automatic and the button appears only to retry errors. |
| Vinyl tab transitions | **Local check passed.** Tabs slide and fade in. Closing Behind the lyrics returned to the previously selected sleeve in the widget test. |
| Stable All, Familiar and Artist queues | **Search preload fix verified locally.** The live build waits for Vinyl to open and can hold Familiar behind the active All request. The candidate starts preloading as soon as playback from Search begins, allows Familiar while All is still loading, and keeps the result for tab switches. Four focused player tests passed. Signed-in phone review remains open. |
| Bluetooth and lock-screen resume | **Faster foreground recovery deployed.** A fully buffered stalled resume triggered a retry 358 ms after returning to Neatie in the compiled replay, versus 3,098 ms before. The controlled Safari tests still fail while locked, including HLS. A native test remains deferred. Physical iPhone confirmation of the faster recovery is open. [Browser replay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-foreground-resume-browser.json>) |
| Cached successor startup | **Earlier cache lookup deployed.** Mobile looks up its immediate successor while the current song is playing. A locked seek to the end can use the ready direct link. Sad But True reached the same cached bytes in a median of 336 ms direct versus 1,070 ms through the redirect on the test host. Measure the tap or transition to audible playback on the affected phone. [Cached route benchmark](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-sad-but-true-cached-route-benchmark.json>) |
| Familiar queue coherence | **Deployed and replayed against both active account pools.** For Enter Sandman, 41 tracks from Rock-heavy’s history qualified and 23 were selected. Only one from Pop-heavy qualified and was selected. For Baby on Pop-heavy, 51 played tracks qualified, 22 of the 24 selected tracks had been played before, and all eight opening picks came from history. The previous ranking selected six previously played tracks. **Love Options follow-up open.** November 27 server records show All batches just before the report and Familiar batches earlier. The records do not tie either response to the exact visible queue. The profile with the earlier anchor events was Pop-heavy. That replay selected 1 of 24 from history and zero of three NewJeans titles available as discovery candidates. The comparison profile selected two played NewJeans titles and admitted four other opening songs on the general Pop label alone. Its 718-track snapshot contained 324 tracks last played at least 30 days ago, including 79 played at least twice, omitted by the newest-384 cutoff. Pop-heavy had 210 played tracks in the refactor benchmark. |
| Mobile mini-player controls | **Compiled browser checks passed at 320 and 390 px.** Previous, play/pause, next, add to playlist and like are on the bar. The desktop Queue button passed at 1060 px. Physical touch acceptance remains open. |
| Mobile Sleeves scrolling | **Deployed.** Compiled Chromium checks at 320 and 390 px passed horizontal cover drag and vertical swipes into the artist section. Physical-phone review remains open. |

## Familiar queue follow-up

| Item | Status |
| --- | --- |
| Recover older favorites | **Implemented locally.** Familiar considers a bounded older-history sample and favors fitting older repeat plays and likes early in a page. The focused fixture recovered an older favorite outside the recent-history limit. Pop-heavy had three tracks last played at least 30 days ago and none played twice, so this account could not validate that behavior. |
| Match the sound and use several anchors | **Implemented locally, mixed replay.** Keep the starting track across refills and reloads. Up to four fitting history songs provide saved similarity and artist links. The browser sends older favorites and eligible likes beyond its Home sample. Love Options went from one to three previously played tracks in the first eight, from BESTie, BTS and 2NE1. NewJeans appeared as discovery. The account had no recorded NewJeans plays. Three other seeds reached six or seven previously played songs in the first eight. Fifth Harmony reached five on the cold first page and seven in the separate warm ranking. |
| Early strong discovery | **Implemented locally and replayed.** One strong unseen match can take slot five when it has more specific evidence than the existing pick. Popularity breaks ties after musical evidence. The browser carries the opening position through refills and reloads. Five additional Pop-heavy seeds were replayed against the prior local ranking. Fire promoted Boombayah for shared K-pop and a top radio relationship in one provider snapshot. The other four kept their opening. Teacher's Pet had broad Pop matches and November Rain had broad Rock matches with limited evidence for a ballad-like sound. In the original Love Options replay, LA DI DA rose from tenth to fifth on shared synth-pop evidence. OMG stayed at twentieth. [Opening replay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-familiar-early-match-benchmark.json>) |
| Make room for repeat plays and related styles | **Implemented locally, follow-up open.** Monster by Lady Gaga, I'm In Love With a Monster by Fifth Harmony, and Favorite Girl by Justin Bieber were verified as repeat plays. Monster ranked fourth for Favorite Girl and second for Call Me Maybe. Favorite Girl ranked fourth for Monster and fifth for Call Me Maybe. Consistent tagged works by the same credited artist supported Favorite Girl when exact recording tags were absent. The Fifth Harmony song did not appear on the other four seeds. Its exact recording had no Last.fm tags and not enough corroborating saved artist evidence. As a seed, its first cold fallback produced a short page, then filled once radio responded. The candidate leaves a short local page eligible to refill after an empty radio response. Validate opening fit with device history and likes. |
| Adapt discovery to the listener | **Discussion only.** Pop-heavy reports a preference for replaying known songs. Rock-heavy was a hypothetical example of a different preference. Consider the selected queue mode as the session's starting point, then test small changes in the number of unfamiliar songs among candidates that already fit. Compare intentional replays, likes and sustained listening across several sessions, using tracks actually played and accounting for queue position. Ignore track changes caused by playback failures or interruptions. Evaluate fixed and adaptive mixes before enabling automatic changes. |

**First-page readiness is implemented locally.** The Home worker saves a small track-only view with each new candidate snapshot and backfills older snapshots it revisits. Familiar reads it directly and can start with saved listening history while a legacy snapshot is still being prepared. A short playable page can return while public song radio continues in the background. An isolated read-only AWS replay against Pop-heavy returned first pages in 123 ms–1.32 seconds across five seeds. The cold Fifth Harmony case returned seven songs in 1.32 seconds versus 3.18 seconds for the installed code. It reached 24 songs at 3.57 seconds with follow-up calls. Recommendation acceptance with the signed-in listener and live device timings remain open. [First-page replay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-familiar-first-page-benchmark.json>)

Validation passed for 14 focused backend tests and seven browser-player tests. The wider suite exposed three existing failures involving an expired job lease, a retired exposure helper, and an incomplete radio fixture. All three reproduced with the installed code on scratch data.

Baseline rules for future adaptability:

1. Let the queue tab set the starting point. Familiar starts mostly with previously played songs, including older favorites that fit. All leaves more room for discovery. Both require musical fit.
2. Learn from tracks the listener actually hears across several sessions. Treat likes and intentional replays as stronger evidence than one completion. Account for queue position and ignore playback failures and interruptions.
3. Adjust by one slot at a time when the evidence supports a change. Add a related unfamiliar song when the listener repeatedly returns to discoveries. Restore a fitting favorite when comparable unfamiliar picks are consistently passed over. Keep the default if the evidence is thin.

## November 23 playback and Home follow-up

| Item | Finding and next step |
| --- | --- |
| P1 · Off-theme track in All queue | **Investigated.** The November 22 log shows Duality at position 1, the next related batch while Last Resort was playing at position 22, and STRONGER at position 41. Its position strongly points to the Last Resort batch. The report has aggregate counts, with no per-track reason. A current guest replay did not return the recording in either seed’s first 30 results. Add seed and per-track origin diagnostics and require plausible musical or catalog evidence before novelty can raise an unfamiliar song. Use explicit synthetic-audio disclosure when available. |
| P1 · Cold and cached playback latency | **Cold playback recovery deployed.** The running warmer reported ready in 1.92 seconds. Four fresh public requests, including three prior failures, used its output and began sending audio in 0.98–1.38 seconds on the first YouTube Music attempt. The installed fallback decoded audio after an immediate forced primary failure in isolation. Phone startup and naturally triggered fallback remain open. Four verified R2 hits took a median 1,150 ms via redirect and 259 ms direct. Cache-only preparation supplied all four URLs in 715 ms. |
| Older cached tracks | **Investigated.** One of 21 cached starts took 1.06 seconds at AWS, with 0.88 seconds spent preparing the opening R2 bytes. The object-age sample does not establish an age effect. Compare direct delivery and relay on phones using the same stored object and distinguish API time from audio startup. |
| Queue opens at the current song | **Deployed.** Opening Vinyl List jumped to the current occurrence at position 19 in Chromium. The jump is tied to opening List, leaving later browsing and drag reorder under the user's control. |
| Likes Artist section and initial queue order | **Deployed.** The combined build’s browser check played the fourth liked song, verified queue order 4, 1, 2, 3, 5, and restored both Artist views after one exact-recording lookup. |
| Download songs for offline Library | **Deployed under W08.** Home, Search, Queue and Explore offer offline saving. Eligible sources can download directly. Other songs can be saved with an audio file the listener supplies. Production still needs a catalog source that allows downloads. |
| Albums and artists from listening | **Deployed.** Existing discovery pools are supplemented by listening and likes, with bounded acquisition for exact album IDs from the artist's catalogue. Familiar albums and artists alternate with discovery near the front when both are available. Verify real-feed coverage and promotion. |
| More Like Your Plays redesign | **Pager deployed.** The worker and composer use the same verified ranking. The replay published at 21 related tracks and kept completed mixes during thin replacements. The web shelf shows eight tracks in four rows and two columns, with animated paging and position dots. Play mix and Open mix were removed. Chromium verified desktop and mobile layouts. Signed-in production verification remains open. |
| Public mix labels | **Deployed.** Cards and detail headers show song counts. The provider and edition are available under Chart information. |
| Card and collection duration | **Deployed.** Shelf tiles omit totals. Collection detail shows the total when every track has a duration and omits it otherwise. |
| Community playlist variety and labels | **Deployed and public check passed.** Up to eight personal and related artist inputs. Six public artist queries returned eight cards from eight creators, changing the Home edition changed the lead card, and the opened playlist returned 24 tracks. Compiled Chromium verified stable shelf order during refill. Provider attribution stays in detail. Signed-in device checks remain open. |
| Embed full Vinyl in Now Playing | **Deployed.** One Vinyl section contains all five tabs in Now Playing. Sidebar, dock and player shortcuts open the appropriate section or tab on that page. |
| Remove Play this track | **Deployed.** Sleeves uses the cover's playback action. |
| Now Playing loop and lyrics | **Deployed.** The hero's repeat-one uses the player state and its lyrics button opens the embedded Lyrics tab. |

iPhone Brave cold-start and post-redirect latency are recorded for the separate playback discussion. [Session findings](CURRENT_STATUS.md#november-20-iphone-brave-session-and-live-rotation-follow-up)

## Start the next work session

Portfolio engineering evidence is recorded in [Current Status](CURRENT_STATUS.md#december-2-engineering-evidence-for-the-portfolio). The December 3 [production audit](CURRENT_STATUS.md#december-3-production-request-and-capacity-audit) recovered gateway totals and playback and worker counters. Per-route counts need normalized route labels because live access logs strip URIs. Provider counts, R2 operations and stored bytes, real-device playback timings, and blind queue feedback remain open. The near-full host and failed daily backup make O04/O05 recovery the priority before pruning or deployment.

1. Confirm the requested target and read the current release summary. Check the checkout and dirty files before editing. The browser/backend source for the latest releases is in the release checkout linked from PROJECT_OVERVIEW.
2. For Home acceptance, capture the build and artifact IDs, concept decisions and track lists across at least three real promotions. Check coherent content, specific titles, familiar additions, discovery, cross-card overlap and actual playback.
3. For the blinded review, use consistent, eclectic, sparse-history, changing-interest and thin-catalogue profiles. Randomize presentation order, hide composer identity and show title, subtitle and every track. A 20-pair/70% screen is an initial check only. Report sample size and uncertainty alongside the scores.
4. For Android, collect the current-session report after locking once across at least three natural boundaries, including an indexed-window replacement. Compare source/version, browser buffer, gateway arrival, native errors and advancing media time. Emulator evidence alone does not close this target.
5. For Explore, inspect the current shipped interface before treating an older screenshot or W01 note as a current defect. Make missing metrics explicit and keep each provider's measurements labelled.
6. Pending TikTok and skip-learning work starts with the source and behavior investigation in the tracker. Further implementation follows the user's chosen target.
7. Review the [Listening Room controls draft](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-controls.html>) on Desktop and Phone. The [expanded Listening Room draft](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-expanded.html>) remains the prior design checkpoint. The updated draft uses demo playback, lyrics, chat and charts.

## Current delivered work needing user acceptance

- The November 18 release changes Familiar ranking, Community detail, mode selection, queue refill, locked Android handoff and Quick Play arrival. On the tested account, compare different seeds, compare Familiar with Artist from a long Community playlist, and jump or edit near the queue end while observing early refill. Verify Quick Play on a cold visit and reopen several public playlists across Wi-Fi and mobile data. [Verification and scope](CURRENT_STATUS.md)

- Quick Play investigation is parked until the user reports another occurrence. AWS access logs exclude this endpoint. The older browser trace and local timing and result-count diagnostics are available for follow-up.
- Familiar follows the playing song and uses related history, likes, era and popularity to rank compatible songs. A bounded seed-radio lookup can expand thin queues. Generated queues hold the current song plus up to 24 upcoming tracks. The Artist tab follows the currently credited artist.
- Jump back in combines Home's recent/frequent shelves. Library history is inline and its desktop playlist cards are smaller. Rediscover uses older liked or repeated songs with a 30-day listening gap.
- Community means public, user-created **YouTube Music** playlists matched using sampled track credits. The current Home shelf uses the existing Search cache. Neatie playlist sharing is absent from the current UI.
- Recommended artists require relevance evidence and an identity-owned cached portrait. New artifacts preserve admitted credits awaiting artwork. A short legacy artifact needs normal rotation before it can acquire that reserve.
- Popular and Popular Radio were removed from Home by agreement. Charts and New Releases live in Explore. Singleton genre/theme cards fold into Your rotation. Home/Search scroll restoration and per-recording Last.fm tags are deployed and still need real-usage quality checks.

The stable backlog retains account ownership, diagnostics, backups, memory, CI and recovery work. Older dated counts and release labels describe their checkpoint. Use the current target table and dated deployment evidence to resolve a conflict before changing a status.

## Retained backlog and dated checkpoint notes

**Historical November 3 queue:** that checkpoint counted 56 open IDs and 10 closed IDs, with backup, snapshot, album-duplication, profile-cache and client-processing tasks under T05/T06/T07. Those counts and measurements retain their original date. The current tracker is above. The supporting web/backend backlog is in the [release checkout's NEXT_STEPS](<C:/Users/ADMIN/.codex/visualizations/2026/10/01/01a0f4dc-c0df-7732-8520-f417a981e160/neatie-portfolio-release/docs/handoff/NEXT_STEPS.md>). Older rows below retain this develop checkout's native history.

Consolidated October 3, updated October 9, 2026. This is the complete retained queue: **66 tracked entries across ten areas**. Read CURRENT_STATUS for shipped work, KNOWN_ISSUES for diagnostic evidence, ARCHITECTURE for contracts and OPERATIONS for hosting/backup details.

Current AWS web build is `2026-10-09-resume-home` at https://neatie.duckdns.org/, with H01–H14, album transport and the quiet minimal desktop-first frontend/refinement. Frontend/backend source is committed/deployed through 05167ad; tests/docs/runtime/private files remain excluded and nothing was pushed. The October 5 audit supersedes zero-qualified supply: 32 shelf-qualified albums and a 36-card radio reserve. Proof/coverage/frontier corrections and reserved mix slots pass **202 focused checks and three persisted-profile radio simulations**. At the 12:08 UTC recheck, 146 retained albums pass 1,498/1,498 selected proofs and radios 408/408, without within-card duplicates; simulations pass with 6/6/4 unfamiliar discoveries. Real-account open/play, three genuine promotions and iPhone acceptance remain open. The authorized local cleanup removed 2.09 GiB and corrected T01, with 30 web/four main catalog checks passing; that earlier local batch left hosted runtime, backups and deployment unchanged. The October 8 authorized storage rollout subsequently retired six more helpers, converted inventory losslessly and physically shrank SQLite; T05/T07/O04/O05 below retain the remaining acceptance and recovery limits. KNOWN_ISSUES owns remaining conditional candidates.

## How to use this queue

October 9 combined follow-up points **1–5 are deployed, awaiting live/device acceptance**; these numbers are separate from the earlier five P06 optimizations. Build `2026-10-09-resume-home` strengthens bounded reports, removes shared codec/SQL/logging delays, durably queues listening follow-up, corrects capture scheduling, resumes native interruptions using the existing resource and releases Welcome after Home paint with a bounded unavailable-feed escape. Home no longer waits for library hydration; library reads overlap and accepted-feed successor work follows delivery. CURRENT_STATUS owns tests and OPERATIONS owns compatible rollback/opt-out. All 66 IDs remain. Remaining implementation: points 6–7, live same-account history/counts separate from immutable feeds and bounded metadata, then Search/detail reuse, optional enrichment and versioned static caching. P01–P06/H09/H10/H14/S06 still need device/account validation; no iOS closure or latency SLA is claimed.

After deployment, compare cold play, server-confirmed full-cache replay, repeated skips, natural next and rapid queue replacement under idle and worker load. Report build/UTC plus startupMs/nextGapMs, cacheTier, failureCode, requestPurpose and redacted detail timings. Confirm requestedTrack is distinct from active track; a remote-resume incident must remain exportable after preparation noise and reload. Verify account play/repeat/reload counts and recovery after an API/worker restart, with no double feedback. Continue short/long pause, hidden startup and lock/Bluetooth checks on iOS Brave/Safari/Chrome; the local changes do not establish their acceptance.

- **Fix:** implementation remains needed or a confirmed code defect remains.
- **Validate:** implemented/deployed behavior still needs live, account or device acceptance; do not implement it again merely because its checkbox is open.
- **Recheck:** an older audit/test finding has no documented closure; revalidate current code before changing it.
- **Decide:** a product/hosting choice remains; listing it does not authorize external actions.
- **Deferred:** retained roadmap/cleanup, not immediate release scope.
- Combined labels mean both engineering and acceptance remain. IDs identify entries, not estimates of effort; an entry may contain several related checks.

Immediate focus is H01–H08 data/artwork acceptance and H01–H14 device acceptance. Completed source/storage reduction and recovery evidence are recorded in KNOWN_ISSUES; remaining source/runtime candidates still need their stated dependency and retention checks. A05/A06 are retained Android account-ownership defects and must be handled before expanding account mutation rollout. See L01–L03 for playlist sync and conflict handling. Hosting runway O01–O05 remains operationally important.

October 4–5 continuation: H01–H14 are deployed with rollback and public build/hash/health verification. H05–H08 cover album frontier/cursor persistence, semantic radio source joins, admitted discovery seeds and identity-owned artwork/actual-artist novelty. The earlier 98-album failure checkpoint is historical; fresh qualified albums and single-rotation radio depth have recovered. The eight supply entries remain open for fresh artwork/relevance, published open/play and three live rotations. Worker acquisition/backoff remains bounded. See CURRENT_STATUS for dated deployment and test scope. H09–H14 device/cloud acceptance is pending; fixtures do not establish it.

October 8 latency investigation (no application change/deployment): KNOWN_ISSUES records startup/asset timing, synchronous request-diagnostic database trips, full inventory expansion before Home serving, transient Search-lock blocking, detail refetch/enrichment and speculative queue-preparation waits. Proposed order is diagnostics/lock contention, Home's critical path and accepted-feed arrival, then measured playback/detail/static-cache work. Keep all 66 IDs and existing statuses; this extends H10/H14, S06 and P06. A welcome overlay must not hang on a never-prepared/offline feed or block auth/deep-link navigation. Live stored provider timing probes remain pending specific permission; real signed-in/iPhone/cache-play benchmarks remain open. No numerical audio SLA or completed latency improvement is claimed.

October 9 original combined investigation plan (points 1–3 subsequently implemented locally above; not deployed): first repair bounded failure/timing capture (actual resume incidents, fixed failure code, cache tier, request purpose and detail GETs); then shorten shared SQLite write transactions and remote-database/logging work, including durable listening acknowledgment and initialized repository reuse. Correct the existing capture scheduler's upcoming/background admission and healthy paused-resource reuse, with native lock/Bluetooth comparison across iOS Brave/Safari/Chrome. Serve accepted Home before successor work, parallelize essential library reads and release Welcome after active-feed paint with bounded preparing/offline escape and gentle arrival motion. Separate live account history/counts from immutable recommendation rows and bounded recent metadata, preserving canonical identity and durable idempotent retry. Finish Search/detail reuse, optional enrichment and versioned static-asset caching. KNOWN_ISSUES records fresh timings: normal Home traces 3.3–3.6 seconds before logging; warm Search about one second; the latest mutable candidate decode/re-encode alone takes 5.7 seconds in an operation currently inside the writer transaction. The supplied 16.9-second recommend response was background preparation. Exact lock-screen cause, server history deletion, album timing and server-confirmed full-cache device latency are still unverified. Before/after acceptance must compare cold/full-cache/skip/natural-next, short/long pause and hidden startup under idle/worker load, Home first active paint, cold/warm Search/details and same-account repeat/reload history. Preserve existing IDs, rollback, admission, byte identity and storage recovery; this extends P01–P06, H09/H10/H14 and S06 rather than creating another subsystem.

P06 points **1–5** are deployed in `2026-10-08-cache-cold-latency` / 015440d (backend/browser transport 123c126). Points 1–3 provide parallel next-two buffers, shared same-track work and exact-resource prefix delivery. Points 4–5 add coalesced R2 HEAD, ETag-bound cached prefixes, 32 KiB first reads, single cold compatibility attempts, matching active-player metadata and expiry-aware lookahead/resume. All remain **Validate**, with no numerical SLA or device closure. Test cold play, server-confirmed full-cache replay, immediate/repeated skip, natural next, rapid queue replacement, seek and queue continuation after 5–10 minutes idle, during idle/worker activity. Pause over 20 minutes then resume: same song/position, fresh resource, actual audio. On iOS Brave/Safari/Chrome also lock/change tabs during startup, remote resume after short/long pause, Bluetooth and foreground return. Confirm no duplicate audio, unexpected restart, skipped track or false playing state. After each case use Diagnostics → Capture current state → Share/Download report; compare startupMs/nextGapMs and preparation timing/prefix flags with server cache evidence. Repeated listening alone does not prove full caching. Retain P01–P04 account/locked/Bluetooth checks and all 66 IDs. Home/Search/artist/album critical-path latency remains future work.

## Accumulated H01–H08 acceptance checklist

Test on desktop and iPhone Brave/Safari/Chrome using AWS build **2026-10-08-cache-cold-latency** at https://neatie.duckdns.org/. Confirm the desktop footer or Diagnostics build after reloading. Use both your signed-in account and a separate guest session. Capture build, UTC time, screenshot, action sequence and a small Diagnostics Share/Download report for failures; do not include credentials. Existing immutable feeds can retain older artwork/metadata until the backend promotes a genuinely newer feed. The new browser origin requires fresh sign-in; old-origin guest history/queue remain on the old address.

| ID | Device actions and expected result | Server acceptance still needed |
| --- | --- | --- |
| H01 | Inspect track/mix artwork in Home, Search and details, then reload and revisit. No white-star provider placeholders; valid covers persist and alternate artwork is attempted when an image fails. Today's Pick's visible cover also has H11 checks below. | Inspect newly built artifact metadata and stored repairs; an HTTP-200 image alone is insufficient. |
| H02 | Review Recommended Artists against actual listening/likes. Open unfamiliar recommendations and report obviously unrelated examples. Account and guest feeds must stay separate. | Confirm admitted identity/relationship/profile evidence; novelty or popularity alone cannot admit an artist. |
| H03 | Check genuine artist portraits across Home and artist detail; repeat after reload and a new feed. Missing portraits must remain honest; no song/album cover presented as an artist photo. | Verify exact-identity portrait repairs, including track-derived credits, and retain unresolved provider misses. |
| H04 | Open every published album, check cover/title/artist and usable track list, play individual tracks and Play album from the selected index. Record any source failure with Diagnostics. | Verify bounded transient-source retries and persisted detail: all tracks when fewer than six, otherwise at least six and 80% coverage. Zero qualified albums remains a supply failure, not permission to weaken publication. |
| H05 | Revisit albums after real listening/likes and newly prepared feeds; distinguish unchanged saved feeds from newly acquired supply. Browsing recommendations must not increase listening counts. | Verify supported album seed rotation, exhausted-provider exclusion, cursor wrap-to-zero and persisted progress. Device screenshots cannot prove these worker contracts. |
| H06 | Open several radios, inspect every track label and play different selected tracks. Selected title/artist, queue index and audible source must agree; no Unknown labels or duplicate physical songs under conflicting metadata. | Recheck canonical/source/version matching and physical-source deduplication in fresh radio inventory/artifacts. |
| H07 | Count Popular Radio cards and usable tracks, then open/play artist, discovery and mix radios. Other Home rows must still work while radio supply is incomplete. | Require 10–15 cards, at least eight playable tracks per card, at least three non-mix discovery cards and two verified mixes. October 4 later audit: eight visible cards; depth/discovery failed. |
| H08 | Record radio artists/order/artwork over **three genuinely distinct promotions**, waiting for ready successors before each Refresh. New artists should appear first; portraits belong to their artists and mixes use distinct genuine artwork. | Compare actual artist identities: at least three changed artists per rotation. Changed mix IDs or repeated button presses are insufficient. |

When Refresh shows its ready dot, tap Refresh once and record the before/after feed diagnostics. The separate ready-message control was removed. Do not spam Retry to bypass worker backoff. Album/radio absence is a recorded failure or blocked acceptance case, never an automatic pass. October 5 qualified supply and three radio simulations supersede October 4's zero-qualified/eight-card checkpoint; actual published account open/play and promotions remain unaccepted. Non-sensitive database audits are authorized; sensitive access needs permission.

## H09–H14 deployed implementation and device acceptance

Current AWS build **2026-10-08-playback-reports** retains the October 5 changes to H10–H14 and their motion/presentation refinement; H09 adds deterministic verification of existing history/count behavior. The first redesign passed 68 focused checks; this refinement passed 31 focused Flutter checks and synthetic 1440px/390px/320px rendering/actions. Run the following device checks on this build; retain the H01–H08 supply gates. The album hero remains unavailable until qualified album supply exists:

| IDs | Device acceptance |
| --- | --- |
| H09 | In guest and account separately, play through actual progression, repeat the same song, reload, seek, pause/resume and Retry Home. A real repeat adds one play; seeking, restored position, browsing and Retry add none. Switch guest/account and accounts A/B, including during requests; no history/count leakage. Verify cloud merge/reload as well as local counters. |
| H10 | Scroll Home, visit Search/detail and return; also switch browser tabs or background/foreground the phone. Existing feed, scroll and browsing stay stable; a bounded queue-status check exposes ready successors without automatic promotion. Rapid returns must not multiply requests. Only explicit Refresh accepts a new populated feed. |
| H11 | Today's Pick displays its exact song cover or an honest missing-image state, readable song/artist text and a working play control at desktop/phone widths and larger text. Selected track and audio agree. |
| H12 | Qualified Featured Albums advance after seven seconds at rest, wrap forward from last to first and keep looping. Indicators and open/play must match the visible album before and after wraps. Manual swipes/indicators work; autoplay pauses while Home/browser is inactive or reduced motion is enabled. Without embedded preview tracks, Play opens usable album detail for a second explicit gesture. Empty qualified supply remains hidden. |
| H13 | Artists are circular with readable names; mix/radio cards are distinct; collages use distinct supplied artwork. Artist radios must not borrow unrelated track covers. No invented zero-song counts. Check portrait/card layouts with larger text. |
| H14 | Last played/frequent strips retain order and selected queue index. Likes/unlikes update Home and details across reload; track Options can play/discover, like and open supplied artist/album IDs. Verify mix/radio covers, metadata, Play all, ordered track taps and More paging. Only backend-supported Home lanes appear, with backend tracks/albums/artists. Playlist mutations remain disabled; assistant is W04. |

Refinement acceptance: inspect the favicon/Apple icon and startup equalizer, Home row-header arrows and Search's labelled paging buttons. Search input/filter/Top result must be spaced correctly. Test entry/artwork/control transitions with normal and reduced motion, then Home -> Search -> Home during playback: scroll, query, queue and audio must remain intact. Loading feedback must stay inside its relevant control/surface; Refresh's ready dot replaces the removed message. These checks extend existing H10–H14; all 66 queue IDs/statuses remain retained. Manifest branding does not close W07's PWA update/cache/device gates.

## Completed work and historical claims

- October 5 supplemental acceptance stays within the existing Home/playback/account entries: review desktop spacing/typography, sidebar navigation, daily pick, album indicators and artist/mix/radio/track presentation. Verify the dock's play/pause/seek, next/previous, likes, repeat and queue. On phone, expand/collapse the dock, repeat and open Queue, including long titles and larger text. Check Search results, Library and account flows retain their behavior after the restyle. The visual pass does not close H01–H14 or P01–P06 device/data gates.

- AWS x86 deployment and restoration of the September 20 runtime are complete, including SQLite integrity, HTTPS, public build/hash, desktop real playback/seek/reload and API/worker restart checks. Oracle is stopped; A1 is an optional alternative, not the current migration blocker.
- The October 1 Search/radio/history/startup batch and October 3 history metadata, initial Retry, mix-reservoir, metadata admission/bundle and Search timeout fixes are deployed. Do not queue a duplicate deployment or replacement Search/Home architecture.
- The latest screenshots support populated Home with recognizable track labels. Artwork, relevance, optional album/radio shelves and device parity are not thereby accepted.
- Everlong timeout preservation passed public Chromium; actual iPhone enrichment/tab-return acceptance remains S05.
- Ordinary user login and playback are observed. The full email/Google/recovery/isolation/library matrix remains A01–A04.
- Android related-song playlists, Search scrolling and New Releases baselines were accepted. Keep those baselines; investigate a fresh regression rather than redoing accepted implementation.
- September 29 five-album and 13-radio results belong to older Oracle runtime checkpoints. Current AWS album/radio supply does not inherit those results.
- The September 20 archive was used for the AWS restore. The newer downloaded AWS archive is hash/SQLite verified, not full-restore tested, and predates the latest history/Search fixes.
- The September 7 cleanup audit is partial and historical. Its proposed deletions, test rewrites and findings have no blanket completion claim. A05/A06 still match inspected account-scope code; other cleanup entries require current dependency/test checks.

Evidence: [current status](CURRENT_STATUS.md), [known issues and dated diagnostics](KNOWN_ISSUES.md), [architecture/contracts](ARCHITECTURE.md), [operations/recovery](OPERATIONS.md).

## Home data and interface

Evidence: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| H01 | Validate | Accept deployed placeholder rejection and persisted exact-source/alternate artwork repairs. | Meaningful covers survive reload and appear consistently in Home/Search/details; HTTP 200 alone is insufficient. |
| H02 | Validate | Accept deployed shared admission, artist relationship evidence and profile compatibility in fresh Recommended Artists. | Raw global popularity cannot bypass relevance checks; no name/title blocklists. |
| H03 | Validate | Verify deployed identity-owned portrait repair for artists derived from tracks. | Fresh artifacts gain actual artist portraits without album/track art substitution; inspect unresolved provider misses. |
| H04 | Validate | Accept deployed transport parity, per-occurrence matching proofs, distinct physical album sources, preserved coverage and persisted details. | October 5 audit has 32 shelf-qualified albums; 12:08 retained proof check passes 1,498/1,498. 202 focused checks pass. Real-account open/play acceptance remains, without lowering coverage. |
| H05 | Validate | Accept deployed profile album frontier, exhausted-provider filtering, zero cursor wrap and persisted seed progress in fresh AWS enrichment. | Distinguish missing seeds, provider failure and verification failure; recommendations never become listening evidence. |
| H06 | Validate | Verify replacement of contaminated Popular Radio metadata in newly composed AWS artifacts. | The 12:08 postdeployment reserve passes 408/408 matching selected proofs with no within-card duplicates. Older immutable ready artifacts retain earlier content; fresh open/play and Unknown-label checks remain. |
| H07 | Validate | Accept deployed independent radio replenishment, occurrence proofs, eligible frontier and reserved mix slots. | Three current persisted-profile simulations pass with 12/13/14 cards and 6/6/4 unfamiliar discoveries. Require 10–15 cards, >=8 playable tracks/card, >=3 non-mix unfamiliar discoveries and >=2 verified mixes across three real rotations; radio does not block other rows. Reserve target 18 remains maintenance headroom. |
| H08 | Validate | Check radio novelty across rotations and artwork ownership. | At least three changed artist identities, new-first ordering, genuine owned portraits and distinct mix artwork sources. |
| H09 | Validate | Accept guest and account listening/count/history behavior after listening, repeat, reload and Retry. | Actual progression earns rows; seek/restored position does not fabricate plays; no guest-to-account leakage. |
| H10 | Validate | Accept deployed bounded Home foreground/re-entry revalidation. | Visible browsing stays stable, readiness stays backend-owned, and ready successors become discoverable. |
| H11 | Validate | Accept deployed Today's Pick cover and song/artist/play hierarchy. | Cover is actually attempted; missing-cover handling remains honest. |
| H12 | Validate | Accept deployed animated album hero, indicators/open/play and Featured Albums label once supply qualifies. | Qualified persisted supply, seven-second advance, reduced motion and responsive layout; usable details. |
| H13 | Validate | Accept deployed circular artists, distinct mix/radio cards and collages. | Desktop/iPhone presentation with genuine portrait/collage data; no fake zero-song counts. |
| H14 | Validate | Accept deployed recent/frequent strips, track actions, backend lanes/likes and collection details. | Preserve order, scoped likes/play/navigation and paging. Playlist sync remains L01–L03; assistant is W04. |

## Canonical Search

Evidence: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| S01 | Fix / Validate | Resolve cold first-attempt partial-title relevance and Top/Songs agreement. | Fresh when september ends must be assessed before private selection; retain ambiguity, uncommon names and version/credit guards. |
| S02 | Decide / Validate | Review stale snapshot serving and personalization quality in the existing Search pipeline. | Agree freshness and selection-memory behavior; verify existing revalidation instead of building a second search engine. |
| S03 | Fix | Expose recent search history and picked search play cards. | Account/guest-scoped history, clear behavior and correct replay/navigation. |
| S04 | Validate | Accept private rendition preference and cross-surface explicit-selection learning. | Home/artist/album/search selections teach only relevant explicit queries; auto-next/repeat does not; other accounts unchanged. |
| S05 | Validate | Verify newest-build Everlong enrichment, tab/detail return, revision replacement and paging. | No timeout disappearance, stale-generation results, polluted artist surfaces or scroll/pagination loss; correction opt-out works. |
| S06 | Fix / Validate | Measure and address cold/warm retrieval and response-construction latency. | Record first usable result separately from total enrichment and snapshot-hit time; no fixture-only latency claim. |

## Discovery queues

Evidence: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| D01 | Fix / Validate | Measure next-ten overlap, candidate/exclusion counts and exhaustion across new starts; refresh/expand existing related supply. | Shuffling alone does not pass diversity; transient provider failure is retryable. |
| D02 | Decide / Fix | Expose explicit new discovery/refresh action where needed. | Existing/restored active queue and album/playlist order remain stable; audio-cache eviction is not a recommendation fix. |

## Playback and failure traces

Evidence: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

The October 8 `2026-10-08-playback-reports` correction is deployed on AWS at both web addresses, with rollback retained. Run P01–P04 first in Brave, Safari and Chrome on the same iPhone. Record browser/iOS version, build and UTC. For a failure, use Diagnostics → Share report or Download report; Copy summary is the short-text fallback. Capture current state is available when a silent failure was not automatically recorded. Confirm the build after reloading before testing. Automated/public smoke checks do not close native-device gates. P05/P06, server expiry/cache behavior and HD player artwork remain unresolved; this frontend pass did not change the server scheduler or artwork resolution.

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| P01 | Validate | Test warm/cold lock, tab/app switch and leaving during startup in iOS Brave/Safari/Chrome. | Honest startup/interruption/error state and selected/audio/session agreement; browser termination is a separate limit. |
| P02 | Validate | Test Bluetooth and manual locked Play after immediate, 5-, 30- and 120-second pauses in all three browsers. | Compare command arrival, Promise, native session, pause duration and actual progress; verify position, pause/skip and foreground recovery without a reload loop. |
| P03 | Validate | Run 30–60+ minute queues with seek, repeat, next/previous, lock/unlock and deliberate failure/retry. | No silent advancing audio, false playing, wrong resumed track or unnecessary source re-resolution; retained diagnostics survive reload. |
| P04 | Validate | Export a fresh failure report, reload and re-export; test file share/download and summary copy on iPhone. | UTC/build/device, selected/playback IDs, operation, buffer/timing and exact rejection survive; no account IDs/tokens. Check silent Resume and the reported Welcome to the Jungle/Everybody Wants to Rule the World cases; lost historical logs cannot prove a cause. |
| P05 | Validate | Compare an Android/web 505 failure using exact sources, endpoints and local/R2 cache state. | Same title does not imply identical bytes; do not assume duplicate remote caches. |
| P06 | Validate | Accept the earlier deployed latency changes, expiry-aware queue and resume behavior, and deployed server recovery for missing audio formats. The November 24 manual-selection change was reverted. | Verify on physical devices and compare same-device cache-hit, relay, cold, skip and auto-next timings. Preserve source identity, gesture playback and byte validation. |

## Account and library

Evidence: [CURRENT_STATUS.md](CURRENT_STATUS.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| A01 | Validate | Finish email/password, Google, signup/recovery/expired-link, reload persistence and sign-out acceptance. | Ordinary login is user-observed; remaining flows need PC/iPhone coverage. |
| A02 | Validate | Verify cloud likes/playlists, like/unlike after reload and Android cloud refresh. | Correct user, track metadata and retained playlist order. |
| A03 | Validate | Switch between accounts and guest during requests and queue restoration. | No prior library/search/feed/settings/queue leakage; late async results stay scoped. |
| A04 | Validate | Play likes/playlists/albums and navigate all screens/details during playback. | Selected index/order retained and a single continuing audio source. |
| A05 | Fix / Validate | Fence Android local-like and cloud mutations to their initiating account. | library_catalog_provider currently re-reads active scope/user after await; account-switch device reproduction remains pending. |
| A06 | Fix / Validate | Reset/reload Android recommendation settings on auth change and fence older responses. | recommendation_preferences_provider currently retains an auth-independent notifier; correct account owns load/save. |

## Playlist editing and Android sync

Evidence: [CURRENT_STATUS.md](CURRENT_STATUS.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| L01 | Fix | Make concurrent same-playlist edits atomic or conflict-safe. | Preflight reads alone cannot prevent delete/insert races. |
| L02 | Validate | Exercise actual sync provider integration, offline edits, partial failure and retry. | No data loss or unintended remote-only deletion; helper tests alone are insufficient. |
| L03 | Fix / Validate | Build and validate the main-tree Android delta-sync changes. | Preserve remote-only playlists and order during native sync. Same-account Android-to-web playlist visibility is confirmed by the user. |

## Hosting and backups

Evidence: [OPERATIONS.md](OPERATIONS.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| O01 | Validate | Verify stable AWS public IP association and origin/callback behavior before stop/start or resizing. | Avoid unintended hostname, bundle-origin and Supabase callback breakage. |
| O02 | Validate | Measure a smaller-host fit under playback and worker concurrency. | 4 GiB is a test candidate; approximately 2.6 GiB observed use does not establish a 2 GiB fit. |
| O03 | Decide | Replace AWS with public hosting below US$5 per month. | December 2 public checkout quoted OrangeVPS Singapore BF26-3 at US$56.88 annually for 6 GB RAM and 40 GB NVMe, with no setup fee. BF26-2 quoted US$40.88 annually for 4 GB and 30 GB. Stock is subject to confirmation and neither VPS has run Neatie yet. CloudCone Los Angeles was listed at US$44.50 annually for 4 GB and 60 GB. Oracle A1 remains a no-cost lead without a confirmed Singapore allocation. AWS was reachable over HTTPS and SSH timed out. Preserve the O04/O05 backup and restore checks before cutover. |
| O04 | Validate | Refresh off-host backup after storage/source changes and bound retention. | Fresh on-VM pre-storage-20261008 databases pass full integrity and complete-byte gzip recovery (832,868,236 compressed bytes); earlier backups/images/config remain. Latest downloaded full AWS archive still predates later fixes. On-VM copies do not protect against VM loss; old-model/whole-snapshot/backup pruning remains conditional. |
| O05 | Validate | Test isolated full restore of newer runtime plus configuration/service startup. | Fresh two-database full quick_check, all active/ready referenced cold logical hashes/parsers, four real compact/expanded record recoveries and compatible API/worker image rollback/restarts pass. Complete migration/config/cookie/auth/Caddy restoration and external Supabase/R2 coverage remain untested. |
| O06 | Decide | Determine whether September 21 onward Oracle runtime data needs recovery from the stopped disk. | AWS restored September 20 state. Preserve old data; no restart/deletion/migration is implied; ARM checks apply only to a chosen ARM move. |

## Remaining web product roadmap

Evidence: [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| W01 | Deferred | Port Charts/trending and its source/region/range/filter navigation. | Reuse existing backend; pair with G02 acceptance. |
| W02 | Deferred | Port New Releases and usable album-detail/playback navigation. | Android baseline was accepted; redo it only for a fresh reproducible defect. |
| W03 | Deferred | Expose lyrics and Behind the Lyrics with correct result/error states. | Reuse provider-bounded backend; interpretation validation remains G03. |
| W04 | Deferred | Expose recognition and assistant surfaces where appropriate. | Assistant re-audit was explicitly deferred; porting is not authorization for a broad redesign. |
| W05 | Deferred | Assess/port remaining advanced artist and library workflows. | Complete coverage/parity inventory against accepted Android behavior. |
| W06 | Deferred | Implement explicit account/cloud device handoff with ownership/conflict rules. | Local queue restoration is not cross-device continuity. |
| W07 | Deferred | Deliver installable PWA with update and cache lifecycle. | Validate iOS/browser constraints and updates. |
| W08 | Validate | Check device-local Downloads with imported or explicitly eligible audio. | Chromium verified offline reopening and local playback. Physical phone storage, eviction and playback remain open. |

## Retained Android/backend gates

Evidence: [CURRENT_STATUS.md](CURRENT_STATUS.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| G01 | Validate | Run three distinct Home promotions and replenish ready depth to two. | No duplicate-job loops or immutable rewrites; backend alone promotes; fresh album/artist details work. |
| G02 | Validate | Check Charts provider/region/range correctness, full filtered lists, meaningful NEW markers and mini-player tap. | Preserve minimum playable publication and comparable prior-rank semantics. |
| G03 | Validate / Deferred | Check Behind the Lyrics interpretation/error handling and advanced artist coverage. | Separate provider absence from failures; preserve lyric-handling constraints. |
| G04 | Recheck / Validate | Verify Android managed native build, symbols and launch performance on device. | Current Gradle uses CMake/managedJniLibs; old jniLibs-transfer instructions are incomplete; profile skipped frames before blaming backend. |
| G05 | Validate / Deferred | Test signed split-APK self-update on actual devices and verify release configuration. | ABI selection, certificate, size/hash, permission and installer handoff; check production backend variable without publishing in this pass. |

## Tests, cleanup and documentation

Evidence: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

| ID | Status | Remaining work | Completion evidence / limits |
| --- | --- | --- | --- |
| T01 | Validate | Retain corrected catalog metadata/readiness contracts in release checks. | Wrong readiness assertion corrected in both trees; canonical scoring retained, with a separate persisted-source test rejecting 50% coverage and accepting 100%. Web acceptance/normalization 30 passed; main acceptance four passed. Production thresholds unchanged; live playback and full-suite/CI acceptance remain separate. |
| T02 | Recheck | Re-run/triage the three recorded non-web Flutter failures when relevant. | personal_mix_detail_screen_test, recommendation_feed_models_test and track_menu_button_test; full-suite green was never established. |
| T03 | Recheck | Correct tests whose acceptance names overstate mocked composition or detail_ready evidence. | Retain structural tests; separately test real composition and persisted playable detail contracts. |
| T04 | Fix / Recheck | Add retained deterministic backend checks to CI/release gates. | Current inspected workflows lack pytest; Android release runs app_update_provider_test only; provider probes stay opt-in. |
| T05 | Validate / Recheck | Retain migrated cleanup contracts; assess remaining unused paths individually. | 8761a4b removes six more obsolete helpers/499 definition lines; unique Search/radio assertions target active owners. No retired-name references remain. 6c6c0bf includes storage/tool and this batch is 114 net lines smaller; cumulative source cleanup 1,749 lines/two files. 396 focused checks pass each writer mode. Main mirrors client/packaging only; tests/docs/private/runtime excluded from commits. |
| T06 | Recheck | Consolidate repeated fixtures, decouple test-module imports and split oversized Search suites by contract. | Pre-cleanup inventory: 66 web test files/25,883 lines occupy only 0.96 MiB; no exact duplicate test bodies found. Keep distinct and SQLite/restart/ownership cases. T01 is corrected; tests were preserved and a separate source-coverage case added. |
| T07 | Validate | Accept deployed lossless storage on devices; evaluate guarded retention separately. | AWS compatible readers/writers, existing-record conversion and physical shrink complete: 6,643,994,624 to 1,570,684,928 bytes (76.36% smaller). Full integrity/no missing refs, 6 cold referenced snapshots, real-record expanded recovery and compatible image restart/rollback pass. Default-off flag is enabled on AWS; frontend unchanged during storage rollout; October 8 playback/report deployment is separate. No snapshot/model/acquisition rows deleted. Off-host/full-system/device acceptance and any later lineage/retention gates remain open. |
| T08 | Fix / Validate | Queue a project-wide codebase and Git-history review, then rewrite the root README with a genuine project overview and concise setup/release guidance. Maintain the six consolidated guides and verify deployment/release documentation against actual workflow configuration. | README rewrite is deferred while the October 14 playback reports are investigated. Cover the whole project, not only recent work; keep the demo URL near the top and obtain user review before merging to main. Existing documentation consistency/configuration checks remain. |

### Cleanup plan

| Order | Work | Status and acceptance |
| --- | --- | --- |
| 1 | Regenerable local files and web packaging | **Cleared locally.** Removed 3.62 GiB in 48 generated cache directories. The debug APK checksum stayed the same. Omitting 16.65 MiB of unused web renderers passed in Chromium. Safari verification remains open before changing release packaging. |
| 2 | Dead modules and retired Popular Radio shelf (T05) | **Implemented locally.** Removed four unreferenced modules and stopped building and scheduling the retired Home shelf. Kept artwork repair, completion of old jobs, and archived feed and inventory readers. Artist and Vinyl still use their own radio paths. |
| 3 | Obsolete tests and unused Search aliases (T06) | **Implemented locally.** Removed `/search_artists`, `/search_albums`, and `/resolve_artist`, along with unused Android providers. All three former routes return 404 in the local API. Search and Radio assertions that still apply moved to the active code. The separate playback test fixtures still need review. |
| 4 | Match Android Search and artist opening to web (T05, T06) | **Verified locally.** Replaced the old local engine with the same provider-based Search used by web. Android and Chromium showed the same catalog-only top song separately from ordinary matches. On the emulator, opening the artist used the shared catalog endpoint and Back restored Search. Name-only entries resolve through `/search` when the name identifies a single artist. Flutter checks cover pagination and ambiguous artist names. Physical-device and older-client cutover checks remain open. |
| 5 | Avoid full copies on warm Search reads (T05) | **Implemented locally.** Responses copy the returned rows and metadata. The regression check verifies that editing a response cannot change the cached data and that a cursor still works after a new revision is published. Generated-inventory timings cover in-process work only. |
| 6 | Hosted storage and rollback (T07, O04, O05) | **Open.** Recheck hosted usage through read-only access, confirm a working off-host restore, and preserve release and snapshot dependencies before pruning. Exclude the unowned 275.7 MiB local SQLite directory until its purpose is known. |

See the December 2 section in [Known Issues](KNOWN_ISSUES.md) for the before/after checks and source ownership.

## Documentation and verification boundaries

Handoff is consolidated to six owning guides, with all 66 queue IDs retained. Unique implementation/test evidence is in CURRENT_STATUS, diagnostic/cleanup evidence in KNOWN_ISSUES, and rollback/backup/dated hosting research in OPERATIONS. Obsolete Oracle-live/untested-September-20-restore claims, travel/work naming and native transfer-only guidance are corrected in the current guides.

Historical test failures, cleanup candidates and provider offers remain explicitly dated and require rechecking. The October 5 supply pass ran 202 focused checks; the initial cleanup audit reproduced T01's failure, subsequently corrected with 30 passing web catalog checks and four main checks. This is not full-suite green. Current workflow configuration, device gates and ongoing guide consistency still require verification; T08 tracks that without inventing another backlog.

## Verification commands and constraints

Use the worktree owning the change. User runs flutter analyze; do not add it as an agent completion gate.
From the web worktree's app directory, use the cached SDK entry point to avoid Flutter's failing Git update:

```powershell
& C:/Users/ADMIN/flutter/bin/cache/dart-sdk/bin/dart.exe C:/Users/ADMIN/flutter/bin/cache/flutter_tools.snapshot test test/web_player_test.dart test/web_auth_test.dart test/web_library_test.dart test/catalog_api_test.dart --no-pub
& C:/Users/ADMIN/flutter/bin/cache/dart-sdk/bin/dart.exe C:/Users/ADMIN/flutter/bin/cache/flutter_tools.snapshot build web --no-pub --no-web-resources-cdn --dart-define-from-file=C:/Users/ADMIN/AppData/Local/Temp/neatie-web-public-config.json
```

The temporary config may need regeneration: ONLY public SUPABASE_URL and SUPABASE_ANON_KEY belong in a browser build, never backend .env/service-role secrets.
From web worktree root: python tools/test_web_playback.py after building; python -m pytest tools/test_web_preview.py -q. These use fixtures and do not prove live iPhone/provider behavior.
For backend changes, run focused existing search/snapshot, stream preparation, browser compatibility or related-track suites. For main-tree sync changes, run app/test/playlist_sync_delta_test.dart plus provider integration tests as added.

No commit/push/deploy is implied by a documentation-only task.
