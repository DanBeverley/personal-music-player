# Project Overview

## Working orientation for the next conversation

Reconciled November 18. Start with [CURRENT_STATUS](CURRENT_STATUS.md), then [NEXT_STEPS](NEXT_STEPS.md), ARCHITECTURE, KNOWN_ISSUES and this overview. Read OPERATIONS for any production or recovery task. These guides retain chronological evidence below their current continuation sections.

The user's goal is a light music application with reliable mobile playback and a Home feed that balances familiar listening, coherent discovery and useful context. Quality, fitting titles and distinct collections take priority over filling every row. The user prefers quiet, compact artwork-led UI, a desktop-first layout with usable phone navigation, and plain explanations of the defect, fix and verification.

The latest web release is `2026-11-30-foreground-resume`. A stalled buffered iPhone resume can recover sooner when the page returns, and mobile checks whether the next track is cached earlier. The preceding web release preloads queue modes and uses static artwork in Artist Profile and Now Playing. The target implementation in NEXT_STEPS is the agreed tracker. [Latest web release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-foreground-resume-20261130-web>)

### Choose the correct source

| Location | Observed state and purpose |
| --- | --- |
| [Main checkout](<C:/Users/ADMIN/Documents/GitHub/personal-music-player>) | `develop`, HEAD `57c2db7`. Native Android work and preserved playlist delta-sync changes. Its current handoff entry sections are updated here. |
| [Browser/backend checkout](<C:/Users/ADMIN/.codex/visualizations/2026/10/01/01a0f4dc-c0df-7732-8520-f417a981e160/neatie-portfolio-release>) | `codex/neatie-first-home`, HEAD `5dcc00c`, with dirty/untracked later application work. Use this source for current web/backend fixes and its detailed chronological handoff. |
| `C:/Users/ADMIN/Documents/GitHub/personal-music-player-web` | Git still reports a registered path, but its handoff package is absent at this check. It is no longer a usable documentation destination. |
| [Current web release source](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-foreground-resume-source>) | Exact deployed source for faster foreground recovery, the queue-mode cache and static player and artist artwork. Use as the baseline when layering the local browser and ranking follow-ups. |
| [November 19 candidate](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-locked-playback-covers-20261119>) | Isolated Android web handoff and Workers AI cover implementation based on the November 18 release. |
| Sibling release/validation directories | `home-library-motion-release-20261117`, `home-variety-release-20261117`, `home-hypothesis-release-20261117`, `home-quality-validation` and `home-library-motion-check` retain earlier layers, benchmarks and browser proofs. |

The release checkout has its own Git metadata. Its branch and the main checkout have separate histories. Deployments layer reviewed source patches and are not fully described by a single current HEAD. Recheck status and compare the manifest before committing or merging. Preserve the separate native changes and private runtime. A directory name under `.codex` does not establish whether a checkout is redundant.

The six current entry sections give agents a starting point. Detailed newer browser/backend history remains in the release checkout; main retains its older native and release history. Future handoffs should keep the current entry sections and target table consistent.

### Operating boundaries

Current work in this pass is documentation only. Any future application changes, deployment, database mutation or merge follow the user's requested scope. Aggregate non-sensitive audits are authorized; private account/history/heap inspection requires its existing consent. Use `apply_patch`, run focused checks for changed behavior, and leave `flutter analyze` to the user under the project rule.

Supabase owns accounts and saved libraries. SQLite owns local recommendation inventory, feed lifecycle and Search snapshots. R2 holds cached audio/artwork. YTMusic supplies community playlists and provider metadata; Last.fm supplies per-recording tags and related evidence; MusicBrainz supports identity. The browser and native Android clients share backend services and some metadata helpers while retaining their platform-specific player and persistence ownership.

## Retained product description and source map

October 9 points 1–5 are deployed as `2026-10-09-resume-home` from source `05167ad`: stronger bounded diagnostics, shorter database writer holds, pooled connections, durable listening follow-up, corrected capture priority, native-first resume with same-resource recovery, and Home paint-gated arrival independent of library hydration. CURRENT_STATUS records verification; OPERATIONS owns compatible rollback and opt-out. Physical iOS and same-account history/count acceptance plus points 6–7 remain open; the full 66-entry queue is retained.

Reconciled October 8, 2026. Neatie has an Android Flutter client and a separate Flutter web client for desktop/iPhone browsers, sharing canonical backend services and cloud accounts. They do not share identical UI/audio implementations. A change in one worktree is not automatically in the other or deployed.

## Product

Android exposes Search, durable Home/Popular Radio, source-aware playback/discovery queues, library/downloads, Charts/New Releases, lyrics/Behind the Lyrics, assistant/recognition and signed-update infrastructure. User accepted related-song queues, Search scrolling and New Releases baselines.

Web exposes responsive navigation, browser audio/local scoped queue persistence, auth/cloud likes/existing playlists, richer canonical Search, artist/album details and Home. It is deployed on AWS; full Android presentation, additional product surfaces, cross-device handoff and PWA/offline remain open. Browser playback is observed; long-session/background reliability is not fully accepted. Current status and all 66 task IDs live in the first two guides below.

Latest October 8 serving checkpoint is **015440d**, including backend/browser transport **123c126**, build `2026-10-08-cache-cold-latency`. All five playback latency points are implemented/deployed: independent next-two preparation, shared exact-resource prefixes, coalesced cache metadata/smaller first reads, single cold fallback attempts and expiry-aware foreground preparation/resume. Reports retain startup/next-gap/preparation timings. This supersedes older serving checkpoints below; CURRENT_STATUS/OPERATIONS own verification and compatible source/image/web rollback. Real provider/cache latency and iOS background/locked/Bluetooth acceptance remain open; Home/Search/detail latency and HD artwork remain future work. Tests/docs/runtime/private files are excluded from commits/deployment.

