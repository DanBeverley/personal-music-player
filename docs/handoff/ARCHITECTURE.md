# Architecture

## Current ownership for continuation

- `browser_audio.dart` schedules a faster foreground check for an iPhone Play attempt when the current source is fully buffered and has shown no progress. It counts time since Play, gives the browser a short foreground grace period, and sends the existing recovery signal once. `web_player.dart` owns position and bounded retry behavior. On mobile, it asks the existing cache-only metadata lane for the next track early and keeps byte preparation under the existing policy.
- `listening_room.dart` starts preloading when List or Sleeves is active. `web_player.dart` owns queue-page storage and shares requests between preloading and active tabs. All and Familiar are scoped to the current listening queue. Artist also depends on the current artist ID. Account and queue changes discard the saved pages. Data Saver skips preloading. Playback and browsing still request more songs when the active queue gets low.
- Catalog and Explore keep preceding detail views mounted through `BrowsePageStack`. CatalogDetail owns the artist works dialog and its scroll position in the artist’s own navigator. The web shell restores the originating tab when an album or artist is opened from Library, Now Playing or the sidebar. Saved album metadata uses account-scoped browser storage and is displayed by Library. The shared song menu still owns download and recommendation actions.
- CatalogScreen owns the last Quick Play page. The Quick Play controller uses that page when the shelf rebuilds and keeps it separate from the other Home scroll positions.

- The [November 19 candidate](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-locked-playback-covers-20261119>) adds Android browser successor preparation ahead of the track boundary. `browser_audio.dart` owns the native buffer check and elapsed startup signal. `web_player.dart` owns source selection, the bounded relay retry, and queue state.
- In the same candidate, `discovery/home_mix_artwork.py` derives visual context from a Neatie mix title, theme and recurring recording styles. The existing artwork lane owns network generation, and `ArtistArtworkCache` owns the validated R2 image and derivatives. Home response projection attaches existing cover paths independently of feed promotion.

The [November 18 release overlay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-reliability-20261118/payload>) is the source for the current queue and Community changes. The ownership below still applies to the rest of the browser/backend checkout.

- `discovery/familiar.py` ranks seeded recommendations with current-song relationships, listening counts and recency, artist diversity and the existing scoped exposure ledger. A seedless Quick Play preview reads verified history and library evidence without loading the broader inventory. The full request still uses the ordinary saved supply.
- `web_player.dart` keeps collection order, explicitly queued entries and generated recommendations distinct. Mode switches can park the original playlist tail and restore it in All. The low-queue check covers committed selection, editing and native progress. Indexed audio prefetch targets the first track after the active window.
- `search/service.py` uses the existing Search cache for a recently checked public sample. A Community open rechecks visibility, returns at most 24 tracks per page and distinguishes confirmed privacy from temporary provider failure. The browser can show the detail title and creator before the request returns.

Reconciled November 18 against the latest release payload and working source. The code paths in this section are relative to [the browser/backend checkout](<C:/Users/ADMIN/.codex/visualizations/2026/10/01/01a0f4dc-c0df-7732-8520-f417a981e160/neatie-portfolio-release>). The version and validation status are in CURRENT_STATUS.

### Recommendation flow

The local saved Rotation library uses `discovery/rotation_library.py` to build and repair playlists and to choose which cards Home shows. The candidate worker owns the bounded per-listener `home_rotation_library` record. The Home composer rechecks saved songs for playback and explicit feedback, preserves existing cards across ordinary refreshes and applies placement limits when choosing cards to offer together. Card openings from the browser record the opening songs separately in the existing exposure store. The Home lifecycle retains authority for artifact promotion.

The November 27 Rotation release allows a small, deliberate listening interest to qualify for a genre mix. The worker retains up to two seed recordings for bounded similarity lookups, then continues through the existing genre pages. Verified personal tracks get early positions. The selector applies the repeat limit to openings, reorders an overexposed track deeper in the mix and retains a short list of recently rotated-out cards so consecutive editions can use more of the saved reserve.

1. Stored meaningful listening, likes and catalog/relationship evidence form the listener profile. Cached per-recording Last.fm tags support a track's musical identity. An artist tag alone cannot establish the mood of every song.
2. `discovery/home_hypotheses.py` proposes concepts supported by repeated evidence or dated chart context. It validates the idea before selecting its tracks. Rules run first. The current deployed composer does not require a working LLM to produce a feed.
3. `discovery/enrichment.py` and the existing candidate worker retrieve missing supply within their budgets and persist canonical candidates with relationship and playback evidence. Normal feed composition consumes stored inventory.
4. In the November 20 Rotation release, verified recording tags and any required era supply the track's relationship to a listening-based theme. The shared admission policy retains identity, source and explicit feedback checks. The selector prioritizes unplayed and unseen tracks, allows up to four tracks across recent exposure, prepared editions and the Trending reserve, and excludes tracks visible in the active edition or on Trending's first page. Eight unplayed tracks can earn up to four familiar fills toward the 12-track minimum. Two tracks per artist and canonical deduplication still apply. The worker measures shortages with this same selector.
5. `home_feed/composer.py` stores the artifact and its diagnostics. The backend lifecycle owns active/ready/fallback state and promotion. The client renders accepted scope/version and can restore an offline copy.
6. Diagnostics report the decision stage, evidence, counts and reason for publication, retention, merging, rejection or deferral. Validate both individual cards and the combined snapshot. Recent listening, likes, playlists and utility navigation have deterministic ownership outside the dynamic mix composer.

