# December 16 demand-driven production release

The GCP API and recommendation worker now run `neatie-gcp-demand:dec16-37229b` (image ID `sha256:57723a76af440bf5236ccadf132a38892ffe962f74dd5857fa22f15ac912ed07`). The gateway mounts `web.demand16-37229b`, marked `2026-12-16-demand-hls`. Public and origin main.dart.js SHA-256 is `20ce1069d725bfd8a1f5676246f3eb00e4da7d6ea956ed4bc0e7a7eb12b6039d`. The API image extends guard39 with the current Python package. The worker uses the same image with its own command. The live overlay and source Compose configuration enable demand-driven discovery and standard-only audio. HLS is primary on capable web players. Cached verified audio retains precedence. Direct AAC remains for eligible fallback. The old discovery acquisition path is disabled. Keep the previous images and static assets for rollback.

## Verification

183 backend checks and 139 Flutter checks passed. Both services started, and the public HTML, JS and HLS assets matched the release. Cached hTWKbfoikeg decoded through 278.36 seconds. HTTP 206 probes at 50% and 93% matched the complete cached file. Cold public requests for 1aokooixKIo and 1D9N4pRERhA returned Neatie HTTP 403 during source resolution after two player requests each. A diagnostic with the production extractor confirmed a YouTube sign-in / bot verification challenge for the second recording. No evidence of a media-segment 403. The shared admission database recorded the challenge. Do not treat [local benchmark results](HLS_REPLAY.md) as a production success rate. Avoid synthetic retry loops. Assess a fresh authorized user play after recovery before optimizing HLS calls.

## Rollback

Acquire the exclusive lock at `/opt/neatie/shared/neatie-playback-deploy.lock`. In `/opt/neatie/current/deploy/production`, compare the live overlay to `/opt/neatie/shared/demand16-37229b/next.yml` and stop if it differs. Restore `compose.gcp.yml.before-demand16-37229b` to `compose.gcp.yml`. With the lock held run the following command and recheck service health and the previous public JS hash.

```sh
AURALIS_API_HOST=neatie.duckdns.org docker compose -p neatie-gcp -f compose.yml -f compose.gcp.yml up -d --no-build --no-deps --wait --wait-timeout 105 api recommendation-worker web-stage
```

The prior API and worker image tags were guard39. Previous public JS hash was `1d721a11fcb53d506ee7689306445f1883d461b93cc9159af827af22f17bba51`. No database migration was needed.

