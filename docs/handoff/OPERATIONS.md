# Operations

## Replacement host sizing and budget

The AWS EC2 deployment is historical. The permanent public demo is offline while a replacement host is evaluated. The December 4 tests ran on isolated WSL2 ext4 using a sealed copy of the December 3 database. The **2 vCPU and 2 GB** cap covered the API, worker, gateway, media helper, training and backup. The operating system ran outside that cap. The workload served **3,400 saved-catalog Search requests at 7.0 ms p95** and **452 local audio ranges**, and all **15 scheduled first-feed jobs** finished. External providers were outside this offline test.

The **22.58 GB** database and its temporary staging and archive files used **about 56.2 GB at peak**, before OS files, images, rollback bundles and older archives. The new archive was **11.0 GB**, verified in **22m 24s** with zero SQLite copy restarts. The restore took **16m 42s**. SQLite integrity and the archived file checksum matched, then the API and worker restarted and passed Search and local audio checks. For a recovery drill, restore into a separate runtime, check the receipt against the restored SQLite file before startup, and then start the matching release and exercise its health, Search and audio paths. Check available space for both the extraction and the recovered runtime before running the drill.

Illustrative monthly budget using public list prices checked December 4, 2026. Amounts are in USD.

| Item | Assumption | Monthly estimate |
| --- | --- | ---: |
| VM and boot disk | DigitalOcean Basic shared CPU example with 2 vCPUs, 4 GiB RAM, 80 GiB SSD and 4,000 GiB included transfer. | $24.00 |
| Off-host archive storage | Three 11.0 GB archives in Cloudflare R2 Standard held for a full month. 33 GB-month at $0.015 per GB-month, before any account-wide free allowance. | $0.50 |
| **Illustrative subtotal** | VM and archive storage. | **$24.50** |

Allow separately for taxes, R2 operations, media storage, Supabase and other providers, and any transfer above the included allowance. This budget assumes backups are uploaded to a private off-host destination and old local archives are rotated after verification. Confirm actual disk headroom for images and rollback, and rerun the benchmark on the selected host. [DigitalOcean VM pricing](https://www.digitalocean.com/pricing/droplets) · [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/)

## Current release continuation record




December 3 read-only audit of the former AWS host. SSH worked at the time. The disk was 80.56 GB used of 82.09 GB with 1.51 GB available. The recommendation database occupied 22.28 GB, backup storage occupied 24.68 GB, and the release tree occupied 5.11 GB. The daily backup timer was active and the latest run had failed because staging space was insufficient. The newest retained daily archive was dated November 17.

December 2 hosting review: OrangeVPS’s public checkout quoted Singapore at US$56.88 annually for BF26-3 (2 vCPUs, 6 GB RAM, 40 GB NVMe, 3 TB monthly transfer) and US$40.88 annually for BF26-2 (2 vCPUs, 4 GB RAM, 30 GB NVMe, 2 TB monthly transfer). Both quotes show no setup fee. These are nonrefundable promotional plans. The storefront showed stock across regions and the configurator offered Singapore. Actual provisioning and playback are pending. Three repeat TCP connections to the OrangeVPS Singapore test server had a median of 47 ms from the workstation, versus 250 ms to AWS Neatie. These timings measure the connection from one network. AWS HTTPS was reachable and SSH timed out. [OrangeVPS store](https://portal.orangevps.com/store/vps-budget) · [Promotion and terms](https://orangevps.com/blog/orangevps-black-friday-2026/)

December 1 queue preload rollout is pending SSH access. The tested package `2026-12-01-search-queue-preload` has decoded bundle SHA-256 `fd080bda295a591d0a949d51ad404ef5d36c3080a0bb95a5d1cf216bb5b4f61e`. The production DNS points to the deployment host and HTTPS serves the previous verified bundle. TCP 22 timed out on repeated checks, so the upload never reached the host. [Release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-search-queue-preload-20261201-web>)

Web build `2026-11-30-foreground-resume` serves decoded SHA-256 `32d30623bbcc70b16d1c9a12d04637919f03ae839fdd9cbdda30ae662d3fde68`. The protected rollback is `sudo python3 /var/backups/neatie/pre-foreground-resume-20261130-web/deploy_web.py rollback`. It restores the queue-tabs bundle with both iPhone diagnostics. The web rollout verified both diagnostic pages, their media, the Android pages, the playlist write build flag and the backend service identities. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-foreground-resume-20261130-web/apply.log>)

The iPhone HLS comparison is served at `/ios-hls-resume/`. Both HTML mode URLs, the AAC file, the HLS playlist, the initialization file and all 16 segments matched their hashes and content types over HTTPS. The app bundle and running service identities matched the prepublication check. The static files are recorded in the current web rollback inventory. [Publication receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-ios-hls-resume-publish.json>)

The standalone iPhone diagnostic is served at `/ios-lock-screen-test.html`. Both mode URLs returned the approved HTML hash. It is a single static asset added under the existing web deployment lock. The current rollback inventory includes the asset. The app bundle hash and running service identities matched before and after publication. The diagnostic has no authentication or upload endpoint. [Publication receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-lockscreen-resume-publish.json>)

Web build `2026-11-30-queue-tabs` serves decoded SHA-256 `ceeb57d59fc9c601cdc6c901ae10587ee962e87153f71593746ab186abd72cb3`. The public bundle and Android playback pages verified, browser playlist editing is enabled, and running backend service identities were reused. The former video catalog returns HTTP 404. The protected rollback is `sudo python3 /var/backups/neatie/pre-queue-tabs-20261130-web/deploy_web.py rollback`. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-tabs-20261130-web/apply.log>)

The rollback restores web build `2026-11-30-video-coverage` with decoded SHA-256 `97cf3f133eec2cfa0ed78984be7b00754f2193563f5f25c8f78a09a1018c57f0`. That preserved bundle includes the retired pilot assets. Its object URLs start expiring December 7 at 15:04 Vietnam time. [Previous deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-video-coverage-20261130-web/apply.log>)

Web build `2026-11-30-video-loop` serves decoded SHA-256 `1b7ff447e3e2c5914c6919a269a3f52ab6bb0bbacc856f8a336aed32c3d6344d`. The release layers the video pilot over the November 29 production web source. AWS verified the bundle and Android playback pages, and checked that the API, recommendation worker, Caddy and token provider were kept running. The protected rollback is `sudo python3 /var/backups/neatie/pre-video-loop-20261130-web/deploy_web.py rollback`. The clip URL expires December 7 at 10:45 Vietnam time. The browser reads the object directly from R2. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-video-loop-20261130-web/apply.log>)

Web build `2026-11-29-search-artist` serves decoded SHA-256 `cde290bd9b6df2f480542f245af5853d945aa109264408a3f0270fd606c7ab8f`. The static release verified the public web bundle, retained browser playlist editing and both Android verification assets, and preserved the running API, worker, Caddy and token provider. The protected rollback is `sudo python3 /var/backups/neatie/pre-search-artist-20261129-web/deploy_web.py rollback`. Restore this web checkpoint before using the preceding combined rollback. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-search-artist-20261129-web/apply.log>)

The combined `catalog-queue-lyrics-20261129` release serves web build `2026-11-29-catalog-queue-lyrics` at decoded SHA-256 `bcc025aa4812617e9f56923fecb1fc82babac94ff77e382a4685249a1bcab9f6`. AWS verified the API, worker, web assets, chart collection response and both song discussion endpoints. The API reads the existing Workers AI token through the protected cover Compose overlay. Playlist editing remains enabled. The protected combined rollback is `sudo python3 /var/backups/neatie/pre-catalog-queue-lyrics-20261129-backend/deploy_combined.py rollback`. It restores the preceding web bundle, backend images, source files and exact Compose overlay. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-catalog-queue-lyrics-20261129/combined-apply.log>)

The combined release `rotation-community-20261127` serves web build `2026-11-27-rotation-community` at decoded SHA-256 `79d7e26ea179b203d04549a0f1d43ec091b0c1aa8f53a302599798cc8caf9aeb`. AWS verified the four updated modules in both services, API health, the public web bundle, chart collections and Community response contract. Playlist editing remains enabled. To restore the prior Familiar web and backend together, use `sudo python3 /var/backups/neatie/pre-rotation-community-20261127-backend/deploy_combined.py rollback`. The tool restores the prior web bundle first so the backend rollback can verify it. [Combined deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-community-20261127/combined-apply.log>)

The combined release `familiar-queue-20261127` serves web build `2026-11-27-familiar-queue` at decoded SHA-256 `18bea7716c380b996464f6f0b5ae8497c8a319338cdb42837cd06f1427c66f0b`. AWS verified the Familiar module in both services, API health, public queue and chart requests, static assets and playlist editing. To restore the previous web and backend together, use `sudo python3 /var/backups/neatie/pre-familiar-queue-20261127-backend/deploy_combined.py rollback`. It restores the prior web bundle first to satisfy the backend rollback’s hash check. [Combined deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-familiar-queue-20261127/combined-apply.log>)

The combined web and backend release `queue-rotation-20261125` serves web build `2026-11-25-queue-rotation` at decoded SHA-256 `cbb707773f9315bd4db7dc968f790ca966b4d60ce697d02380684358c173b60e`. AWS verified four Rotation modules in both services, API health, the public web assets, playlist editing, and the public chart collections. Use `sudo python3 /var/backups/neatie/pre-queue-rotation-20261125-backend/deploy_combined.py rollback` to restore the preceding web and backend together. It restores the web first so the backend rollback can verify its expected web hash. [Combined deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-rotation-20261125/combined-apply.log>)

The web build `2026-11-25-listening-mix-play` serves decoded bundle SHA-256 `9b9108b2280e77508b2bbc868b0ddce4635dd88a1ceca0ac61354e49192a4ff2`. The static rollout verified the public bundle and preserved playlist editing, the playback-validation pages, and the running API, recommendation worker, Caddy and token provider. The protected rollback is `sudo python3 /var/backups/neatie/pre-listening-mix-play-20261125-web/deploy_web.py rollback`. Restore that preceding web bundle before using the cold playback backend rollback, which verifies its expected web hash. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-mix-play-20261125/web-apply.log>)