## Six-document handoff map and read order

| Order / file | Owns |
| --- | --- |
| 1. [CURRENT_STATUS.md](CURRENT_STATUS.md) | Serving version, shipped changes, recorded tests and user acceptance |
| 2. [NEXT_STEPS.md](NEXT_STEPS.md) | Product tracker, stable issue backlog and completion checks |
| 3. [ARCHITECTURE.md](ARCHITECTURE.md) | Module ownership, data flow and contracts |
| 4. [KNOWN_ISSUES.md](KNOWN_ISSUES.md) | Current artwork/UI and account defects, historical causes, diagnostics and cleanup findings |
| 5. PROJECT_OVERVIEW.md | Product/worktree orientation and this map |
| Operations: [OPERATIONS.md](OPERATIONS.md) | Hosting, private file locations, backups, rollback and dated alternative-host research |

Dated release/investigation reports were merged into their owning guides rather than left as competing current-state documents. Keep dates, exact verification limits and unique recovery details when updating them; do not start a new report file for each minor checkpoint. Update the owning guide and queue status.

## Repository/worktree map

| Location | Responsibility |
| --- | --- |
| Main develop tree | Android bootstrap/logic plus unreleased playlist delta-sync changes |
| Browser/backend release checkout linked above | Current browser/backend working source and latest deployed patch layers |
| app/lib/main.dart / main_android.dart | Platform entry; main_android exists in web tree |
| app/lib/web/ | Browser shell, audio/player, auth, library, catalog and diagnostics |
| app/lib/logic/ | Android state and reusable metadata |
| ingestion/python_proxy/auralis_backend/ | FastAPI, worker, Search/Home, source/stream, Charts/Releases, lyrics/assistant/recognition |
| ingestion/browser_audio/ | Optional browser-backed transport in web tree |
| deploy/production/ / tools/ | Compose/gateways/backup/deploy helpers and local checks |
| runtime/, .env, cookies | Ignored local/private state; Git alone is not a full runtime transfer |
| Android CMake / managedJniLibs | Current release native build; legacy ignored jniLibs may remain in archives |

The trees intentionally differ: main develop remains committed e720709; serving frontend checkpoint is 015440d and serving backend/browser transport is 123c126, including H01–H14, the quiet minimal frontend/refinement and supply integrity fixes. H09 extends verification of existing history; H10–H14 improve presentation/freshness. The user's visual preference is quiet minimal with desktop priority: restrained dark surfaces, warm typography, soft sage accents, generous spacing, artwork and a compact playback dock. Home is the initial web destination; the phone dock expands into the same playback session. Refinement adds gentle motion, continuous forward album looping, paging arrows, Search spacing, equalizer loading and the existing brand mark as browser icons. The user-created neatie.duckdns.org hostname preserves the prior address; origin-local guest/auth state does not migrate automatically. CURRENT_STATUS owns the verified serving build. The October 8 frontend adds truthful playback/resume phases, small failure report share/download and playback latency changes; real iOS acceptance, measured provider latency and HD player artwork remain open. Fresh supply and device acceptance remain open. Inspect Git status and owning implementation; preserve unrelated changes.

## External services and rules

Backend application source includes 1873720/e6cae47/da6d34b/f46c52b for album/radio supply integrity, with 202 focused checks and three passing persisted-profile radio simulations. The October 5 audit still reports 32 shelf-qualified albums and a 36-card radio reserve; retained proofs, unique physical coverage, occurrence-specific editions, frontier and mix-slot corrections are recorded in CURRENT_STATUS/KNOWN_ISSUES. Device open/play and three real promotions remain separate acceptance gates. The current web bundle is 2026-10-08-cache-cold-latency; the October 5 supply audit predates the later playback releases. KNOWN_ISSUES owns the cleanup audit and subsequent authorized 2.09 GiB local deletion batch; T01's fixture is corrected with focused catalog checks passing. Runtime/rollback retention belongs in OPERATIONS; the later storage rollout below supersedes the local-only cleanup checkpoint.

Supabase owns auth/cloud library. R2 optionally stores durable validated stream/artwork bytes. YTMusic/YouTube and eligible Audius sources provide playable candidates; yt-dlp/browser transport acquire bytes. MusicBrainz provides canonical evidence, Last.fm/ListenBrainz discovery/charts, LRCLIB lyric fallback. Provider metadata or identity does not prove playback, meaningful art or usable details.

October 8 completed cleanup/storage source is 6c6c0bf: six more obsolete helpers retired in 8761a4b, exact duplicate album/radio fields stored once and canonical JSON compressed at existing persistence boundaries. This batch reduces source by 114 net lines including the new codec/tool (1,749 cumulative); 396 focused checks pass in each writer mode. AWS runtime was losslessly converted and physically shrunk from 6,643,994,624 to 1,570,684,928 bytes, with full integrity, cold hashes/parsers, real-record expanded recovery and compatible image restart/rollback checks. That storage rollout left the frontend unchanged; the later playback/report frontend release is recorded in CURRENT_STATUS. Source commits exclude tests/docs/runtime/private data and are not pushed; main older backend/local runtime and unrelated playlist edits remain preserved. KNOWN_ISSUES owns evidence and limits; OPERATIONS owns the protected recovery copies and rollout. Whole snapshot/model/acquisition pruning, off-host refresh, full system restore and device acceptance remain open.

Preserve one canonical Search/source pipeline and one backend-owned Home lifecycle. Feed composition consumes persisted supply; provider work is bounded/background, and radio is independent. Canonical identity is not playability. Never expose credentials/private runtime in docs/Git. Documentation-only work does not authorize application changes/deployment.