The November 20 hybrid Rotation implementation in the [current browser/backend checkout](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-port>) adds pool-first groups beside profile concepts. Both use the same saved recording tags, source admission and playback proof. The strongest ready profile concept gets first pick. Other concepts compete on playable depth and can fill the three slots when their listening evidence and candidate groups differ. The worker samples older listening alongside recent and frequent tracks and targets the closest distinct profile shortages within its existing budgets.

The hybrid compose path reads existing mix cards from both active and prepared artifacts. It can retain an existing selection after revalidating its tracks, including explicit feedback and playback proof. Retained tracks are exempt from their own past exposure. New selections follow the existing overlap cap and avoid the previous selection when building a replacement. The artifact lifecycle remains responsible for promotion. See CURRENT_STATUS for rollout and acceptance.

Quick Play and Familiar reuse `discovery/familiar.py` through `POST /familiar_tracks`. Quick Play accepts up to 64 tracks. Counts of at least three recorded plays identify the replay reserve. Selection schedules those picks across four-song pages while preserving wider artists and canonical deduplication. Familiar starts with the playing song and requires a link through credited artist, stored similarity, compatible genre or seed radio. Recent plays, likes, release era and comparable popularity help order eligible tracks. The queue puts a few songs from the current artist near the front and alternates artists when alternatives exist. When stored matches fall short, Familiar can spend up to two seconds requesting that song’s YouTube Music radio and return a shorter queue if suitable tracks run out. The Artist mode follows current credited ownership and fences late responses after a switch.

### First entry and account ownership

`web_app.dart` hydrates library and history independently. `CatalogScreen._loadHomeFamiliar` coalesces an in-flight request, retains its request/account fence and compares the current known-track count before throttling an empty shelf. A transient failure gets one delayed retry while the Home surface remains eligible. Scope changes, disposal and explicit invalidation must keep late responses out of the current UI.

Quick Play, Community and Jump back in are separate utility views. They do not promote or rewrite the authoritative Home artifact. A short legacy artist shelf remains short until a new artifact carries the admitted portrait reserve, even if the new software is already deployed.

### YouTube Music Community playlists

Both reads use the existing `POST /search` route and `SearchService`.

| Request | Payload and behavior |
| --- | --- |
| List | `result_type=community_playlists` with up to three listener artist names in `anchor_artist_hints`. Return persisted/shared public cards or a warming/unavailable/empty result. |
| Open | `result_type=community_playlist` with the selected playlist ID in `query`. Reuse the playlist detail loader, recheck public visibility, normalize and deduplicate the tracks. |

The backend cache key is `provider-search-v2||community||<normalized artist>`. The existing Search snapshot store, bounded memory cache, background executor and upstream admission own the work. A six-second fetch budget covers the first community-search shelf and up to four playlist samples. Each sample uses up to 24 tracks and requires a public `PL...` identity, creator, four distinct available source IDs and two exact seed-artist credits.

Cards interleave up to three verified playlists per artist, with an eight-card response ceiling. Successful lists cache for eight hours, empty verified lists for 30 minutes and provider failures for 60 seconds. The client waits three seconds and then seven seconds for at most two warming follow-ups, observing foreground/account guards. Opening a card is an intentional provider detail read.

The November 27 Community release accepts up to eight artist inputs and the current Home edition. Each read schedules at most two new searches. An artist search requests six results and checks up to four public samples. The shelf interleaves cached results with creator and sample-overlap limits. The browser retains visible positions during warming and lets a new Home edition reorder the selection. The playlist detail path still checks visibility before using its saved first page.

These checks establish sampled recording availability and relationship evidence. They do not guarantee that every recording in a large playlist is playable or musically coherent. Check real-user relevance before claiming this target accepted.

The earlier Neatie/Supabase opt-in shelf was a misunderstanding of the user's request. Current Home no longer calls those RPCs and Library no longer shows the sharing action. The additive SQL remains deployed and unused by this UI. Any future schema retirement needs a separate dependency review.

### Browser playback and artwork

`WebPlayer` and `BrowserAudio` own one listening session. `api/playback_window.py` builds a bounded MP4 index over existing compatible cached AAC sources. The native media clock crosses logical track boundaries on one resource. Renewal, cold/incompatible tracks, Repeat One, Pause, queue edits and Media Session metadata keep their current fences and single-track behavior.

Search and artist heroes use artwork. In the November 24 web candidate, the decorative video renderer and manifest are removed. Now Playing owns vertical scrolling through the hero, Sleeves and the current artist section. List, Find, Lyrics and Behind the lyrics retain their bounded panels.

## Earlier contracts and implementation history

The older material below is retained for module/recovery detail. Use this current section when an old release description conflicts with current behavior.

## October 9 deployed resume and Home delivery

Native remote Play reaches the persistent HTML audio element before UI reconciliation and storage. Optional Audio Session activation and canplay can recover retained intent while hidden if the browser runs their callbacks. Permission rejection, explicit Pause, source/account fences and bounded recovery prevent automatic loops. Lack of progress is not source invalidity: reload a healthy same-session resource once before one fresh-session recovery; restore the saved position after metadata. MediaSession playing still requires actual advancing audio. No browser keepalive or hidden timer workaround was added.