The November 25 `cold-playback-20261125-backend` overlay updates only `auralis_backend/api/stream_sources.py`. The API and recommendation worker passed startup and source verification, retaining their environment, memory limits and previously serving web hash. The protected rollback is `sudo python3 /var/backups/neatie/pre-cold-playback-20261125-backend/deploy_backend.py rollback`. It restores both pre-release backend images and the original source with the current web build. Withdraw this overlay before the earlier November 25 backend or YouTube Music configuration releases. [Manifest](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-cold-playback-20261125/manifest.json>) · [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-cold-playback-20261125/apply.log>)

The November 25 web catalog release and the one-file abstract cover backend overlay were deployed with separate rollback points. AWS verified the candidate web hashes and retained playlist editing. The API and recommendation worker passed the cover source and environment checks. The three public assets were preloaded at 384 pixels and then verified through the running Home cover projection. [Release receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-catalog-navigation-20261125>)

The live web bundle `2026-11-25-catalog-navigation-return` added the mobile Now Playing back correction. Its protected rollback command is `sudo python3 /var/backups/neatie/pre-catalog-navigation-return-20261125-web/deploy_web.py rollback`. To restore the preceding design, run that first, then `sudo python3 /var/backups/neatie/pre-catalog-navigation-20261125-web/deploy_web.py rollback`. With the earlier web bundle restored, the cover rollback is `sudo python3 /var/backups/neatie/pre-catalog-navigation-20261125-backend/deploy_backend.py rollback`. The old image keys remain available for that rollback. [Final web release](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-catalog-navigation-return-20261125>)

The November 25 deployment sets `NEATIE_DIRECT_CLIENT=web_music` in the active production Compose for the API and recommendation worker. It verified that all other resolved settings, both backend images, and the web-preview, Caddy and token-provider containers matched their prior state. The API passed its health check. The protected `sudo python3 /var/backups/neatie/pre-youtube-music-primary-20261125/deploy.py rollback` restores the prior audio request order. [Deployment evidence](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-youtube-music-primary-20261125>)

AWS API and recommendation worker run `audio-format-recovery-20261124-backend`. Its one-file overlay updates `auralis_backend/api/stream_sources.py`. The deployment verified the installed source hashes and health. After restoring the prior audio request order, the protected `sudo python3 /var/backups/neatie/pre-audio-format-recovery-20261124-backend/deploy_backend.py rollback` restores the TikTok artwork backend. [Release evidence](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-audio-format-recovery-20261124>)

AWS serves `2026-11-24-playback-rollback` with decoded bundle SHA-256 `1e0de2fd905aee21561c5d64ded4515d177f1c88dc25594283bca32c95f2f58a`. It restores the previous playback path and retains compact TikTok covers and playlist editing. The static-only rollout verified the public hash and kept the API, recommendation worker, Caddy, and token provider in place. The protected `sudo python3 /var/backups/neatie/pre-playback-rollback-20261124-web/deploy_web.py rollback` restores the verified Explore Charts bundle. [Rollback release receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-playback-rollback-20261124>)

The earlier `2026-11-24-playback-source` web build was withdrawn. Its one-module backend overlay remains active and preserves TikTok covers. Both chart editions received thumbnails from their matching finished Apify runs with rank and collection time preserved. The thumbnail fields work with both web bundles. The backend rollback is `sudo python3 /var/backups/neatie/pre-playback-source-20261124-backend/deploy_backend.py rollback`. [Incident and initial rollback receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-playback-source-20261124>)

The previous web release was `2026-11-24-explore-charts` with decoded bundle SHA-256 `643e8296e3d6be779131c4dbdd60d987c6b677d7f7f2ad2c677f32cd557166a3`. The five-module backend overlay enables both Apify charts and the prepared-mix follow-up. The token is delivered through the existing read-only backend secret mount at `/run/neatie-secrets/apify-tiktok-token`. The release archives and browser bundle exclude the credential. The verification receipt records both ready TikTok markets, eight ordinary chart editions, public asset hashes, and retained playlist editing. With the Explore Charts bundle active, restore its predecessor with `sudo python3 /var/backups/neatie/pre-explore-charts-20261124-web/deploy_web.py rollback`. To withdraw the Explore backend, first withdraw the TikTok artwork overlay and then run `sudo python3 /var/backups/neatie/pre-explore-charts-20261124-backend/deploy_backend.py rollback`. [Release receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-explore-charts-20261124>)

The previous release was `2026-11-24-continuous-mix` with playlist editing enabled and decoded bundle SHA-256 `fce51eb0c03f85a2bba909694f93c77051e2d6ca70f90be683dd8a112f002d08`. The five-module backend overlay preserves the deployed chart providers. The API and recommendation worker passed their release checks. After withdrawing Explore Charts, restore the earlier web bundle with `sudo python3 /var/backups/neatie/pre-continuous-mix-20261124-web/deploy_web.py rollback`. To withdraw the matching backend, then run `sudo python3 /var/backups/neatie/pre-continuous-mix-20261124-backend/deploy_backend.py rollback`. Both checkpoints were verified on AWS. [Release receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-continuous-mix-20261124>)

The previous release was `2026-11-23-library-listening-mix` with `WEB_PLAYLIST_WRITES=true` and decoded bundle SHA-256 `bd21a5f6e84f2df911be8e2e0b8e7c08ee9ea5b232cc0573b84242c32c56b646`. The backend overlay verified seven modules in the API and recommendation worker, and the web rollout verified the public bundle and offline worker. To withdraw that release after withdrawing Continuous Mix, restore web first with `sudo python3 /var/backups/neatie/pre-library-listening-mix-20261123-web/deploy_web.py rollback`. To withdraw its backend, then run `sudo python3 /var/backups/neatie/pre-library-listening-mix-20261123-backend/deploy_backend.py rollback`. [Backend and web receipts](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-library-listening-mix-20261123>)

The previous web build was `2026-11-23-listening-room-followup` with `WEB_PLAYLIST_WRITES=true` and decoded bundle SHA-256 `e78ec5e71d8ea844a6eeb5452db1d137e61ad21441396710df1a786c8800d46c`. The [web package and receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-followup-20261123-release>) record the exact assets. The [Charts overlay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-unified-rotation-20261123-backend>) updated two modules and verified the API and worker source hashes. Public HTTPS returned both global cards. To withdraw this earlier release after withdrawing the listening mix, restore web first with `sudo python3 /var/backups/neatie/pre-listening-room-followup-20261123/deploy_web.py rollback`. That web package has playlist writes off. To also restore the prior Charts code, then run `sudo python3 /var/backups/neatie/pre-unified-rotation-20261123/deploy_backend.py rollback`. Both checkpoints were verified on the host.

The saved Rotation and regional-card backend is `regional-rotation-20261121-r3`. Its [guarded release](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-regional-rotation-20261121-r3-backend>) verified 15 installed modules in the API and worker, retained the Workers AI configuration and checked API health. The paired [web release](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-regional-rotation-20261121-r3-web>) serves `2026-11-21-regional-rotation` at decoded SHA-256 `4945d76a83e5292539401fb9e5616c6ddcb879e3dd090504af1700e2b150eed9`. Its rollout recreated web-preview and verified the prior bundle plus the continued operation of the other services. For an authorized rollback, restore web first with `sudo python3 /var/backups/neatie/pre-regional-rotation-20261121-r3-web-r2/deploy_web.py rollback`, then restore the backend with `sudo python3 /var/backups/neatie/pre-regional-rotation-20261121-r3/deploy_backend.py rollback`.

The November 21 Workers AI configuration overlay enables cover generation in both the API and recommendation worker. The token is in the root-owned `/opt/neatie/shared/workers-ai-covers.env` and is passed only to the worker. The existing production R2 configuration was retained. The first live cover upload and public 384-pixel WebP check passed. The artwork lane admits one generation job per UTC hour. Run the [activation helper](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-enable-workers-ai-covers.py>) with `rollback` to restore the protected configuration checkpoint in `/var/backups/neatie/pre-workers-ai-activate-20261121`. Withdraw this configuration layer before rolling back the cover-wiring source.

`rotation-hybrid-20261120` is the preceding backend overlay. It installs four modules in the API and recommendation worker. The guarded rollout verified installed source hashes, configuration and memory settings, the retained services, and the public web bundle. API and Charts returned HTTP 200. The protected rollback is `sudo python3 /var/backups/neatie/pre-rotation-hybrid-20261120/deploy_backend.py rollback`. Withdraw it before the cover-wiring layer. [Deployment receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-hybrid-aws-20261120/apply.log>) · [Package manifest](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-hybrid-aws-20261120/manifest.json>)

`cover-wiring-20261120` is the preceding backend overlay. It initially staged the cover module and hooks with generation disabled. Configuration fingerprints, other services and the public web bundle verified. The [release receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-cover-wiring-aws-20261120/apply.log>) records the five source hashes. Its protected rollback is `sudo python3 /var/backups/neatie/pre-cover-wiring-20261120/deploy_backend.py rollback`. Withdraw it before rolling back the web refresh or Rotation policy layers.

`2026-11-20-home-refresh` serves the restored Refresh Home control. The [guarded web release](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-home-refresh-aws-20261120>) verifies the bundle, local renderer and Android probes. It recreates only web-preview. Restore the previous web build with `sudo python3 /var/backups/neatie/pre-home-refresh-20261120/deploy_web.py rollback`. Withdraw this web layer before the Rotation policy backend rollback so the backend rollback can verify its expected web hash.

`rotation-policy-20261120` is the preceding backend overlay. The [seven-module release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-policy-aws-20261120>) applies the Rotation patch over the exact deployed sources. It preserves the serving composer’s legacy editorial path, environment and memory settings, and web bundle. API and Charts returned HTTP 200. Its protected rollback is `sudo python3 /var/backups/neatie/pre-rotation-policy-20261120/deploy_backend.py rollback`. Withdraw this overlay before the inventory storage layer.

`rotation-storage-20261120` at `d76622e` is the preceding backend overlay. The [three-module release](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-storage-aws-20261120>) verifies the installed API and worker source hashes and preserves the current web bundle. Its protected rollback is `sudo python3 /var/backups/neatie/pre-rotation-storage-20261120/deploy_backend.py rollback`. Withdraw this layer before the earlier Home allocation overlay.

