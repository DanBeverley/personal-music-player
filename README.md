# Neatie

**[Open the live web app](https://neatie.duckdns.org)** · [Architecture](docs/handoff/ARCHITECTURE.md) · [Release status](docs/handoff/CURRENT_STATUS.md)

[![CI status](https://github.com/DanBeverley/personal-music-player/actions/workflows/ci.yml/badge.svg)](https://github.com/DanBeverley/personal-music-player/actions/workflows/ci.yml)

Neatie is a music discovery and listening app for **Android** and **desktop and mobile browsers**. Find a recording, explore an artist’s work, build a queue and keep a personal library. Both clients share the same catalogue, recommendation and playback backend. Android also supports downloads and device-local audio.

The public demo runs on AWS. Guests can search and listen, and signed-in listeners can use personalized Home, likes, and cloud playlists. See [release status](docs/handoff/CURRENT_STATUS.md) for the serving build and [known issues](docs/handoff/KNOWN_ISSUES.md) for device-specific playback checks.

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

The playback and Home figures come from controlled benchmarks. The SQLite figure records the production migration.

## Production operations and costs

Neatie runs on AWS EC2 with Docker Compose and Caddy. FastAPI serves web and Android clients, and a separate worker prepares recommendations. [GitHub Actions CI](https://github.com/DanBeverley/personal-music-player/actions/workflows/ci.yml) runs backend and Flutter checks and compiles the web build. The [Android release workflow](.github/workflows/android-release.yml) builds and publishes signed releases from tags. AWS deployments are operator-run and verified with health checks and build hashes. Release checkpoints support rollback, and the runtime backup tool uses SQLite's online backup API. [Deployment guide](docs/PRODUCTION_DEPLOYMENT.md)

| Cost driver | Evidence |
| --- | --- |
| EC2 compute | **$87.38/month** at 730 hours, based on the October 2026 rate estimate. |
| Internet transfer | The December seven-day gateway sample projects to about **0.54 GB/month** of logged response traffic at the same rate. Cached audio delivered directly from R2 bypasses those gateway logs. |
| Disk and public IP | The October estimate was **$7.68/month** for 80 GB gp3 storage and **$3.65/month** for one public IPv4 address. Current charges depend on the account bill. Database growth and backup staging are tracked separately from the October compaction. |
| R2 storage and operations | Current stored bytes, reads, and writes pending measurement. Direct cached playback can reduce audio bytes relayed by EC2. |
| Paid providers | Actual model and scheduled collection usage pending reconciliation. |

The October estimate for compute, provisioned disk, and one public IPv4 totals **$98.71/month** before credits, tax, and usage charges. The traffic figure estimates logged bytes from one December week. [Historical hosting estimate](docs/handoff/OPERATIONS.md) · [AWS pricing](https://aws.amazon.com/ec2/pricing/on-demand/) · [R2 pricing](https://developers.cloudflare.com/r2/pricing/)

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