Home reads persisted active rows without waiting for cloud library hydration. Library's three account-scoped reads overlap and publish only after all succeed. The canonical /recommend route passes FastAPI BackgroundTasks through the existing service; active-feed successor decode/replenishment runs after delivery, coalesced while running per scope and using current reconciled state. Missing active supply and explicit preparation remain synchronous; promotions/exposures are retained. Post-response work is recoverable on subsequent requests/existing jobs, not a newly durable job system. Welcome listens for Flutter's post-paint Home/error signal rather than first frame, with 12-second unavailable escape, authentication/navigation release and reduced-motion-aware fades.

## October 9 deployed shared latency changes

The owning web backend reuses one HomeRepositorySet per process/store path, including one-time schema/recovery setup. Listening play/complete/replay stores the event and a `reconcile_interaction` job in one SQLite transaction. A dedicated lane in the existing durable Home queue applies attribution/feedback and schedules candidate work, with existing leases/backoff/restart recovery. Candidate singleton coalescing cannot cancel this job type. Event identity fences retries; feedback carries an internal event token and logical timestamp so old playback cannot undo a newer hide. Explicit non-listening feedback remains synchronous. `NEATIE_ASYNC_LISTENING_FEEDBACK=false` opts new events back into synchronous follow-up; retained jobs still require compatible readers.

Mutable candidate and radio updates decode/merge/encode before BEGIN IMMEDIATE, then compare stored payload text at commit. Candidate conflicts return false; radio conflicts recompute at most three times. Inventory format, hashes, admission, expanded recovery and album-detail atomicity are preserved. PostgreSQL get_connection uses psycopg_pool with four checked connections/16 waiters and transaction commit/rollback on context exit; an unavailable pool dependency retains direct connections. Request logging is a bounded best-effort 256-entry daemon queue, prioritizing failed/slow diagnostics and exposing queued/written/dropped/failed/pending counters; it is not the durable listening-event owner.

Browser transport still has two capture slots. Selected/upcoming work outranks speculative background work; upcoming captures can run together. Only unpublished captures without readers may be preempted. Their partial bytes are discarded before restarting the same Job, with publication blocked during that handoff. Once a URL/bytes is published the representation stays pinned; browser context closes before capacity is released. Published work can still occupy both slots. Range, complete decode/coverage and no-splicing contracts are unchanged.

MusicApi owns POST and catalog GET timing/fencing. Diagnostics redact detail IDs, distinguish full feed/background preparation/status/row work and report fixed failure/cache categories. Real player/remote incidents outrank speculative failures within the existing size limits. These changes are locally verified; CURRENT_STATUS separates them from the serving release.

October 3 clarification: history response construction recovers exact persisted catalog/entity-source metadata; bounded provider repair runs in background. Playback evidence is retained independently from display readiness. Shared Home admission requires usable title/artist even for trusted history, and bundle schema v2 invalidates older placeholder-containing bundles for recomposition. Personal mix slices are multi-card ranked reservoirs; diversity is enforced within each card, with unique visible recording sets and bounded deep overlap. Search revision timeouts acknowledge `not_modified` without replacement surfaces; only actual revisions replace client results. See [deployment and verification](CURRENT_STATUS.md).

Last reconciled: 2026-10-09. Current ownership/contracts are retained here; diagnostic deviations belong in KNOWN_ISSUES and remaining work in NEXT_STEPS.

October 8 playback latency points 4–5 (123c126/015440d): R2StreamCache owns coalesced HEAD and conditional range reads, with a 32 KiB initial read then 128 KiB. Existing stream_chunk_cache/inflight owns both upstream and R2 prefixes; object key/ETag/length/type bind cached prefixes and continuations to one representation. It is bounded to 128 entries/32 MiB; no second cache/database/artifact state was introduced. Cached playback_session entries pin metadata for 20 minutes; expiry/object loss requires a fresh resource (410), never provider bytes appended to an old one. A fresh cache miss may fall through only before bytes. Unscoped source reuse requires 90-second lease headroom. Foreground cold resolution races once; immediate primary failure starts compatibility, known blocked sources bypass futile primary work, and both-source failure does not repeat the fallback.

Browser capture may use the initial page response or matching active-player response. It must match video, actual audio codec/format and valid unambiguous index/total; unknown lengths still require completion. Existing two capture slots, reserved foreground priority, capture identity and full remux/decode/coverage admission remain. WebPlayer keeps scope-fenced preparation expiry, refreshes visible next-two work at 60-second headroom and caps loaded-resource reuse at 20 minutes or the earlier preparation lease. Foreground/native progression refreshes do not reload healthy audio. Expired paused resume calls play on a new session within the gesture and restores position. Optional browser lifecycle/session features cannot gate basic audio. Compact diagnostics retain the latest startup/next-gap metrics independently of rotated event history. Device/provider timing and background acceptance remain open.

October 5 supply integrity: background album verification rechecks retained source proofs without acquisition, preserves the original canonical denominator and counts distinct physical songs. A canonical key-level verification cache cannot authorize differing editions/credits: each occurrence is rematched before projection. Candidate semantic revisions include ordered album track/source details; clocks/cursors alone are not revisions. Radio's existing catalog/reservoir owner reprojects cached/retained tracks from current matching proofs, including legacy physical aliases, before merging/publishing; newer corrections may replace longer stale lists. Discovery acquisition uses the reserve deficit, targeting 18 unfamiliar cards for an active rotation plus two successors. The frontier uses the publication contract's artist aliases and remains intact until the planner filters exhausted requests, then applies its four-seed bound. The six-per-visible target, 36-card storage ceiling, four-request/24-verification batch limits and independent publication contracts remain.

