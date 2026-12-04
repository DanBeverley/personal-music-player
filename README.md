# Neatie

**[Run Neatie locally](#run-locally)** · [Architecture](docs/handoff/ARCHITECTURE.md) · [Release status](docs/handoff/CURRENT_STATUS.md)

[![CI status](https://github.com/DanBeverley/personal-music-player/actions/workflows/ci.yml/badge.svg)](https://github.com/DanBeverley/personal-music-player/actions/workflows/ci.yml)

Neatie is a music discovery and listening app for **Android** and **desktop and mobile browsers**. Find a recording, explore an artist’s work, build a queue and keep a personal library. Both clients share the same catalogue, recommendation and playback backend. Android also supports downloads and device-local audio.

Neatie previously ran on AWS EC2. The public demo is offline while a replacement host is evaluated. Guests can search and listen in the local build. Signed-in listeners can use personalized Home, likes, and cloud playlists with Supabase configured. See [release status](docs/handoff/CURRENT_STATUS.md) and [device-specific playback checks](docs/handoff/KNOWN_ISSUES.md).

## Features

| Area | Capabilities |
| --- | --- |
| **Search and catalogue** | Search for songs, artists and albums. Browse artist releases and appearances, related artists and playable album track lists. Release dates and provider play counts appear where verified metadata is available. |
| **Discovery** | Personalized mixes, featured albums, related artists, artist and track radio, listening history and frequently played songs. Browse charts by supported regions and sources, and explore new releases. |
| **Playback** | Seek, repeat, play next and reorder the queue. Start an artist’s catalogue from a selected song, or extend a session with related tracks. Upcoming tracks can be prepared in the background. |
| **Library** | Like songs and create, rename, reorder and edit cloud playlists on supported builds. Android also saves catalogue collections. The desktop web sidebar provides quick access to playlists and followed artists. |
| **Lyrics and AI** | Follow synchronized lyrics when timings are available, or read plain lyrics. Ask about a song in the web vinyl player, browse playable suggestions or draft and edit playlists in the Library assistant. Android has a music assistant with saved conversations. AI features require a configured model and account access where enabled. |

**Web** has a vinyl player with cover and list queue views, queue search and shareable playback diagnostics. Search suggestions appear while typing. Submit the query to load the full results.

**Android** adds downloads, device-local playback, a sleep timer and song recognition from a recording or imported media when ACRCloud is configured. Signed APK releases and in-app update support are documented in the [Android release guide](docs/ANDROID_RELEASE.md).

## Preview

### Home

![Neatie Home on desktop with a featured album, liked songs, recommendations and the bottom player](docs/images/neatie-home.png)

### Vinyl player

![Neatie’s vinyl player on desktop with playback controls and the Up Next cover queue](docs/images/neatie-vinyl.png)

## How it works

- **Clients** live in [`app/`](app/). Flutter shares models and contracts across clients. Android uses Riverpod, `just_audio` and `audio_service`. Web uses HTML audio and Media Session controls.
- **Catalogue and recommendations** live in [`ingestion/python_proxy/`](ingestion/python_proxy/). FastAPI serves provider-backed search, metadata, lyrics and playback. A recommendation worker prepares Home feeds from persisted candidate inventories.
- **Media and account data** have separate storage. SQLite holds catalogue and recommendation state. Supabase handles authentication and cloud library data. Local storage or Cloudflare R2 caches audio. The playback service resolves sources with yt-dlp and supports byte-range delivery.
- **Native audio and hosting** live in [`core_native/`](core_native/) and [`deploy/production/`](deploy/production/). The C++ audio library uses Dart FFI and CMake. Production runs Docker services behind Caddy on AWS. [Operations and rollback](docs/handoff/OPERATIONS.md)

## How requests flow

### Playback

The player can prepare a cached audio URL before Play. A valid URL lets the browser request audio bytes directly from Cloudflare R2. Playback also has a server route for cache lookup and resolving uncached audio.

```mermaid
sequenceDiagram
    participant Player
    participant API as FastAPI via Caddy
    participant R2 as Cloudflare R2
    participant Provider as Audio provider

    opt Prepare upcoming tracks
        Player->>API: POST /prepare_session
        API->>R2: Check for cached audio
        R2-->>API: Cache lookup result
        API-->>Player: Prepared link when available
    end
    alt Player has a valid cached link
        Player->>R2: GET audio byte range
        R2-->>Player: Audio bytes
    else Server resolves playback
        Player->>API: GET /playback/stream/{id}
        alt Cached audio is available
            API-->>Player: Redirect to R2
            Player->>R2: GET audio byte range
            R2-->>Player: Audio bytes
        else Audio is uncached
            API->>Provider: Resolve audio using prepared player script
            Provider-->>API: Playable source
            API-->>Player: Stream audio bytes
        end
    end
```

### Home recommendations

When a prepared Home edition exists, FastAPI can serve it while the worker prepares a future edition. SQLite holds both the saved editions and the durable jobs.

```mermaid
sequenceDiagram
    participant App
    participant API as FastAPI
    participant DB as SQLite
    participant Worker as Recommendation worker
    participant Providers as Catalog providers

    App->>API: POST /recommend
    API->>DB: Read active or ready Home edition
    DB-->>API: Prepared rows and mixes
    API-->>App: Home feed
    opt Reserve needs replenishing
        API->>DB: Schedule a deduplicated job
        Worker->>DB: Claim job with a renewable lease
        Worker->>Providers: Fetch missing candidates within limits
        Providers-->>Worker: Candidate tracks and metadata
        Worker->>DB: Save verified supply and next ready edition
    end
```

## Engineering results

| Problem | Change and measured result |
| --- | --- |
| Slow or failed cold playback | Prepared the audio provider's player script ahead of time and verified a fallback route. In a paired AWS benchmark, median server time to first audio bytes on the primary route fell from **3.85 s to 1.08 s**. All 32 attempts across eight recordings produced decodable audio. |
| Home mixes opened before they were complete | Finished mix preparation in the background. A browser replay opened a **32-track mix with zero additional recommendation requests**. |
| Recommendation data consumed too much disk | Lossless compaction reduced the production SQLite file from **6.64 GB to 1.57 GB (76.4%)** during the October migration. Integrity checks, reopening referenced snapshots, and restarting the API and worker passed. |
| Backup writes could stall recovery and stop the recommendation worker | Backed up a consistent SQLite snapshot and made the worker retry lock contention without relying on a database write to report it. In a controlled ext4 test with **2 vCPUs and 2 GB** for the workload, all **3,400 saved-catalog Search requests** succeeded at **7.0 ms p95** while training and backup ran. The **22.58 GB** database backed up with **zero copy restarts**, and a verified restore took **16m 42s**. [Benchmark and restore](docs/handoff/OPERATIONS.md#replacement-host-sizing-and-budget) |

The playback, Home, and backup figures come from controlled benchmarks. The October compaction figure records the production migration.

## Deployment and hosting

The previous AWS deployment used Docker Compose and Caddy, with separate FastAPI and recommendation worker services. Releases were operator-run, verified with health checks and build hashes, and kept rollback checkpoints. GitHub Actions runs backend and Flutter checks, compiles the web build, and produces signed Android releases from tags. [CI workflow](.github/workflows/ci.yml) · [Android release workflow](.github/workflows/android-release.yml) · [Deployment guide](docs/PRODUCTION_DEPLOYMENT.md)

An illustrative hosting budget is **about US$24.50/month** for a 2-vCPU VM with 4 GiB RAM and an 80 GiB SSD, plus storage for three off-host backups. The VM leaves room for the operating system beyond the tested application limit. Taxes, request fees, other services, and usage overages are additional. A replacement host is still to be selected. [Sizing and estimate](docs/handoff/OPERATIONS.md#replacement-host-sizing-and-budget)

## Run locally

Install Flutter, Python 3.11, FFmpeg and Node.js 22 for YouTube source resolution. Android builds also need the Android SDK and NDK, JDK 17 and CMake 3.22.1.

From the repository root, prepare the API environment.

```sh
cd ingestion/python_proxy
python -m venv .venv
```

Activate it with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in a POSIX shell. Then start the API from the same directory.

```sh
python -m pip install -r requirements.txt
python -m uvicorn api_app:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the web client from the repository root.

```sh
cd app
flutter pub get
flutter run -d chrome --dart-define=AURALIS_PROXY_URL=http://127.0.0.1:8000 --dart-define=NEATIE_SAME_ORIGIN_API=false
```

Guest web browsing works without Supabase. For sign-in and cloud playlists, follow the [Supabase setup](supabase/README.md) and use public client build defines. The live web build enables playlist editing through `WEB_PLAYLIST_WRITES` and the installed playlist SQL. Keep private environment files, cookies, databases and downloaded media outside Git.

For Android on Windows, use [`start_dev.ps1`](start_dev.ps1) with an emulator or configured device. See [operations](docs/handoff/OPERATIONS.md) for the standalone worker, providers and AWS configuration.

## Checks and release process

- **CI** — The [GitHub Actions workflow](.github/workflows/ci.yml) checks a focused set of backend API, Search, playback and Home contracts, plus Flutter unit and widget tests, scoped lint and formatting checks, and a web release build. It uses synthetic data and needs no production credentials. Physical-device playback and cross-device account flows have separate acceptance checks.
- **Backend** — From `ingestion/python_proxy/`, install `pytest` and `httpx` in the active environment, then run focused tests such as `python -m pytest -q test_search_latency.py`.
- **Flutter** — From `app/`, run `flutter test test/catalog_detail_test.dart test/web_player_test.dart` for focused web regressions or `flutter build web --release` to build the app.
- **Release** — Integrate feature branches through `develop` and review before promoting to `main`. Follow the [deployment guide](docs/PRODUCTION_DEPLOYMENT.md) and [live runbook](docs/handoff/OPERATIONS.md) for an AWS rollout.
