# Backend deployment guide

See [OPERATIONS.md](handoff/OPERATIONS.md) for local recovery, private configuration and historical hosting and rollback checkpoints.

## Deployment architecture

Caddy serves the static web gateway and proxies the private FastAPI service. The recommendation worker and PO-token helper run as separate services. Runtime SQLite, downloads and protected configuration persist outside releases. Supabase account data and R2 objects are stored externally. This stack previously ran on AWS EC2. [Replacement host sizing](handoff/OPERATIONS.md#replacement-host-sizing-and-budget)

Use `compose.yml` and `compose.web.yml` with the Neatie project environment. Keep API and token helper ports private. Preserve runtime mounts, readable permissions and a verified rollback before promotion. Replaced bind-mounted Caddy configuration may require gateway recreation. Use the matching release source and overlays when restoring a historical build.

Verify focused regressions, public build/hash/TLS, affected gateway contracts, actual playback/ranges and worker/state restart. Desktop/fixture success does not close iPhone or real-account gates. Do not execute deployment merely because this document describes it.

## Checked-in workflow: Oracle-targeted, configuration unverified

.github/workflows/backend-production-deploy.yml supports manual dispatch and develop pushes affecting backend/deployment paths. It currently expects:

- Variables: OCI_HOST, OCI_SSH_USER, AURALIS_API_HOST.
- Secrets: OCI_SSH_PRIVATE_KEY, OCI_KNOWN_HOSTS, BACKEND_ENV_B64; optional YTDLP_COOKIES_B64.
- AURALIS_PROXY_URL is the client production endpoint and must be verified separately.

The checked-in deployment workflow targets Oracle. The former AWS releases were operator-run. Review the workflow and host configuration together when a replacement is selected.

The existing export_backend_env.ps1/export_ytdlp_cookies.ps1 helpers curate protected configuration; their outputs contain secrets even when encoded. Keep values out of source/chat/logs, clear secret-bearing clipboards and preserve pinned host checking. Browser builds receive only public Supabase client configuration, never backend/service-role environments.

The deployment helper validates environment and identity, installs required Docker and security updates, builds the release, checks private and public health, and rolls back on failure. Confirm the target and the required Compose files before running it.

## Backup/restore

Daily runtime backups use SQLite's online API; individual DB consistency is not a simultaneous transaction across stores. Keep off-host copies and verify hash/path/SQLite integrity. An archive containing config/cookies/certificates is private. Refer to OPERATIONS for exact archives and exclusions.

The December 4 Linux drill verified a fresh archive and restored the 22.58 GB recommendation database in 16m 42s. It checked SQLite integrity and the archive checksum, then started the API and worker and exercised Search and local audio. A live restore needs a maintenance window, matching release and Compose overlays, validated ownership and state, and a rollback point. [Restore evidence](handoff/OPERATIONS.md#replacement-host-sizing-and-budget)
## Build a release from one commit

Use Git, Python 3.11, and Flutter 3.44.0. From the repository root, run:

```text
python tools/build_release.py --ref HEAD --output artifacts/neatie-release.tar.gz
```

The archive contains the committed source, production deployment files, and the matching compiled client at `app/build/web`. The manifest records the source commit, Flutter revisions, configuration fingerprint, and web asset checksums. Keep the previous archive and its database recovery receipt together. CI publishes a guest-mode rehearsal archive. To build an authenticated client, supply `--public-web-config` with a JSON file containing the public `SUPABASE_URL` and `SUPABASE_ANON_KEY`. Supply backend credentials through the host environment and secret mounts.