Radio allocation reserves two validated disjoint mixes first, then budgets the six discovery slots and familiar artist slots independently. Valid familiar fallbacks precede extra discoveries, preventing one row from consuming the unfamiliar reserve intended for its successors. Three persisted-profile simulations pass; actual backend promotions remain a separate acceptance gate.

Historical October 5 storage audit, superseded by the completed codec below: immutable Home snapshots serialized full inventories, including acquisition ledger/results; the mutable feature-store inventory also retains those payloads. Some items serialize both tracks and canonical_tracks, radio payloads repeat selected cards within the reservoir, and radio diagnostics can retain megabytes. A future shrink must use the existing owners/serializers and preserve complete persisted details, original coverage denominators, relationship/source proofs, scope/version, exposure and restart recovery. Keep required active/ready/fallback/job dependencies; expiry alone is not authorization to delete. No serializer/retention change was made by the audit.

## Lossless inventory storage and ownership cleanup

The owning web backend uses storage/inventory_codec.py only at immutable Home snapshot and mutable candidate/radio feature-store boundaries. NEATIE_COMPACT_INVENTORY_WRITES is opt-in/default false and enabled on AWS after reader-first rollout. API/composer/worker consume expanded logical objects; session caches and album catalog/details stay expanded. Repository put hashes the original envelope before encoding; _from_row expands before readers. Candidate persistent read/CAS and radio load/exposure/expansion merges decode; all writers share this codec. Corrupt compact state aborts updates instead of replacing it with empty inventory.

v1 is canonical JSON compressed with zlib level 1/base64 and kind/length/SHA-256. v2 additionally removes only exact duplicate album track lists and replaces fully matching selected radio cards with ordered reservoir indices inside the compressed body. Strict equality preserves boolean/integer, float representation, edition and proof differences. Readers restore complete fields and independent mutable lists/cards, including repeated selections. Both stored and complete logical byte lengths/checksums are validated; expansion is bounded before copying. Legacy raw, literal marker collisions and v1 remain supported.

Encoding streams JSON; only 16 KiB–64 MiB bodies saving at least ten percent including envelope/base64 are wrapped. Other bodies remain literal. Snapshot IDs, scope/profile, generation/expiry clocks, logical and semantic hashes, source proofs, artwork, denominator/detail payloads, exposure and acquisition recovery remain unchanged. Maintenance changes only payload_json with a compare-and-set against its original text, validates full roundtrip/hash first, and supports expanded legacy recovery. Existing rows were converted and SQLite physically shrunk; CURRENT_STATUS records exact evidence. There is no new recommendation subsystem or artifact quality state.

Six obsolete Search-memory/radio helpers are retired; useful assertions target current catalog memory/source verification and persisted radio expansion. Earlier unused canonical resolver, intent-delta/profile/backfill roots and domain/candidate_expansion remain retired. Active source/candidate/ranker, durable events/preferences, profile hydration, inventory intent_version and acquisition cursor/results/backoff owners remain. Shared SearchPageNotifier still owns client page state; native FFI/local playback and just_audio streaming retain different roles.

Model serving owns recommendation_models/global, while version records own reporting/recovery; equal signatures do not prove equal bodies. Whole snapshot, old-model body, acquisition and backup pruning still require reference/recovery proof and are not part of this conversion. Main's older backend/local historical database is not silently migrated; use compatible backend images before opening new compact runtime archives. 396 checks pass in each writer mode, with hosted restart/compatible rollback and actual-record expanded recovery; device and full system restoration remain separate.

## Current System Shape

```text
Flutter Android client + separate Flutter web client
        |
        | HTTP / JSON
        v
FastAPI Python proxy
        |
        +-- canonical Search
        +-- Home repository API and promotion
        +-- playback/source/stream endpoints
        +-- Charts, New Releases, Lyrics, Assistant, Recognition
        |
        +----------------------+
                               |
                               v
                  Recommendation worker process
                    +-- candidate acquisition
                    +-- Popular Radio acquisition
                    +-- artist artwork repair
                    +-- immutable feed composition

Durable state: SQLite runtime repositories, optional Supabase/Postgres sync
Durable objects: Cloudflare R2 stream/artwork cache when configured
Providers: YTMusic/YouTube, Last.fm, ListenBrainz, MusicBrainz, optional Audius
```

`start_dev.ps1` starts three visible responsibilities:

1. Recommendation worker — owns slow acquisition, verification, artwork repair, and feed composition. Most `[EBB:acquisition]`, `[EBB:source-registry]`, and `[EBB:home-worker]` logs belong here.
2. Python proxy/FastAPI (“A-terminal”) — owns HTTP request handling and therefore now mostly shows requests and endpoint logs.
3. Flutter terminal — owns application/device logs.

Background work moved out of the API process deliberately. It prevents slow provider operations from blocking `/recommend` responses and makes jobs durable across request boundaries. It is not evidence that the backend stopped working.

For the Android emulator, the host backend is normally `http://10.0.2.2:8000`. `127.0.0.1` inside Android points to the emulator, not Windows.

## Android Client

### Application Structure