AWS serves **`2026-11-20-home-readiness`** from commit `9831c16` and the [Home allocation backend overlay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-home-allocation-aws-20261120>) from `b6eee35`. The [static release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-home-readiness-aws-20261120>) verifies decoded SHA-256 `44e914830ef9052f9e073e45cd0390de835e35f8eb6340e5705662064e570268`. The backend release verified the installed source hashes, environment and memory settings, and API health. Public API and Charts returned HTTP 200. Withdraw the backend overlay first with `sudo python3 /var/backups/neatie/pre-home-allocation-20261120/deploy_backend.py rollback`, then restore the prior web bundle with `sudo python3 /var/backups/neatie/pre-home-readiness-20261120/deploy_web.py rollback`.

The previous frontend **`2026-11-20-locked-handoff`** from commit `40b91ac` is verified at decoded SHA-256 `253e19fe78dab4a70dad072044c5be67d1f8b072d6e61c89e983f115d6a99780`. Web promotion recreated `web-preview` and verified both Android validation pages. [Static release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-locked-handoff-aws-20261120>)

The [Rotation supply overlay](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-supply-20261120>) from `9ccf42e` includes five verified backend modules. It applies to the serving pre-cover composer. Both API and worker images passed import checks and deployed with their existing environment hashes and memory settings. The release verified the public web hash and HTTP 200 for API and Charts. Withdraw the backend overlay first with `sudo python3 /var/backups/neatie/pre-rotation-supply-20261120-r1/deploy_backend.py rollback`, then restore the November 19 web bundle with `sudo python3 /var/backups/neatie/pre-locked-handoff-20261120/deploy_web.py rollback`. The source rollback branch is `codex/neatie-pre-nov20-handoff-rotation`.

The previous web release was **`2026-11-19-listening-room-controls`** from commit `dce14e9`. The [static release package and promotion receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-controls-aws-20261119>) verify the decoded public bundle SHA-256 `01686e328d4d792d0d12492264b5f2e5c3fb5024a2b447d2df419b999c0a0efb`. Its rollback restores `2026-11-19-listening-room-pages` at `382f1ef` through `sudo python3 /var/backups/neatie/pre-listening-room-controls-20261119/deploy_web.py rollback`.

The serving backend includes `rotation-evidence-20261119` at `2f3e35f` and `rotation-queue-20261119` at `43f933a`. The [evidence package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-fix-20261119>) and [queue package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-queue-20261119>) verify their source hashes inside both API and worker images. Both rollouts preserve the Listening Room web hash, service configuration and the playlist write gate. Roll back the queue patch first with `sudo python3 /var/backups/neatie/pre-rotation-queue-20261119/deploy_backend.py rollback`, then the evidence patch if needed with `sudo python3 /var/backups/neatie/pre-rotation-evidence-20261119/deploy_backend.py rollback`.

The November 19 Last.fm layer is `rotation-lastfm-20261119` at `4b519c4`. Its [package and promotion receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-rotation-lastfm-20261119>) verify both installed modules and the then-serving web hash. Withdraw the November 20 overlay before considering this earlier checkpoint. Its protected entry point is `sudo python3 /var/backups/neatie/pre-rotation-lastfm-20261119/deploy_backend.py rollback`.

The previous web release was **`2026-11-19-listening-room`** from commit `1a70691`. The [static release package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-aws-20261119>) contains 68 verified web assets. Its decoded bundle SHA-256 is `da812aa20ebfae91e41503ee35036e0c15ce0ef3fef271b9cfcd67c8d4d91ebe`. The rollout recreated only `web-preview`. The API, worker, proxy and token provider kept their service IDs and start times. Browser playlist writes remain disabled.

The guarded [promotion receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-listening-room-aws-20261119/promotion.log>) verifies the public web app, CanvasKit, Android probes and previous bundle hashes. The protected rollback entry point is `sudo python3 /var/backups/neatie/pre-listening-room-20261119/deploy_web.py rollback`. It verifies both bundles before restoring the exact November 18 frontend and recreating only `web-preview`. The November 19 upload stage is `/home/ubuntu/neatie-listening-room-20261119`.

## November 18 backend release and pending artwork rollout

The Workers AI code in the [November 19 candidate](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-locked-playback-covers-20261119>) is the basis for the live cover configuration. `WORKER_AI_ACCOUNT_ID` is optional when the account matches `AURALIS_R2_ACCOUNT_ID`. The previously recorded R2 credential replacement remains a separate open operations item. Verify audio and artwork access after replacing it.

The November 18 **`2026-11-18-queue-reliability`** [eight-file allowlisted package](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-reliability-20261118>) is the baseline for the November 19 backend patches. Its retained web bundle SHA-256 is `f5c25f02c9cd82d714518f78ef51f631a2725465d1ddfb77479dbae4b93c90aa`. The November 18 rollout verified the source root, API and worker image imports, public bundle, CanvasKit, motion manifest, Charts and both Android validation pages. Its rollback retains the earlier source, API and worker images, and static web bundle.

The remote stage is `/home/ubuntu/neatie-queue-reliability-20261118`. For an authorized rollback, the protected entry point is `sudo python3 /var/backups/neatie/pre-queue-reliability-20261118/deploy.py rollback`. The [public receipt](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-reliability-20261118/public-verification.json>) and [fixture benchmark](<C:/Users/ADMIN/.codex/visualizations/2026/11/18/01a1ec42-0d16-7641-a711-69bc0fb9c7e9/neatie-queue-reliability-20261118/benchmark-result.json>) describe their respective checks.

## Previous release continuation record

Reconciled November 18 using the completed November 17 rollout receipts. This documentation update did not connect to production or run a rollout.