- Main working tree: `app/lib/main.dart` owns Android bootstrap. In the web worktree it conditionally selects `main_android.dart` or `web/web_app.dart`.
- `app/lib/main_shell.dart` — authenticated navigation shell and global mini-player placement.
- `app/lib/main_home.dart` — Home and Search entry points, refresh, row paging, Charts and New Releases navigation.
- `app/lib/main_details.dart` — album, artist, mix, radio, and collection detail routing.
- `app/lib/main_player.dart` — full player.
- `app/lib/main_library.dart` — library surfaces.

### Important State and Runtime Modules

- `logic/audio_provider.dart` — central playback-facing state and shared exports.
- `logic/audio_provider_recommendation.dart` — launch/refresh/queue-status Home requests and backend diagnostics.
- `logic/home_feed_cache.dart` — scoped offline/crash recovery for an accepted backend artifact.
- `logic/audio_provider_queue.dart` — queue/session ownership and related-song replenishment.
- `logic/audio_queue_runtime.dart` — identity-based queue lookup and stall recovery decisions.
- `logic/audio_stream_runtime.dart` — stream resolution/preparation and cache/source selection.
- `logic/playback_models.dart` — canonical and playable source payloads.
- `logic/details_provider.dart` — details, lyrics, and Behind the Lyrics requests.
- `logic/search_provider.dart` and `logic/search_payload_runtime.dart` — canonical backend Search state/decoding.
- `logic/charts_provider.dart` — chart filters, snapshots, preparation, and results.
- `logic/new_releases_provider.dart` — New Releases state.
- `logic/history_manager.dart` — local history plus backend synchronization.
- `logic/track_metadata.dart` — shared canonical/display metadata helpers.

Flutter does not decide Home quality or independently promote a feed. It may validate account scope/version and retain the last valid artifact for offline recovery. The backend is the sole authority for active/ready promotion.


## Web Client and Shared Backend

Android and web are separate clients sharing backend contracts and cloud accounts. This is not a wholesale Android UI port. Backend improvements benefit both only after both use the same deployed version and endpoint; client-specific playback behavior remains separate.

In the web worktree, `app/lib/main.dart` conditionally imports the platform entry point. Web modules under `app/lib/web/` own:

| Module | Responsibility |
| --- | --- |
| `browser_audio.dart` | HTML audio, browser media events, Media Session controls and session storage |
| `web_player.dart` | Selected/loaded source ownership, queue, preparation, reconciliation and diagnostics |
| `playback_diagnostics.dart` | Bounded, redacted, account-scoped failure snapshots and portable report formatting |
| `music_api.dart` | Shared HTTP transport, authentication and account scope |
| `web_auth.dart` | Browser Supabase session, email/Google login and recovery |
| `web_library.dart` | Account-scoped cloud likes and playlists; gated targeted playlist writes |
| `catalog_api.dart` | Canonical search, recommendation and detail contracts |
| `catalog_screen.dart` | Search and Home, authoritative revision replacement, bounded polling and separate paged inventory |
| `catalog_detail.dart` | Artist and album detail views |
| `home_widgets.dart` | Web-only Home cover/hero, circular artists, collection collages and track-strip presentation; no acquisition or readiness decisions |
| `account_screen.dart`, `library_screen.dart`, `web_app.dart` | Responsive account/library/navigation surfaces |

Browser playback reuses an already prepared source. Gesture-sensitive playback, media-button actions, foreground return and UI/queue reconciliation must agree on the same track, operation and audio element. Stored position/duration restore is local and account-scoped; it is not cloud device handoff.

WebPlayer remains the single preparation owner. Search is sequential/spare-capacity; next two queue startup buffers run independently with at most two queue preparations in flight. Same-track work coalesces within account scope, old callbacks are fenced and failures have a 30-second cooldown. Full caching is one separate background request after useful startup buffers are prepared; it cannot hold the queue pump. Explicit Play still reaches one HTML audio element within the gesture; provider capacity/foreground priority remains bounded.

October 8 exact-resource prefix reuse hashes resource URL/headers/MIME/transport; capture identity is required for browser audio, while background/priority query changes preserve it. Legacy/unbound/different-resource prefixes are ignored. Matching pinned prefixes yield before opening the same-resource continuation, with range/length/type/ETag guards and unchanged full capture validation. R2 prefix tuning and cold-provider/readiness/expiry work remain pending; bounded reports expose native startup, natural-next gap and preparation evidence.

The Oracle browser-audio adapter is an optional compatibility layer, not a replacement source system. Bounded byte requests/retries preserve source identity. Capture completion follows expected-byte validation and pending writes, rather than waiting for playback to end; media validation precedes durable cache admission. Upstream cold preparation can still be slow.

Failure diagnostics retain source/session identity and useful failure history. Compact backend summaries distinguish queue wait, preparation and transfer. These mechanisms improve evidence and recovery; they do not establish that every reported iPhone failure is fixed.

October 8 deployed playback correction (2026-10-08-playback-reports): BrowserAudio owns native progress phases; WebPlayer owns playback intent and bounded resource renewal. UI/Media Session publish playing only after non-seeking time advances with usable media and no native interruption. A foreground stalled resume may reload one fresh session and restore its position; it never splices new bytes into the old resource. Explicit Pause, denied permission, account changes and stale operations prevent automatic recovery. Hidden observation deadlines are suspended and restarted on foreground; browser termination cannot be recovered by timers. Diagnostics retain four incidents/24 events each, export at most 32 KiB and keep at most 64 KiB locally, with guarded native file share and download/summary alternatives. Optional Audio Session/Media Session/share features cannot gate basic HTML audio. CURRENT_STATUS identifies deployment and remaining physical-device limits.

Supabase remains the account/library authority. Existing likes/playlists can be loaded and played. Playlist mutation support is implemented but disabled by default (`WEB_PLAYLIST_WRITES=false`) pending Android sync rollout and concurrent-edit validation. Google/email are enabled; GitHub remains hidden unless explicitly configured. See the acceptance gates in [NEXT_STEPS.md](NEXT_STEPS.md).

The outer Caddy handles HTTPS and routes to the API/static preview gateway. The web gateway exposes the existing search/playback/catalog/recommendation contracts. Installability, offline downloads and explicit cross-device handoff remain future work.

## Home Feed Architecture

October 4 deployed H10–H14 presentation: the web shell forwards visibility/tab activity to Home. A return checks existing queue status without long polling, at most once per 30 seconds and with in-flight coalescing; populated rows/scroll stay stable until explicit refresh. Empty Home can recover the ordinary backend artifact. Backend diagnostic lanes remain the sole lane contents; the client does not infer lanes from titles or refetch providers. The album hero combines persisted qualified album rows, respects reduced motion/inactive Home and only plays supplied embedded previews within the gesture; otherwise it opens persisted detail. Home likes consume the existing scoped library. Track options and collection details use existing player/catalog callbacks; playlist writes remain gated. CURRENT_STATUS owns the serving build; device acceptance is pending.

October 5 visual layer: `app/lib/web/design_system.dart` owns the web palette, typography and themes, with locally bundled Manrope/DM Serif Display and OFL licenses. `home_widgets.dart` owns the daily pick, album spotlight and artist/card/track presentation; `editorial_placeholder.dart` keeps missing covers explicit after exact alternatives fail. `web_app.dart` opens Home and selects a sidebar or bottom navigation at 850px. `playback_dock.dart` consumes the existing WebPlayer/BrowserAudio: the desktop dock and phone modal control one audio element. Seek, repeat, queue, likes, loading and interruption messages retain their callbacks. Hover/carousel motion respects reduced-motion settings. Account, library and details retain data/write gates. This layer does not acquire provider data, admit inventory, promote feeds or change source verification.

October 5 refinement retains each scoped page inside IndexedStack. PageEntrance animates tab entry without remounting CatalogScreen or playback and disables tickers on hidden pages. NeatieLoading is a shared equalizer with a live-region label and static reduced-motion state. Images fade when their actual network frame arrives; existing exact-artwork alternatives and failure behavior are preserved. Home paging arrows invoke the existing moreHome path; Search paging buttons retain more(type). Ready successors use a dot on Refresh rather than a second promotion control. The album hero appends a duplicate first card and jumps to physical page zero only after the forward swipe settles, so logical selection/open/play remain aligned during the loop. Browser icons/manifest are branding metadata; W07 update/cache/install acceptance remains separate.

The old `discovery/feed_state.py` and `discovery/service.py` lifecycle has been removed. Current Home ownership lives under `auralis_backend/home_feed/`.

### Package Responsibilities

| Module | Responsibility |
| --- | --- |
| `contracts.py` | Immutable row, radio, snapshot, state, artifact, bundle, and job contracts |
| `repositories.py` | Durable SQLite repositories, schema, immutable writes, leases, compare-and-swap state |
| `candidate_supply.py` | Builds/merges the account candidate snapshot from persisted inventory and bounded acquisition |
| `radio_supply.py` | Sole radio acquisition/composition owner plus independent artist-artwork repair |
| `composer.py` | Pure snapshot-to-artifact composition and durable artifact/state commit |
| `worker.py` | Claims durable jobs, renews leases, runs isolated worker lanes, retries only useful work |
| `scheduler.py` | Idempotent/coalesced candidate, radio, artwork, and compose scheduling |
| `api.py` | Serves/promotes active and ready artifacts, row pages, queue status, and replenishment requests |
| `bundles.py` | Immutable row/detail bundle support |

### Durable Supply Flow

```text
account history/library/search/feedback
        -> stable account Home supply profile
        -> provider-neutral acquisition plan
        -> YTMusic / Last.fm / ListenBrainz / optional MusicBrainz calls
        -> canonical merge and semantic deduplication
        -> playable-source verification
        -> retained verified candidate inventory
        -> immutable candidate snapshot
```

The supply profile is stable per account. Launch tokens, request seeds, and temporary history fingerprints influence ranking but do not create competing candidate stores.

MusicBrainz provides canonical artist/release/recording evidence. It does not provide audio and is not a Home readiness dependency. YTMusic, Last.fm, and ListenBrainz can still contribute useful supply when MusicBrainz is unavailable. Successful results are persisted before another provider's retry.

### Fresh Versus Usable

- Candidate snapshot TTL: 8 hours.
- Radio snapshot TTL: 8 hours.
- Ready artifact TTL: 8 hours.
- Active artifact freshness: 24 hours.
- Accepted stale-active display fallback: at most 3 days.
- Discovery exposure cooldown: 24 hours.

`fresh` answers whether a replacement should be scheduled. `usable` answers whether verified stored data can still safely build or display something while refresh runs. Expiry must never delete or invalidate all useful verified candidates merely because eight hours passed.

### Background Jobs and Progress

There are four durable job types:

- `refresh_candidates`;
- `refresh_radio`;
- `repair_artwork`;
- `compose_feed`.