| Field | Verified release record |
| --- | --- |
| Public site | [neatie.duckdns.org](https://neatie.duckdns.org) |
| Build | `2026-11-17-youtube-community` |
| Decoded main.dart.js SHA-256 | `ddbe31e6244e79a02204b56cacde0b4758674d3aa7184379e906ea2460a39492` |
| Source/package | [ytmusic-community-release-20261117](<C:/Users/ADMIN/.codex/visualizations/2026/10/01/01a0f4dc-c0df-7732-8520-f417a981e160/ytmusic-community-release-20261117>) |
| Remote stage | `/home/ubuntu/neatie-ytmusic-community-release-20261117` |
| Live source root | `/opt/neatie/current`, resolved and verified by the release helper |
| Protected rollback | `/var/backups/neatie/pre-ytmusic-community-release-20261117/` |
| Roles updated | API, recommendation-worker and static web-preview assets |
| Recorded health | Healthy API, running worker, exact web/renderer/motion-manifest hashes, Charts HTTP 200 and both Android validation pages |
| Feature checks | Familiar gateway, 64-limit Quick Play contract, public YouTube Music list/detail and cached reuse |
| Key flags | `NEATIE_HOME_HYPOTHESES=1`, `NEATIE_INDEXED_AUDIO_WINDOW=1`, `NEATIE_DIRECT_CACHED_AUDIO=1`. Browser `WEB_PLAYLIST_WRITES=false`. The old `WEB_COMMUNITY_PLAYLISTS` build flag was removed. |

The latest release layers six allowlisted files over `home-library-motion-release-20261117`, which layers over `home-variety-release-20261117`. The browser/backend checkout holds broader dirty changes. Use the manifest's `baseline/` and `payload/` to reproduce the reviewed change, and retain the sibling packages the prepare helper imports.

From the browser/backend checkout's `ingestion/python_proxy/` directory, the latest focused backend gate was:

```sh
python -m pytest -q -p no:cacheprovider test_community_playlists.py test_related_tracks_runtime.py test_search_latency.py test_details_reliability.py
```

It passed 40 checks. Run checks appropriate to the next changed behavior. The broader Flutter suite has three baseline failures recorded under T02, and the user runs `flutter analyze` locally.

### Verification and rollback entry points

From the latest release package, `python run.py verify` checks the installed source, web hashes, images, health and protected environment fingerprints. `python verify_public.py` verifies the public assets/API/Charts/Android pages. `python verify_features.py` uses synthetic playback recommendations. `python verify_community.py` reads public example playlists and may warm the shared provider cache.

`python browser_smoke.py` runs the compiled release on localhost with synthetic account/provider responses. [quick_play_first_entry.py](<C:/Users/ADMIN/.codex/visualizations/2026/10/01/01a0f4dc-c0df-7732-8520-f417a981e160/home-library-motion-check/quick_play_first_entry.py>) accepts `NEATIE_RELEASE_WEB` pointing to the release's `web/` and `NEATIE_QUICK_PLAY_EXPECT=fixed`. It checks late history, one transient failure, an empty pending request and a successful pending request without page reload. Tests are separate from production account acceptance.

For an authorized rollback use:

```sh
sudo python3 /var/backups/neatie/pre-ytmusic-community-release-20261117/deploy.py rollback
```

The helper verifies protected hashes before restoring source, images and the previous static bundle. Keep the retained runtime and compatible readers. No rollback was needed in this rollout.

Private access locations remain under `C:/Users/ADMIN/Documents/NeatieSecrets/`, including the pinned AWS known-hosts file and SSH key. The release runner references the existing `p1-release-20261026/remote.py`. Document credential paths and environment variable names only. Resolve the host through the existing runner instead of printing private configuration.

### Pending operations and media

The current Community implementation reads public YouTube Music playlists. The earlier additive Supabase Community SQL remains installed but unused by this shelf. Ordinary playlist editing stays gated by the existing two-device/concurrency acceptance. No database migration accompanied the current rollout.

Sustained worker memory, hosting migration, off-host backup and full restore keep their backlog status. A successful rollout verifies the release; it does not establish phone battery consumption, long-session audio reliability or whole-system recovery.

## Earlier deployment and recovery records

These sections preserve their original timestamps, rollback compatibility and evidence. Use the current release record above for the active checkpoint.

## October 9 deployed release and compatible rollback

AWS serves `2026-10-09-resume-home`, source `05167ad`, deployed 2026-10-09T03:39:29Z. API and recommendation-worker were updated together, psycopg_pool is installed, asynchronous listening follow-up and compact writes are enabled. The new `reconcile_interaction` job uses existing durable tables; older readers reject this job type, including retained terminal rows. Draining pending jobs alone does not permit an older-reader downgrade. Do not use earlier backend rollback helpers against that store.

The current protected checkpoint is `/var/backups/neatie/pre-resume-home-20261009/`: rollback-manifest.json, deployment-proof.json, release-manifest.json, deploy_resume.py, compatible `source/` and historical original `pre-source/`. Original runtime was never replaced. The prior serving static bundle is `/opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-resume-home-20261009/`. Compatibility images use tags `neatie-api:pre-resume-home-compatible-20261009`, `neatie-recommendation-worker:pre-resume-home-compatible-20261009` and `neatie-browser-audio:pre-resume-home-compatible-20261009`; their source checkpoint is `fa8b751`. Exact older images are retained separately with `pre-resume-home-original-20261009` tags for historical recovery only. The compatible image enum/worker-lane import smoke passes. Full rollback of this checkpoint was not exercised on the live site.

To withdraw this release, use `sudo python3 /var/backups/neatie/pre-resume-home-20261009/deploy_resume.py rollback`. It verifies the serving hash, restores the prior frontend and compatible backend/source checkpoint, and adds a protected compose override with `NEATIE_ASYNC_LISTENING_FEEDBACK=false` for new events while retaining the compatible worker for existing jobs. Recreating capture invalidates process-local URLs; clients may need fresh playback. This rollback does not revert the database or restore obsolete readers. The overlay remains at `compose.compat-rollback.yml` in the protected checkpoint and must be included in subsequent restart commands while opting out.

Deployment stage: `/home/ubuntu/neatie-resume-home-release-20261009-r1/`; local public package/proofs/scripts: `C:/Users/ADMIN/AppData/Local/Temp/neatie-resume-home-release-20261009/`. The earlier same-date stage stopped at preflight without modifying the site because a frontend source file was absent; the successful stage allows absent frontend source but validates all extant source and every backend hash. Archive SHA-256 is `504789b35d8741314636407fd003c82539354e03de947b40f5146d9e83af9bf3`; 70 allowlisted source/static hashes pass. Both public hostnames match, all six services run, Caddy/token service IDs remain unchanged, and deployed 1440/390 px report/reload smoke checks pass. The runtime check returns compatible reader/pool dependency/async and compact flags true, plus only fixed diagnostic counters. Cookies, configuration, auth entries, runtime/private files and playlist gate were preserved.

A verified application-level opt-out is `NEATIE_ASYNC_LISTENING_FEEDBACK=false` on the compatible API; keep the compatible worker to finish retained jobs. Existing events and inventory are preserved. Do not invoke older backend-image rollback scripts against a store containing the new job type without a reviewed, backed-up compatibility conversion or a compatible reader checkpoint. A frontend/browser rollback can be assessed separately; capture recreation still invalidates process-local resources. Existing compact-data recovery restrictions remain unchanged. Request diagnostics are best effort: a bounded 256-entry queue may drop records at overload/exit; latency_summary exposes counters. Listening events and follow-up jobs are committed durably before acknowledgment.

Reconciled October 8, 2026. AWS was the serving host at this checkpoint, and Oracle had been stopped. This file records operational paths, checksums, backups, rollback and historical hosting constraints. [CURRENT_STATUS.md](CURRENT_STATUS.md) records application verification. [NEXT_STEPS.md](NEXT_STEPS.md) tracks pending O01–O06.

## Former AWS serving host

| Field | Value |
| --- | --- |
| Instance | neatie-aws-1, AWS Sydney ap-southeast-2 |
| Shape / OS | m7i-flex.large, 2 vCPUs / 8 GiB, Ubuntu 24.04.4 x86_64 |
| Disk | approximately 40 GiB gp3 |
| IPv4 | 13.236.9.131; Elastic IP association unverified |
| Web | https://neatie.duckdns.org/; https://preview.13.236.9.131.sslip.io/ retained |
| API | https://13-236-9-131.sslip.io/ |
| Build | 2026-10-09-resume-home |
| Public main.dart.js SHA-256 | b21b08e1c531d6a49b411a116dc26f097d5b1af45fa8f09496e8f70a2e8a1ade |
| Release / symlink | /opt/neatie/releases/aws-20261003-oct1 / /opt/neatie/current |
| Environments | /opt/neatie/shared/backend.env and /opt/neatie/shared/deploy.env |
| Runtime / downloads | /var/lib/neatie/runtime / /var/lib/neatie/downloads |

Public ports are 80/443; SSH host UFW allows 22 and the user's EC2 security group supplies source restrictions. Internal API/token/browser-audio ports are not publicly bound. Inner web gateway binds 127.0.0.1:8081 -> 8080. No AWS API/console change or paid-plan conversion was performed by the agent.

A reboot ordinarily preserves an automatically assigned public IP; stop/start may not. Before resizing/stopping, verify stable IP or plan bundle-origin/API/Supabase callback changes. Current displayed compute rate was $0.1197/hour (~$87.38/730 hours), before disk/IPv4: $100 is finite credit, not six months of this VM. About 2.6 GiB host use was observed during playback/worker activity. A 4 GiB instance is a test candidate; 2 GiB fit is not established. Offer/pricing research must be refreshed before a future decision.

## October 8 cache/cold latency deployment and current rollback

Source-only 123c126/015440d deployed **2026-10-08T08:09:42Z**. Local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-cache-cold-release-20261008; remote /home/ubuntu/neatie-cache-cold-release-20261008. latency.tgz is **15,958,649 bytes**, SHA-256 **133978d6750ae09d35e17acb334514cb3a4500c0bc455d756f4c5d00e11ab085**; **51** allowlisted source/static hashes match, including four backend modules inside API/worker and service.py inside browser-audio. Tests/docs/runtime/private files are excluded. API/worker/browser-audio/web-preview were rebuilt/recreated using all four existing overlays; Caddy/token IDs/health are unchanged. All six services are running/healthy where health checks exist; compact writes remain true. No runtime/schema maintenance, configuration, cookies, hostname/auth or playlist-gate change.

Current compatible rollback: /var/backups/neatie/pre-cache-cold-20261008 contains source/, rollback-manifest.json, release-manifest.json, deployment-proof.json and deploy_latency.py. Images tagged neatie-api:pre-cache-cold-20261008, neatie-recommendation-worker:pre-cache-cold-20261008 and neatie-browser-audio:pre-cache-cold-20261008. Retained bundle /opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-cache-cold-20261008 is `2026-10-08-queue-latency`, SHA-256 **9b5aecabaef488d0813fcd7ec9e29d797c69e61c318e4568705e2e2478c86184**. On the VM:

```sh
sudo python3 /var/backups/neatie/pre-cache-cold-20261008/deploy_latency.py rollback
```

The helper guards current/prior bundle and source hashes, restores the eight source files and three exact image IDs, and recreates API/worker/browser-audio/web-preview with health verification. Runtime remains mounted with compatible readers. Browser captures are process-local and do not survive service recreation; retrying starts a fresh resource. No rollback was needed or live-tested. Earlier rollback guards require restoring this intermediate checkpoint first. The first public smoke ran during recreation and saw 502; final post-health verification is the release acceptance check. Real provider/iPhone latency remains open.

## October 8 earlier queue-latency deployment and rollback

Source-only batches 4f29bd9 (backend prefixes) and 1fab899 (web preparation/timings) deployed 2026-10-08T07:18:16Z as `2026-10-08-queue-latency`. Local public archive C:/Users/ADMIN/AppData/Local/Temp/neatie-latency-release-20261008/latency.tgz; remote stage /home/ubuntu/neatie-latency-release-20261008. Archive SHA-256 34bc2400fb858cb8ea6f223ef8cfff7bd716d8dddc71edbe234fc7e8a1855e51; 15,952,313 bytes; 49 allowlisted source/static files. Six changed source hashes match; both backend files also match inside API/worker images. Tests/docs/runtime/private files and test screenshots are excluded.

API/worker/web-preview were rebuilt/recreated with all four existing overlays; Caddy/token/browser-audio remained unchanged. All six services run with required health checks passing; NEATIE_COMPACT_INVENTORY_WRITES remains true. No runtime conversion/replacement, environment, hostname/auth or playlist-gate changes. Public bundle/bootstrap/manifest/favicon/Apple-icon hashes match at both web addresses with no-cache headers; synthetic desktop/390px report controls and reload passed. This does not establish real provider/iPhone latency.

Current compatible rollback is under /var/backups/neatie/pre-latency-20261008: source/, rollback-manifest.json, release-manifest.json, deployment-proof.json and deploy_latency.py. Images are tagged neatie-api:pre-latency-20261008 and neatie-recommendation-worker:pre-latency-20261008. Prior `2026-10-08-playback-reports` bundle remains at /opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-latency-20261008, SHA-256 a2a7f1ec81bd7ebf1f2daedb2d77cb04a2f7faf7a0c78f46ef91771c5b169921. On the VM:

```sh
sudo python3 /var/backups/neatie/pre-latency-20261008/deploy_latency.py rollback
```

The helper guards the current/new and retained/old bundle hashes, restores exact public source and compatible image IDs, recreates API/worker/web-preview and verifies health/old bundle. It preserves compact runtime and external data; no old incompatible readers are introduced. No rollback was needed. Earlier frontend-only rollback below requires restoring this intermediate checkpoint first; its bundle guards intentionally reject the current latency build. Off-host refresh/full restore/device gates remain open.

## October 8 earlier playback/report frontend deployment and rollback

Frontend source eacf029 was promoted 2026-10-08T03:59:16Z as 2026-10-08-playback-reports. Public archive: C:/Users/ADMIN/AppData/Local/Temp/neatie-playback-20261008/playback.tgz; remote stage /home/ubuntu/neatie-playback-20261008. Archive SHA-256: 8bf863c1a6454afc329433dd907326e7c0b909fffdd89b928388c2dfa7e0214b; 15,936,782 bytes, 50 manifest-verified public source/static files. Tests, documentation, runtime/private files, test screenshots and .last_build_id are excluded. Both HTTPS hostnames serve the current bundle/bootstrap/manifest/favicon/Apple-icon hashes with no-cache headers.

Only web-preview was recreated, using protected deploy.env and all four existing Compose overlays with --no-deps. Other five service IDs/start times/health remained unchanged. Runtime, cookies, backend sources/images, outer Caddy, hostname aliases and authentication callbacks were untouched. Final release config preserves AURALIS_PROXY_URL=https://13-236-9-131.sslip.io, existing public Supabase values and WEB_PLAYLIST_WRITES=false. The first preflight stopped before promotion because a Docker inspect template assumed every service had Health; the corrected template handles services without health checks and the second attempt passed. Public Chromium UI/report smoke at 1440px/390px passes with synthetic API fixtures, one audio element and no page/overflow errors. Native iOS/auth/provider acceptance remains open.

Current frontend rollback retains 2026-10-05-refined at /opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-playback-20261008, SHA-256 e20059394b46f753ef3e21f38e95f0ecbe6455e4c22cd27b771cdaf696e51b1a. Prior source and source.tgz, rollback-manifest.json, release-manifest.json, deployment-proof.json and the guarded deploy-web.py are under /var/backups/neatie/pre-playback-20261008. On the VM:

```bash
sudo python3 /var/backups/neatie/pre-playback-20261008/deploy-web.py rollback
```

The script checks the release path, current/prior bundle hashes, saved source hashes and exact newly added source before rollback. It restores saved source, removes only the four hash-verified public source files absent from the prior hosted source, preserves the withdrawn bundle and recreates only web-preview. Runtime and API/worker stay intact. Script syntax and backup hashes were verified; no live rollback was performed. Earlier frontend rollback copies below remain retained, but their current-hash guards need reassessment after this newer release. No additional runtime snapshot was needed for this frontend-only deployment; the latest storage backup and off-host/full-restore limits remain below. The manifest preserves three prior hosted files and records four newly added files (browser_audio.dart, playback_diagnostics.dart, playback_port.dart and web_player.dart); source.tgz SHA-256 is b2ef18a72c98b3145c21881bf7ef00427a476cb3f1d1a14ab22c740260a6c11d.

## Worktrees and private local files

October 5 supply integrity: commits 1873720/e6cae47, local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261005-supply-integrity, remote /home/ubuntu/neatie-aws-20261005-supply-integrity. Five backend modules only; archive SHA-256 20b745837c3a95048a64f4def47c6db1eb3e67040c0f82eb9bd332da7d26f29d. Deployment completed 2026-10-05T04:18:33Z after a consistent online SQLite/runtime backup at /var/backups/neatie/pre-supply-integrity-20261005/runtime/neatie-runtime-20261005T041022Z.tar.gz (303,200,175 bytes). The worker was briefly stopped to let the busy backup finish; API/web remained available and the worker was recreated normally. All five source hashes matched. API/worker were rebuilt with all four overlays; all six services run, API/browser/token health passes, public HTTPS passes, and web bundle/master cookies are unchanged.

Source/image rollback: /var/backups/neatie/pre-supply-integrity-20261005/code.tgz and rollback.sh, plus neatie-api:pre-supply-integrity-20261005 and neatie-recommendation-worker:pre-supply-integrity-20261005 image tags. The guarded script checks the release path, restores the five source modules and prior API/worker images, then recreates only those two services with all overlays. It does not overwrite runtime. Runtime backup is retained separately; no full restore or live rollback was performed.

The da6d34b follow-up is staged at C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261005-supply-followup and /home/ubuntu/neatie-aws-20261005-supply-followup. Two backend modules only; archive SHA-256 4ee99d2e1ab89855a3d6458d354d65a003cd996cc3ad600488c8b4a778eb9347. Deployment completed 2026-10-05T04:41:50Z; both source hashes, API/worker restart, all six services and public HTTPS passed, with web bundle/master cookies unchanged. Source/image rollback is under /var/backups/neatie/pre-supply-followup-20261005, using corresponding pre-supply-followup-20261005 image tags and all four overlays. This schema-compatible follow-up retains the just-created consistent runtime backup instead of duplicating it. Fresh source/worker results are in CURRENT_STATUS; no frontend/config/private/runtime files were uploaded and no live rollback was required.

The f46c52b radio mix-slot follow-up is staged at C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261005-radio-budget and /home/ubuntu/neatie-aws-20261005-radio-budget. One backend module only; archive SHA-256 7a426ee87550df2884867c628478f98394ca92404f8ce4cd864a8c8428bc2b11. Deployment completed 2026-10-05T04:54:07Z. Source hash, API/worker restart with all four overlays, six running services, health/public HTTPS and unchanged web bundle/master cookies passed. Source/image rollback is /var/backups/neatie/pre-radio-budget-20261005 with corresponding pre-radio-budget-20261005 image tags. The recent consistent runtime backup remains retained; no schema/config/runtime/private/frontend replacement or live rollback was performed.

October 5 refinement: local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-refined-20261005; remote /home/ubuntu/neatie-refined-20261005. `refined.tgz` SHA-256 is 88968edc89f9dc862aa6154fc025838a1d44ddcd52eb80160380197501a67056. All 61 frontend source/assets/bundle manifest hashes and both public web bundle hashes matched. Promotion completed 2026-10-05T02:57:35Z; only web-preview was recreated and all six services run. API/worker/runtime stayed intact, and no backend or private files were packaged.

The earlier refinement rollback retains 2026-10-05-editorial at `/opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-refinement-20261005` and prior frontend source at `/var/backups/neatie/pre-refinement-20261005/source.tgz`. Git tag `neatie-web-before-refinement-20261005` points to df38921. Run on the VM:

```bash
sudo bash /var/backups/neatie/pre-refinement-20261005/rollback-web.sh
```

This guarded script verifies current/previous bundle hashes and release path, preserves the withdrawn bundle, restores previous frontend source/static files and recreates only web-preview. It leaves runtime and hostname aliases unchanged. It was syntax checked; actual rollback was not performed. The earlier online runtime backup below remains retained; no second runtime backup was needed for this frontend-only promotion. Public Chromium verified both hostname hashes, the icon, desktop Home/Search/account controls and 390px account layout, with one audio element and zero page errors; this does not establish completed sign-in or real iPhone playback.

The user registered `neatie.duckdns.org` and set its IPv4 to 13.236.9.131. DNS and HTTPS for both new/old web addresses passed. `AURALIS_WEB_HOST` in protected deploy.env now contains both hostnames separated by a comma; Caddy's existing placeholder accepts that host list. Caddy was validated then recreated separately for the alias, with the previous private deploy.env and gateway config retained under `/var/backups/neatie/domain-duckdns-20261005/`. No DuckDNS token was read or committed and no updater was installed. [DuckDNS](https://www.duckdns.org/about.jsp) provides the free hostname mapping; its account remains user-managed.

The API and compiled API origin remain https://13-236-9-131.sslip.io/. The user confirmed Supabase redirect URLs `https://neatie.duckdns.org` and `https://neatie.duckdns.org/**`, retaining existing entries. New-origin login must be tested; old-origin guest/history/queue/session storage remains on the previous address. Do not silently redirect the old address or claim local state migration. DNS branding does not establish a stable EC2 public IP: after an IP change, update the DuckDNS record and assess the IP-based API origin, gateway, bundle and callbacks before resuming. Router IP changes still require only the SSH security-group source update.

### Earlier quiet minimal checkpoint

October 5 quiet minimal release: local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-editorial-20261005; remote /home/ubuntu/neatie-editorial-20261005. `editorial.tgz` SHA-256 is 348b8bf887c20b4e0ca0087871e5dad122332cef18d7ddc8ee8397c36117327c. The manifest has 56 frontend source/assets/bundle hashes; tests, runtime, docs and private files were excluded. Promotion completed 2026-10-05T01:52:48Z after an online runtime backup. Only web-preview was recreated; API/worker uptimes were preserved and all six services run. Public HTTPS main.dart.js matches the current table hash.

Rollback retains the previous 2026-10-04-home-presentation bundle at `/opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-editorial-20261005`, prior frontend source at `/var/backups/neatie/pre-editorial-20261005/source.tgz`, and runtime backup at `/var/backups/neatie/pre-editorial-20261005/runtime/neatie-runtime-20261005T014553Z.tar.gz`. Source tag `neatie-web-before-editorial-20261005` points to f94103d. On the VM, run:

```bash
sudo bash /var/backups/neatie/pre-editorial-20261005/rollback-web.sh
```

The script checks the expected current/previous bundle hashes and release path, preserves the withdrawn bundle, restores prior frontend source/static assets, recreates only web-preview and verifies the old public hash. It leaves current runtime data untouched. It was syntax checked; an actual rollback was not performed. Reassess the guard before using it after a later release.

Main/Android: C:/Users/ADMIN/Documents/GitHub/personal-music-player, develop, committed e720709.
Web/backend source: C:/Users/ADMIN/Documents/GitHub/personal-music-player-web, codex/web-app, application checkpoint f46c52b. H01–H14, album transport, frontend/refinement and fresh supply corrections are committed; tests/runtime/private files remain excluded. Dated hash manifests identify targeted releases independently of later commits. H09–H14 and the October 5 redesign/refinement were web-only releases; the separate hostname alias change recreated only Caddy. The supply releases above rebuild only API/worker, with no runtime replacement or cloud-plan change.

Main-only unreleased playlist files: app/lib/logic/playlist_provider.dart, playlist_sync_delta.dart and app/test/playlist_sync_delta_test.dart. Neither branch HEAD captures all current work; choose the owning tree and preserve unrelated changes.

| Private/local path | Purpose |
| --- | --- |
| C:/Users/ADMIN/Documents/NeatieSecrets/neatie-aws.pem | AWS SSH private key; restricted Windows owner permissions |
| C:/Users/ADMIN/Documents/NeatieSecrets/neatie-aws-known-hosts | Pinned AWS SSH host identity |
| C:/Users/ADMIN/Documents/NeatieSecrets/ssh-key-2026-08-21.key | Stopped Oracle private SSH key |
| Same path plus .pub | Oracle public key, not the private key |
| C:/Users/ADMIN/Documents/NeatieSecrets/www/.youtube.com/_cookies(1).txt | Original supplied cookie file; age/validity not guaranteed |
| C:/Users/ADMIN/Documents/NeatieSecrets/Backups/ | Private off-host archives and verification reports |
| Each worktree's .env | Protected local config; do not compile it wholesale into web |
| C:/Users/ADMIN/AppData/Local/Temp/neatie-web-public-config.json | Temporary browser build config: ONLY public SUPABASE_URL/SUPABASE_ANON_KEY |
| C:/Users/ADMIN/flutter/bin/cache/dart-sdk/bin/dart.exe | Cached Dart executable |
| C:/Users/ADMIN/flutter/bin/cache/flutter_tools.snapshot | Direct Flutter entry point avoiding failing Git auto-fetch |
| C:/Users/ADMIN/AppData/Local/Programs/Python/Python311/python.exe | Verification Python |

AWS SSH (read/write scope must match the authorized task):

```powershell
ssh -i "C:/Users/ADMIN/Documents/NeatieSecrets/neatie-aws.pem" -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="C:/Users/ADMIN/Documents/NeatieSecrets/neatie-aws-known-hosts" ubuntu@13.236.9.131
```

SSH timeout alone does not establish host loss. The user's public IPv4 /32 changes; a local 192.168.x.x address is not an inbound source replacement. Do not disable pinned host checking to bypass a changed identity.

## Services and deployment boundaries

### October 8 storage rollout, recovery and maintenance

Serving backend source is 6c6c0bf, including earlier source cleanup and the 8761a4b obsolete-helper retirement. Reader-first rollout completed October 6 04:37:26 UTC; the interrupted initial conversion was completed on October 8 local date (2026-10-08T00:26:23Z). At that backend-only rollout the frontend remained 2026-10-05-refined/e20059394b46f753ef3e21f38e95f0ecbe6455e4c22cd27b771cdaf696e51b1a; the later current frontend deployment is recorded above. API/worker images build from restricted context; 114 public source hashes match, 2,601,205 source bytes, archive SHA-256 2c0063adfd73d5d006b08d3bcf4c7d57b1e9662ddb3e77f11459f5728f402632. Stage: /home/ubuntu/neatie-storage-20261006; local public source stage C:/Users/ADMIN/AppData/Local/Temp/neatie-storage-20261006.

NEATIE_COMPACT_INVENTORY_WRITES=true in the protected backend environment applies to both API and worker; the application default stays false. Compatible reads cover legacy raw/v1/v2. Writer configuration alone cannot make old images read existing compact rows. Raw SQL JSON paths into pools/cards are no longer storage-compatible: use decoded logical payloads. Do not print configuration or payloads in diagnostics.

Recovery/checkpoint paths:
- /var/backups/neatie/pre-storage-20261006/code.tgz, retired-candidate-expansion.py, protected backend.env, rollback-compatible.sh, rollback-legacy.sh.
- Compatible images neatie-api:storage-reader-20261006 and neatie-recommendation-worker:storage-reader-20261006; legacy images neatie-api:pre-storage-20261006 and worker equivalent.
- Complete database recovery copies in pre-storage-20261006/runtime and pre-storage-20261008/runtime: recommendation_store.sqlite.gz and assistant_memory.sqlite.gz. Both fresh copies pass full quick_check; gzip full-byte/hash recovery passes before removing only their new raw duplicate copies. Fresh compressed pair: 832,868,236 bytes. Earlier archives/images/config/cookies are retained.
- pre-storage-20261008/ contains integrity-passed.json, conversion.jsonl, compaction-result.json, compressed-backup-manifest.json, aggregate-final-audit.json, rollback-proof.json and complete.json, all within protected on-host directories. These are not an off-host backup or full config/auth/Caddy restore.
- Durable resumed job /home/ubuntu/neatie-storage-20261006/neatie-resume-storage-20261008.py; aggregate job log resume-20261008.log. It holds a maintenance lock, restores services on failure and survives SSH/chat interruption.

Maintenance tool: /opt/neatie/current/deploy/production/compact_runtime.py. --mode audit is read-only; --mode compact --apply and --mode expand --apply require compatible readers and a verified current backup. All updates use original-text compare-and-set and preserve immutable envelope hashes/row metadata; stop writers for an offline full conversion/recovery. No snapshot/model/acquisition rows are deleted. The completed SQLite VACUUM ran with API/worker stopped, then both restarted with all four overlays; physical file **6,643,994,624 to 1,570,684,928 bytes (76.36% smaller)**, full quick_check passes, zero missing artifact references. Normal worker growth is separate.

Compatible rollback: sudo bash /var/backups/neatie/pre-storage-20261006/rollback-compatible.sh disables future compact writes, retags compatible images and recreates only API/worker with compose.yml, compose.web.yml, compose.cookies.yml and compose.browser-audio.yml. This was exercised against compact rows, then both services were re-enabled/restarted and cold hashes/parsers passed. Preserve the cookie/browser/token services, private mounts, frontend bundle and origins.

Cold proof reads use a complete SQLite backup into protected scratch, closed before network-disabled immutable access. Never use immutable=1 against the serving database with a live WAL; the original direct read-only mount probe failed and was corrected. No private payload leaves the VM; probe output is aggregate counts/validity only.

Legacy rollback first disables future compact writes with the compatible rollback, then requires stopping API/worker, running --mode expand --apply with the compatible tool, checking no compact envelopes remain, and using rollback-legacy.sh. That script rejects compact rows; it must not restore old images merely because future writes are off. Four real-record expanded recovery and synthetic complete-row rollback pass; a complete live legacy rollback/full system restore was not performed. Restoring a whole older DB can discard newer user activity: use isolated restoration and a current backup rather than blind file replacement.

Main's older backend/local historical runtime is untouched and cannot consume new compact rows. Current off-host refresh remains O04; full newer archive/config/service restoration and external Supabase/R2 recovery remain O05. Do not prune old models, whole snapshots, acquisition recovery, legacy archives or rollback images based on this lossless conversion.

### October 5 hosted storage/retention audit — no AWS deletions

Read-only host inventory: approximately 37.70 GiB disk capacity, 15.02 GiB used, 22.67 GiB available; runtime 3.49 GiB, downloads empty, /var/backups/neatie 1.44 GiB, /home/ubuntu completed stages approximately 284.7 MiB, /opt/neatie/releases approximately 174.4 MiB. Current and three older static bundles account for approximately 170.6 MiB of the release tree. Docker reports 25 images/7.044 GB (303.2 MB reclaimable) and 42 build-cache entries/5.499 GB (1.678 GB reclaimable); layer/cache figures overlap and are not additive. Current service logs already rotate; certificate volumes are small and required.

The recommendation SQLite file is 3,750,203,392 bytes at this checkpoint, with only 31,428,608 free bytes. Large allocations are retained candidate/radio snapshots, model versions and mutable inventories, not downloaded music. KNOWN_ISSUES owns exact aggregate table/field counts and all shrink candidates. Bounded metadata audits found no conservative beyond-three-day snapshot/artifact deletion set; no rows/images/backups were removed. The full page scan was stopped after obtaining aggregate allocation to release its long read; subsequent metadata queries were time-bounded. A source/serializer retention change needs focused reference, restart, lease and detail tests before runtime pruning.

Existing runtime_backup.py retains 14 days only for destination-root neatie-runtime-*.tar.gz. Three daily archives currently total 462,030,095 bytes. Nested pre-release runtime archives and neatie-aws-migration-* are outside that glob and need a separate retention decision. Preserve current web/backend source, static bundle and Docker rollback targets listed here; preserve the consistent pre-supply runtime archive. Stage cleanup must check every rollback-script reference first. Keep at least one verified off-host backup, and complete a full restore test before retiring the last older recovery copy. Backups contain private state: store them outside source and never print values.

Logical pruning allows SQLite free-page reuse; physical shrinking needs a scheduled checked new database copy/compaction and coordinated writer pause, with a current consistent backup and rollback. Never remove live SQLite sidecars, replace runtime with an old test DB, prune active images/certificate volumes or run blanket docker system prune -a. Keep scope/history/proofs/cursors/backoff and immutable active/ready dependencies. This audit does not authorize deletion or external cloud-storage cleanup.

The subsequent user-authorized **local** cleanup removed 2,247,332,665 logical bytes/3,655 files from the two worktrees. It retained app/build/web in web, all main core_native build directories (including release-check evidence), package configuration, local runtime, venv, latency runtime and every private backup. Seventy-two web/native evidence hashes matched before/after; local runtime sizes/timestamps matched. Generated debug/test outputs, compiler/hook caches, project Gradle cache, Python bytecode, ended pytest temporaries and six unused PNG copies were removed. Pytest links were validated inside .pytest_tmp and unlinked before recursive deletion. Manifests are at C:/Users/ADMIN/AppData/Local/Temp/neatie-safe-cleanup-20261005.json and neatie-safe-pytest-cleanup-20261005.json. Rebuild caches on demand; no AWS files, images, rows or services were changed. Remaining runtime pruning still requires the retention/restore gates above.

Further 13:54–14:13 UTC runtime reads used SQLite mode=ro/query_only with per-query deadlines, returning counts, sizes and equality flags only. No rows, services, images or backups changed. Proposed model retention protects active rows, newest 24 versions, current-feature and attribution references; metadata-only model_metrics references do not alone require historical full blobs. A 14-day simulation identifies 2,784 old blobs/335,854,803 logical bytes, but remains **unverified for live pruning** pending all retained payload/rollback dependencies and writer/loader/reporting/restart checks. Preserve IDs/signatures/metrics, chosen recovery versions and a verified restore-capable backup. Equal source signatures do not prove identical models. No snapshots/artifacts pass the three-day fallback guard. Latest free pages were 36.74 MiB and change during normal work; no VACUUM/compaction ran. KNOWN_ISSUES owns codec/source trial evidence. C:/Users/ADMIN/AppData/Local/Temp/neatie-source-retirement-trial-20261005 contains public source and synthetic tests only; protected backups remain separate.

Services: neatie-api-1, neatie-recommendation-worker-1, neatie-browser-audio-1, neatie-pot-provider-1, neatie-web-preview-1, neatie-caddy-1.

Compose project neatie; working directory /opt/neatie/current/deploy/production. Use sudo and all four overlays: compose.yml + compose.web.yml + compose.cookies.yml + compose.browser-audio.yml, deployment env /opt/neatie/shared/deploy.env. Protected backend env is not a public build config.

Caddyfile.preview is outer HTTPS; Caddyfile.web is inner static/API gateway. Named Caddy data/config volumes preserve certificates. Live cookies mount: /var/lib/neatie/secrets/youtube-cookies.txt. The gateway forwards existing search/related/prepare/playback/recommendation/detail contracts and POST search_interaction, interaction_event plus history_seed. Do not expose arbitrary administration routes.

October 4 album transport audit reproduced yt-dlp save-back to the read-only cookie mount, masked as stream_failed, and missing worker token-provider/browser-audio settings. The subsequent correction is deployed: preserve the master mount as read-only, load a fresh extraction-owned in-memory cookie jar without save-back, align AURALIS_YTDLP_JS_RUNTIME/AURALIS_YTDLP_PO_PROVIDER_URL and healthy dependencies, and supply existing AURALIS_BROWSER_AUDIO_URL to both API and worker. Recommendation verification passes background=True to retain existing bounded capture priority. Missing worker JS-runtime had defaulted to the present node binary; it was not independently the failing boundary. The deployed worker's direct extraction/media preflight succeeded in 7.34 seconds with master cookies unchanged. Full album publication/open/play remains unaccepted; see KNOWN_ISSUES and H04.

Replacing a bind-mounted Caddyfile via tar can leave the container on the old inode: September 26 reload alone retained old routes. Recreate the affected gateway to remount a replaced config; verify routes. September 28 initial packaging was owner-only/unreadable by the non-root service user; rollback succeeded, a+rX staged source fixed startup. Preserve readable/traversable permissions.

The checked-in backend-production-deploy workflow is Oracle-targeted; it is not automatically configured for this AWS host. Do not copy obsolete OCI variables or dispatch deployment as part of documentation work. Keep state/cookies/config outside source releases and preserve mounts during upgrades.

## AWS restore and release integrity

September 20 archive was restored on AWS October 3. Only runtime SQLite, backend env and cookies were restored; latest local source, browser-audio, web/gateway were deployed separately. Supabase/R2 were reused; September 21 onward Oracle runtime was not retrieved. Both assistant_memory.sqlite and recommendation_store.sqlite passed quick_check before startup. API/worker restart retained state.

Local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261003; remote /home/ubuntu/neatie-aws-20261003. Diagnostics/staging paths are not source authority.

| Release artifact | SHA-256 |
| --- | --- |
| Initial AWS source upload | a3256a9dd5252048e49733eff9742176f2fc24ead852251b7c5feb38187eed7d |
| Initial AWS October 1 web bundle (superseded) | fcbfb0ef30d19deca45bed9f63f3b3e4f86742d68790b905b970b087ff757bc4 |
| October 3 history/Search first targeted upload | cfc85c9f5fe0a140ecc9173a24c3a9e07ced3de4898ef2eecae6d898ca399713 |
| October 3 history/Search bundle (superseded) | 3924d5579a73175f8c97d683fabbe31ede05f2c51bafd7a31f057cdae8025a92 |
| October 4 H01–H04 targeted upload | b68e8ad81299b0562ed9d4b5990226f1ce5af180cb8fce3be15d0af5479f8667 |
| October 4 H01–H04 web bundle (superseded) | 2283cf0d3f7b56586eb22433df2c9e04ae8411d001239a903ba3b2af81c46789 |
| October 4 H05–H08 targeted upload | a83d732d2f64dd0a285591bbdf97acd89163227264e771833573461ca1946928 |
| October 4 H05–H08 web bundle (superseded) | d2cf10bc1351f9932f3d2bd7cc336eef754932dca57ccc9da457bf309070277d |
| October 4 H09–H14 targeted upload | 6dd85d9b3d911a5c287dbf3bc888c77264d7fd696997c6589662d864d1fe20e2 |
| October 4 H09–H14 web bundle (retained for rollback) | 306ffac03c6f9281474bedc02077c7a5aa77e9f3c312a9de2d69441b7227d204 |
| Current October 5 quiet minimal web bundle | 580d9058a3bd68bb80ec0b5614ccf2f6948e2ef75a20149ad44187acafc1a893 |

October 4 stage: C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261004 and /home/ubuntu/neatie-aws-20261004. home-artwork.tgz contains nine backend modules, five web source files and the release web bundle; tests/docs/private files were excluded. manifest.json records all 15 source/bundle hashes, verified after remote extraction. Compilation used only public Supabase configuration plus the existing AWS API origin. Deployment retained runtime/config/cookie/certificate mounts and used all four overlays. A guarded deployment script restores prior code/web/images on failure; no rollback was needed. All six services and public HTTPS/hash were verified. H05–H08 are not included in this artifact.

H05–H08 deployed stage: C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261004-radio and /home/ubuntu/neatie-aws-20261004-radio. album-radio.tgz/hash and bundle/hash are recorded above; label `2026-10-04-album-radio`. Explicit archive allowlist contains six backend modules, web_app.dart and generated web output; no tests/docs/private files. Eight manifest hashes matched after extraction. The guarded script retained pre-album-radio-20261004 source/web/images and online runtime backup, rebuilt API/worker with all four overlays and recreated web-preview. No rollback was needed; public build/hash/origin, six running services and configured health checks passed. Non-sensitive aggregate supply/freshness audits ran under user authorization; sensitive access still requires permission. No post-deploy account artifact had been generated at audit time; queued work retains backoff.

SSH recovery: the user updated only port 22's source to My IP in neatie-web. AWS's My IP fills the current local network's public IPv4 /32; repeat when that address changes. The server's 13.236.9.131 address was unchanged. HTTP/HTTPS rules were retained.

### AWS rollback checkpoints

- October 4 album transport: /var/backups/neatie/pre-album-transport-20261004/code.tgz; images neatie-api:pre-album-transport-20261004 and neatie-recommendation-worker:pre-album-transport-20261004. Online SQLite backup /var/backups/neatie/pre-album-transport-20261004/runtime/neatie-runtime-20261004T072112Z.tar.gz; backup/quick checks passed, not off-host/full-restore tested.
- Local stage C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261004-album-transport; remote /home/ubuntu/neatie-aws-20261004-album-transport. Explicit archive allowlist contains stream_core_runtime.py, source_registry.py and compose.yml/compose.browser-audio.yml only; no tests/docs/private files. album-transport.tgz SHA-256 81aadaedc0311beaa25ae933cf8309bc7fe9c17551c5f8daf347d8d15fda55cc; all four manifest hashes matched. Guarded deployment rebuilt/recreated API/worker with all four overlays, preserving master cookies, runtime, auth/origins and web bundle. All services/health checks, merged worker/API transport parity and public HTTPS passed. No rollback was needed. Completed 2026-10-04T07:22:20Z; web build/hash remain the H09–H14 values above.

- October 4 H09–H14: /var/backups/neatie/pre-home-presentation-20261004/code-web.tgz and missing-source.json; previous static directory /opt/neatie/releases/aws-20261003-oct1/app/build/web.pre-home-presentation-20261004. Guarded deployment restores the old web/source on failure and recreates web-preview with all four overlays. No image tags needed because API/worker were unchanged.
- Consistent pre-H09–H14 runtime: /var/backups/neatie/pre-home-presentation-20261004/runtime/neatie-runtime-20261004T064446Z.tar.gz. Online SQLite backup/quick checks passed; not downloaded or full-restore tested. Local/remote stage: C:/Users/ADMIN/AppData/Local/Temp/neatie-aws-20261004-home and /home/ubuntu/neatie-aws-20261004-home. Archive allowlist includes six web sources and compiled output; no tests/docs/private files. Seven source/bundle hashes and public HTTPS/build/origin passed; only web-preview was recreated. No rollback was needed. Completed 06:45:18 UTC.

- October 4 H05–H08: /var/backups/neatie/pre-album-radio-20261004/code-web.tgz, images neatie-api:pre-album-radio-20261004 and neatie-recommendation-worker:pre-album-radio-20261004.
- Consistent pre-H05–H08 runtime: /var/backups/neatie/pre-album-radio-20261004/runtime/neatie-runtime-20261004T052207Z.tar.gz. Online SQLite backup/quick checks passed; not downloaded or full-restore tested.
- October 4: /var/backups/neatie/pre-home-artwork-20261004/code-web.tgz, images neatie-api:pre-home-artwork-20261004 and neatie-recommendation-worker:pre-home-artwork-20261004.
- Consistent pre-deploy runtime: /var/backups/neatie/pre-home-artwork-20261004/runtime/neatie-runtime-20261004T040955Z.tar.gz. SQLite online backup/quick checks passed; this archive has not been downloaded or full-restore tested.

- /var/backups/neatie/pre-history-search-20261003/code-web.tgz
- /var/backups/neatie/pre-initial-retry-20261003/api.py
- /var/backups/neatie/pre-mix-reservoir-20261003/ranking.py
- /var/backups/neatie/pre-history-admission-20261003/{admission.py,bundles.py}

Matching images neatie-api:pre-<stage>-20261003 and neatie-recommendation-worker:pre-<stage>-20261003, stage history-search, initial-retry, mix-reservoir or history-admission. API/worker were rebuilt with existing overlays and web gateway recreated; mounts/env retained. No runtime replacement or cloud-plan change was performed in that follow-up.

## Backups and restore limits

Daily consistent runtime timer is active. Existing runtime_backup.py uses SQLite online backup; individual databases are consistent, not one simultaneous transaction across all stores. On-host retention alone is insufficient for host loss. Export off-host after later changes; archives include credentials/cookies/certificate private data, so keep outside Git/private. Encryption at rest was not claimed.

### Newer AWS archive — integrity verified, full restore untested

- Server /var/backups/neatie/neatie-aws-migration-20261003T121109Z.tar.gz; downloaded C:/Users/ADMIN/Documents/NeatieSecrets/Backups/neatie-aws-migration-20261003T121109Z.tar.gz.
- 92,477,791 bytes; SHA-256 6903b8ef70d10b2152665ceb5f498bcc4b93b7240cd0c8b59c59c9c220039dd3.
- Local/server hashes match; 272 archive paths validated; both extracted SQLite databases passed quick_check. Report is the archive path plus .verification.json.
- Includes runtime snapshots, current release/config, cookies/downloads and Caddy volumes. Excludes external Supabase/R2, Docker images and OS.
- Predates the latest history/Search fixes. Source/image checkpoints above preserve preceding releases. Full restoration of this archive is not tested.

### September 20 Oracle archive — used for AWS restoration

- Local C:/Users/ADMIN/Documents/NeatieSecrets/Backups/neatie-migration-20260920T084746Z.tar.gz and same path plus .verification.json.
- Server /var/backups/neatie/neatie-migration-20260920T084746Z.tar.gz; private transfer /home/ubuntu/neatie-backup-transfer/neatie-migration-20260920T084746Z.tar.gz.
- Created 08:47:46 UTC, 92,790,406 bytes, 410 members; SHA-256 4468c2d93ebf26d826a94642982ffc18b4388755fee723f4882005c08af4c6f3. Local/server hash and two SQLite quick_checks passed.
- Contents snapshot/var/lib/neatie; opt/neatie release/config/web; snapshot/deployed-api.tar and deployed-browser.tar from running containers; docker-volumes/neatie_caddy_data and neatie_caddy_config; snapshot/manifest.json.
- Excludes external Supabase/remote objects, full OS/image export, PC-only files and later Oracle activity. The x86 AWS restore was tested; ARM compatibility and complete recovery of later Oracle activity were not.

### Restore procedure boundaries

Use an isolated restore test for O05 before replacing live data. The helper validates paths/databases and retains pre-restore state for rollback. A planned production restore requires a maintenance window, stopping API/worker with the same environment/overlays, validating restored ownership/config, then restarting the complete stack. Do not run an old one-overlay down/up snippet against the current six-service deployment.

Cloud auth/library tables library_tracks, playlists, playlist_tracks and R2 bytes are external to VM archives; reused cloud services are not proven independently backed up by these files.

## Authentication and origins

User confirmed AWS redirects saved:
- https://preview.13.236.9.131.sslip.io
- https://preview.13.236.9.131.sslip.io/**

Retain Android ebb://login-callback and ebb://login-callback/. Older Oracle preview redirects may remain for historical/device compatibility. Add new exact origin/callbacks before testing any hostname move. New browser origin requires fresh login; old-origin local guest history/queue/session data does not migrate automatically.

Email/Google enabled; GitHub remains hidden/disabled unless explicitly configured. Public browser SUPABASE_ANON_KEY is distinct from backend/service-role secrets. Ordinary login is observed, full recovery/Google/isolation acceptance remains in A01–A04. WEB_PLAYLIST_WRITES=false.

## Stopped Oracle and historical recovery paths

Former VM neatie-api-1, IPv4 168.107.91.109/private 10.0.0.145, VM.Standard.E5.Flex, 1 OCPU/8 GB, x86_64 Ubuntu 24.04, Singapore AD-1/FD-3, neatie-vcn/public subnet. Original image Canonical-Ubuntu-24.04-2026.06.29-0. Last pre-stop check September 23: API/browser/token healthy, worker/Caddy/web running. It is not the current serving host.

Account-specific email said trial expired September 20 01:41 UTC and data retrievable through October 19 01:41 UTC / 08:41 Vietnam. This is not a guaranteed E5 uptime SLA. Stopped disk may retain September 21 onward data; recovery is O06, not authorization to restart/delete.

A1 attempted name neatie-free-1, Ubuntu 24.04 ARM (earlier planned image build 2026.08.25-0; later screenshots differ), 2 OCPU/12 GB and 1 OCPU/6 GB attempts both unavailable in offered AD-1. Earlier quota usage 0/2 cores and 0/12 GB was not physical capacity. No allocated IP or saved stack was confirmed; a stack does not reserve capacity or auto-retry. Old boot UI default 46.6 GB, later custom 50 GB/10 VPU screenshots; storage estimates are not blanket proof of zero billing. Recheck actual tenancy allowance/total retained volumes for a future move; ARM images/native dependencies are untested.

Historical Oracle source symlink /opt/neatie/current -> /opt/neatie/releases/web-preview-20260911 (directory date not serving build date); same runtime/env/cookie/Caddy-volume conventions as above. Old endpoints https://preview.168.107.91.109.sslip.io/ and https://168-107-91-109.sslip.io/ are historical. No preview passkey was required.

| Historical rollback/stage | Retained location / evidence |
| --- | --- |
| September 18 playback | /var/backups/neatie/pre-playback-validation-20260918.tgz; neatie-api:pre-playback-validation-20260918 |
| September 20 web | /var/backups/neatie/pre-web-client-20260920.tgz; web hash 443f55568a7577c386bc72275b90ba158c7bb399301be73aa411a96e9d705f73 |
| September 24 catalog/Home | /var/backups/neatie/pre-catalog-web-20260924-verified.tgz; neatie-api:pre-home-fix-20260924 and worker equivalent; web hash e6240851c99a7cf298307f99cd65f8c456b023d7144236ee0cf800f7165dcad7 |
| September 26 reliability | /var/backups/neatie/pre-reliability-20260926/web.tgz plus backend copies; neatie-api:pre-reliability-20260926 and worker equivalent; uploaded SHA bf8974a31d6dba5e17c0f413e76f350abac1740ac8454f74e4570f91fff3a17a; web hash aad0d76e26437d9ddc2e0d09eb86f9bf7b959604374d674dacdd0f8090954b28 |
| September 28 Home/Search | /var/backups/neatie/pre-home-search-20260927/web.tgz plus code/api.log/worker.log; neatie-api:pre-home-search-20260927 and worker equivalent; web hash 7071d704f840a0b3c7586bc6c55aa1e60ef47c31546d96087b5fd6dc08cc7b1a |
| September 29 guest | /var/backups/neatie/pre-home-guest-20260929; neatie-api:pre-home-guest-20260929 and worker equivalent; web hash 912db6b319055747d380eafbfdd9cec645c569fa8c6d87be384eea9b92701b60 |

Historical local stages under C:/Users/ADMIN/AppData/Local/Temp: neatie-reliability-20260926 (script neatie-reliability-deploy.sh), neatie-home-search-20260927 (neatie-home-search-deploy.sh), neatie-home-guest-20260929 (deployment script in directory). Remote /home/ubuntu has matching stage directory names. Paths are recorded, not newly checked or guaranteed retained forever.

## Hosting research retained as dated leads, not current offers

October 3 research preceded AWS deployment. User has university email, Azure student verification failed and no continuously powered spare PC. No option was verified to provide permanent reliable free hosting of the complete stack. Do not create accounts, convert plans or rotate identities to bypass eligibility as part of documentation.

The API/worker share live SQLite and should stay together; managed Postgres/object storage is not a drop-in filesystem replacement. Browser audio needs Chromium/Playwright/ffmpeg plus Node PO provider and outbound network. A configured 2 GB browser ceiling/512 MB shared memory is not measured minimum use. Static Pages hosting can move only the frontend; separate origin requires CORS/artwork/gateway/Supabase checks. Object storage is for bounded bytes/backups, never mounted live SQLite.

| Lead / dated constraint | Evidence and remaining condition |
| --- | --- |
| Azure Students | Previously advertised $100/year and first-year 750-hour B1s/B2pts_v2/B2ats_v2 allowances; annual credit renewal is not compute-allowance renewal. B2ats_v2 is 1 GiB/burst CPU. Signup failed for user; eligibility, outbound IP/disk cost and exact credit protection require recheck. [Eligibility](https://learn.microsoft.com/en-us/azure/education-hub/about-azure-for-students), [service allowances](https://azure.microsoft.com/en-us/free/students/), [sizes](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/basv2-series), [FAQ](https://learn.microsoft.com/en-us/azure/education-hub/faq) |
| Oracle E2 Micro / A1 | Two E2 Micro nodes were a potential ongoing allowance, each 1 GB / 1/8 OCPU; capacity/performance/reclamation unknown. Prior 200 GB combined-volume guidance must include retained disks. A1 attempts failed. [Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [expiry policy](https://docs.oracle.com/en-us/iaas/Content/GSG/Tasks/signingup_topic-What_Happens_When_the_Promotion_Expires.htm) |
| Azure startup | Dated no-investor offer $1,000/90 days, possible $4,000/180 days after business verification. Genuine business/new-customer eligibility required; subscription expiry/payment behavior varies. [FAQ](https://learn.microsoft.com/en-us/startups/microsoft-for-startups/mfs-faqs), [activation](https://learn.microsoft.com/en-us/startups/build/azure-getting-started/activate) |
| AWS Free Plan | User screenshot showed $100/183 days, expiry April 3, 2027; credit may exhaust earlier. Dated offer up to another $100 through specified activities, no automatic six-month hosting guarantee. No paid upgrade was performed. [FAQ](https://aws.amazon.com/free/free-tier-faqs/) |
| GitHub Education / Heroku | Dated $13/month for 24 months, no rollover/renewal; Basic $7/512 MB, separate ephemeral dyno filesystems conflict with shared SQLite. Card verification required; old signup text differed. [Program](https://help.heroku.com/Z3RHNRHD/how-does-the-heroku-for-github-students-program-work), [sizes](https://devcenter.heroku.com/articles/dyno-sizes), [dynos](https://devcenter.heroku.com/articles/dynos), [signup](https://help.heroku.com/MV88YDXQ/how-do-i-sign-up-for-the-heroku-github-student-program), [Education](https://github.com/education/students), [Pack](https://education.github.com/pack) |
| Northflank | Dated sandbox two services/database/two cron jobs; precise free RAM/volumes/audio egress and zero-spend protection unresolved; payment method required, not production assurance. [Pricing](https://northflank.com/pricing), [billing](https://northflank.com/docs/v1/application/billing/pricing-on-northflank) |
| University VM | Possible institution-approved 1–2 vCPU/4–8 GB/40–50 GB Linux project VM with Docker, public HTTPS and outbound access; proposed resources, no entitlement/allocation established |
| Pages/R2 components | Dated Pages 500 builds/month, 20,000 files, 25 MiB/file; R2 Standard 10 GB-month/1m Class A/10m Class B and direct egress allowance; overage billable. [Pages](https://developers.cloudflare.com/pages/platform/limits/), [R2](https://developers.cloudflare.com/r2/pricing/). Audio through Tunnel is subject to [delivery terms](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/delivering-videos-with-cloudflare/), not unlimited free media transport |
| Poor direct migrations | Render sleep/no persistent free disk/expiring free DB; Koyeb 512 MB/0.1 vCPU/no worker-volume/idle sleep; Fly two runtime hours/seven days; Railway $1 monthly after trial; new Hugging Face compute creation/payment constraints. [Render](https://render.com/docs/free), [Koyeb](https://www.koyeb.com/docs/reference/instances), [Fly](https://docs.fly.io/about/free-trial), [Railway](https://blog.railway.com/p/free-plan), [Spaces](https://huggingface.co/docs/hub/en/spaces-overview) |

Split-host proposals need real resident memory/CPU/capture/concurrency/egress tests on each node (RAM is not pooled), private service networking and persistent restart/worker progress/device acceptance. Azure outbound defaults/IP charges may need explicit routing; do not add costly NAT merely to obtain outbound access. [Outbound](https://learn.microsoft.com/en-us/azure/virtual-network/ip-services/default-outbound-access), [IP pricing](https://azure.microsoft.com/en-us/pricing/details/ip-addresses/).

Historical engineering estimates excluding allocation/signup: conventional x86 restore about one working day (now completed on AWS); split setup/profiling 2–5 days, subject to provider/device failures. Old Pack articles promising DigitalOcean were not supported by the researched current listing. Recheck all offers before spending time or money.