Jobs use leases, idempotent generation keys, coalescing, retry/backoff, and compare-and-swap state. Provider acquisition may be slow, but it is isolated from local composition/artwork lanes. Progress means useful persisted supply, verified artwork, or a published artifact—not merely scheduling the same request.

The composer consumes only persisted snapshots. It does not call MusicBrainz or YTMusic directly. It uses allocation epochs, content fingerprints, exposure history, and supply watermarks to prevent duplicate workers from repeatedly publishing the same rotation.

### Feed Lifecycle

```text
candidate snapshot + optional complete radio snapshot
        -> pure row composition
        -> row and artifact contracts
        -> immutable artifact/bundles
        -> compare-and-swap commit
        -> active artifact + two ready successors
```

- Queue target depth is 2.
- Launch serves active immediately and may promote one ready artifact once per launch token.
- Pull-to-refresh promotes one ready artifact immediately when available.
- Promotion schedules successor replenishment.
- If no successor exists, active remains visible while work runs.
- A stale accepted active artifact may remain visible during recovery but is not counted as ready and cannot be promoted again.
- Incomplete artifacts never replace active.
- Initial publication waits for complete core supply. Once an accepted active feed exists, an incomplete independent radio replacement must not block improvements in other rows.
- The abandoned progressive/partial-row experiment is not the current architecture; it was reverted because it produced missing rows and empty states.

### Home Row Contracts

| Row | Requirement | Minimum | Target | Maximum | Reuse window |
| --- | --- | ---: | ---: | ---: | ---: |
| Today’s Pick | Core | 6 | 6 | 8 | None |
| Featured Albums | Independent | 4 | 8 | 10 | 24 h |
| Last Played | Earned | 8 | 8 | 16 | Evidence-owned |
| Frequently Listened | Earned | 8 | 8 | 16 | Evidence-owned |
| Made For You | Core | 5 | 8 | 12 | None |
| Because You Played | Earned | 12 | 12 | 48 | Evidence-owned |
| Popular Radio | Independent | 10 | 12 | 15 | 8 h |
| Recommended Albums | Independent | 4 | 12 | 48 | 24 h |
| Recommended Artists | Core | 10 | 10 | 48 | None |
| Quiet Picks | Core | 20 | 20 | 200 | None |

Earned rows appear only when the user has sufficient evidence. Independent rows cannot be fabricated or thinned below their own contract merely to show a title.

### Popular Radio

Popular Radio is not allocated as a normal track row.

```text
fresh/usable candidate snapshot
        -> related, exploratory, and familiar artist seeds
        -> radio-only multi-provider acquisition
        -> canonical playable artist catalogs
        -> independent artist artwork jobs
        -> immutable radio snapshot
        -> Home composer reference
```

Publication contract:

- 10–15 cards, target 12;
- at least 8 playable tracks per card, target 12;
- at least 3 non-mix discovery artist cards;
- at least 2 verified multi-artist mixes;
- at least 3 artist identities new relative to the previous rotation;
- artist cards require canonical identity and persisted `/artist_artwork/` artwork;
- mix cards require at least two distinct source artists and two verified artwork sources.

Artwork absence schedules artwork work and allows acquisition to advance to another seed. The radio worker is the sole owner of radio acquisition. The feed composer only consumes a persisted complete radio snapshot.

October 4 deployed H05–H08 corrections: radio acquisition projects identity-owned artist credits through shared admission; the compact index rematches every stored verified physical source against title/artist/version before joining playback. Readiness and publication share the non-mix discovery/depth contract. Artist thumbnail paths must match identity tokens; mix images must be distinct and belong to credited source identities. Novelty counts actual artists rather than synthetic mix IDs. Album planning applies its 16-artist bound after exhausted-provider filtering, rotates supported seeds and preserves zero cursor wrap and aggregate seed progress in the persisted ledger. Provider and source-verification failures remain distinct existing stages. Existing immutable artifacts are retained; fresh provider enrichment/complete supply remains an acceptance gate.

## Canonical Search

The December 2 cleanup in `develop` replaces the earlier retrieval engine with the provider-inventory Search path already used on web. Android and web use `POST /search` for songs, artists, and albums. An artist match uses `GET /artist/{id}` for catalog top songs and releases. Saved Android artist names without a trusted ID resolve through Search and open only when a single exact provider artist matches. The earlier Search implementation notes below describe historical checkpoints.

There is one production `/search` implementation in `auralis_backend/search/service.py`.

```text
normalized query
        -> local/direct retrieval and provider candidates
        -> entity-type classification
        -> type-gated canonical evidence
        -> accepted canonical target bundle
        -> artist/release/catalog expansion
        -> playable and detail validation
        -> persisted semantic snapshot
        -> progressive/paged Flutter surfaces
```

Important invariants:

- query text is evidence, not an identity assigned to every result;
- type classification precedes consumption of type-specific canonical evidence;
- the accepted target owns artist/release identity for dependent surfaces;
- canonical identity is not proof of playability;
- source IDs and canonical recording IDs remain separate;
- revisions advance only for visible semantic change;
- a newer semantic revision replaces its ranked first page and can retract invalid rows or clear null targets; separately loaded pages survive, and same-revision timeout acknowledgements preserve visible results;
- Flutter cannot invent a top result or substitute the first track when the backend has no accepted target;
- artwork is considered publishable only after persistent verification, not because a proxy token exists.

Search remains one canonical pipeline. The web branch adds confidence-based correction, original-query opt-out, stricter query-to-artist admission, alias learning/invalidation, and cached-target revalidation. Preserve uncertain valid names; do not create a separate web search engine.

## Playback and Related Tracks

```text
canonical requested track
        -> persisted source identities and alternates
        -> version/artist/title/duration compatibility ranking
        -> local prepared prefix or local cache
        -> Cloudflare R2 stream object
        -> live verified YouTube/Audius resolution
        -> Android just_audio queue / browser HTML audio element
```

YouTube Data and YTMusic metadata do not themselves prove stream playability. yt-dlp resolves the actual audio stream. YouTube may reject a source because of bot, age, region, privacy, deletion, format, signature, or token behavior; the registry must mark the failing source and try an eligible alternate.

For canonical studio tracks, source ranking rejects or heavily penalizes live, remix, cover, karaoke, tribute, instrumental, backing-track, sped/slowed, and similar version conflicts unless that version was explicitly requested. Artist/title/duration and release evidence must still align.

The Flutter queue uses logical track identity rather than assuming the audio engine index is always synchronized. Search playback creates a discovery playlist, `/related_tracks` pages recommendations, and near-end queue state triggers bounded replenishment. A temporary provider failure is retryable and must not become a permanent “No more related songs” state.

Stall recovery distinguishes a true unchanged playback position from normal buffering. It allows one bounded soft seek or source refresh rather than an endless loop.

Android release Gradle uses CMake and the `managedJniLibs` source set. Older ignored `app/android/app/src/main/jniLibs/` files may still exist in transferred archives, but copying them alone does not establish current release/native parity. Verify compiled ABI libraries and Dart FFI symbols on device; a mismatch can select the safe Flutter path.

## Charts and Trending

`auralis_backend/charts/service.py` owns persistent chart snapshots.

| Provider | Scope used by this product | Notes |
| --- | --- | --- |
| ListenBrainz | Sitewide and longer-range charts | Not falsely labeled regional |
| Last.fm | Current global/regional charts | Artwork may require independent enrichment |
| YTMusic | Global/regional chart playlists | Does not require YouTube Data API for enumeration |

Provider collection and playable verification are parallelized within bounded limits. Publication requires at least 10 playable entries. All Sources balances providers; source filters show that provider's available ranked list. Snapshots store prior rank so `is_new_entry` means absent from the prior comparable chart, not simply first seen by the UI.

Demand for recently selected country/range pairs is persisted and warmed in the background. The system should not preload every country indefinitely.

## New Releases

`auralis_backend/releases/service.py` and the Flutter New Releases screen replace the former Search redirect.

- YTMusic and ListenBrainz supply releases;
- refresh starts with a 45-day window and can extend to the configured 90-day release window;
- results are canonicalized, deduplicated, artwork/detail checked, persisted, and refreshed in the background;
- a visible release should open to a usable album detail and playable track backing.

## Lyrics and Behind the Lyrics

`auralis_backend/lyrics/service.py` uses:

1. YouTube Music lyrics for a resolved video/source;
2. LRCLIB exact and searched matches using normalized artist/title/album/duration evidence.

It distinguishes found, instrumental, provider failure, and not-found states and supports synchronized or plain text. Behind the Lyrics is a separate AI interpretation endpoint and still needs its own reliability/device gate. Long copyrighted lyric text must not be logged or unnecessarily persisted in interpretation records.

## Artwork Domains

- Track artwork belongs to a verified playable source or authoritative release.
- Album artwork belongs to an authoritative release identity and must be persisted before card admission.
- Artist artwork belongs to canonical artist identity and is served through `/artist_artwork/{token}`.
- `/entity_artwork/{token}` is transport for verified album/entity bytes, not proof that the object exists.
- Mixed radio artwork contains distinct verified artist sources.

Never use arbitrary track/album art as an artist portrait merely to remove a placeholder.

## Persistence and Deployment

| Data | Normal location | In Git? |
| --- | --- | --- |
| Source and tests | Repository | Yes |
| Provider/secrets configuration | Root `.env` locally or protected deployment env | No |
| Home/Search/source runtime | `runtime/` SQLite state | No |
| Assistant memory | `runtime/assistant_memory.sqlite` | No |
| Stream/artwork bytes | R2 or local cache | No |
| Android native libraries | CMake output / `managedJniLibs`; legacy ignored `jniLibs` may exist | Generated/local |
| Flutter/Python build caches | Local tool directories | No |

AWS currently runs Caddy → FastAPI + recommendation worker, a separate static web gateway, token provider and the optional browser-audio compatibility service in Docker. The adapter originated for Oracle but remains a transport option on AWS. Runtime/download directories and Caddy volumes persist separately from releases. See [OPERATIONS.md](OPERATIONS.md) for current host, paths, backups and rollback. The preview is independent of the PC.

## Architecture Guardrails

- One Home lifecycle: `home_feed`, not the deleted discovery feed service.
- One canonical Search path.
- One playback/source registry and stream path.
- Backend alone promotes Home artifacts.
- Customer requests consume persisted supply; broad provider work runs in the worker.
- Popular Radio remains independent from regular allocation.
- Canonical identity is never treated as proof of playability, detail readiness, or artwork bytes.
- Provider failures are isolated; successful persisted work survives.
- Fix root ownership/state errors; do not add success-looking fallback states.
- Replaced systems are deleted, not retained as parallel safety layers.
- No hardcoded artist/title/language blocklists as product logic.
