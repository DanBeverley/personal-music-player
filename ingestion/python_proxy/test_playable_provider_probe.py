"""Opt-in live provider checks. Enable a check with its environment flag.

Run this module with pytest -q -s. The existing flags independently enable
ListenBrainz candidate supply, MusicBrainz album acquisition, or provider acceptance.
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import ssl
import sys
import time
import unittest
from types import SimpleNamespace
from typing import Any

import pytest


CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from auralis_backend.discovery.enrichment import (  # noqa: E402
    CandidateEnrichmentPlan,
    EnrichmentRequest,
    _resolve_musicbrainz_album_rows,
    materialize_enrichment_plan,
)
from auralis_backend.discovery.structured_providers import (  # noqa: E402
    CanonicalRecording,
    LastFmClient,
    ListenBrainzClient,
    configured_provider_value,
)
from auralis_backend.search.musicbrainz import (  # noqa: E402
    MUSICBRAINZ_ACQUISITION_TIMEOUT_SECONDS,
    MUSICBRAINZ_BASE_URL,
    MusicBrainzClient,
    MusicBrainzRequestFailure,
    musicbrainz_recording_to_item,
)


PROBE_SEEDS = (
    ("Bohemian Rhapsody", "Queen"),
    ("Highway to Hell", "AC/DC"),
    ("Holy Diver", "Dio"),
    ("Enter Sandman", "Metallica"),
    ("Sweet Child O' Mine", "Guns N' Roses"),
    ("Stairway to Heaven", "Led Zeppelin"),
    ("Creep", "Radiohead"),
    ("Layla", "Derek and the Dominos"),
    ("Hotel California", "Eagles"),
    ("Californication", "Red Hot Chili Peppers"),
)


def _log(stage: str, **payload) -> None:
    print(
        f"[provider-probe][{stage}] "
        + json.dumps(payload, ensure_ascii=True, sort_keys=True),
        flush=True,
    )


def _canonical_recordings() -> list[CanonicalRecording]:
    client = MusicBrainzClient()
    output: list[CanonicalRecording] = []
    for title, artist in PROBE_SEEDS:
        query = f'recording:"{title}" AND artist:"{artist}"'
        rows = client.search_recordings(query, limit=5)
        item = next(
            (
                musicbrainz_recording_to_item(row, query=query)
                for row in rows
                if isinstance(row, dict)
            ),
            {"title": title, "artist": artist},
        )
        recording = CanonicalRecording.from_item(item)
        if recording.title and recording.artist:
            output.append(recording)
    return output


@unittest.skipUnless(
    os.environ.get("RUN_PROVIDER_PROBE", "").strip() == "1",
    "set RUN_PROVIDER_PROBE=1 for live provider acceptance",
)
class ProductionProviderProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import server as production_server

        cls.server = production_server
        cls.recordings = _canonical_recordings()
        if len(cls.recordings) < 8:
            raise AssertionError("MusicBrainz canonicalized fewer than eight probe seeds")

    def test_listenbrainz_supplies_useful_artist_catalogs(self) -> None:
        client = ListenBrainzClient(self.server)
        sampled = [row for row in self.recordings if row.artist_mbid]
        useful = 0
        for recording in sampled:
            try:
                rows = client.top_recordings(recording.artist_mbid, limit=20)
            except Exception as error:
                rows = []
                _log(
                    "listenbrainz_failure",
                    artist=recording.artist,
                    error=type(error).__name__,
                )
            canonical = {
                str(row.get("musicbrainz_recording_id") or "")
                for row in rows
                if row.get("musicbrainz_recording_id")
            }
            useful += int(len(canonical) >= 5)
            _log("listenbrainz", artist=recording.artist, canonical_recordings=len(canonical))
        self.assertTrue(sampled)
        self.assertGreaterEqual(useful / len(sampled), 0.8)

    @unittest.skipUnless(configured_provider_value("LASTFM_API_KEY"), "LASTFM_API_KEY is required")
    def test_lastfm_supplies_ten_unique_canonicalizable_neighbours(self) -> None:
        client = LastFmClient(self.server)
        useful = 0
        for recording in self.recordings:
            rows = client.similar_tracks(recording, limit=30)
            unique = {
                (
                    str(row.get("musicbrainz_recording_id") or ""),
                    str(row.get("title") or "").casefold(),
                    str(row.get("artist") or "").casefold(),
                )
                for row in rows
                if row.get("musicbrainz_recording_id")
                or (row.get("title") and row.get("artist"))
            }
            useful += int(len(unique) >= 10)
            _log("lastfm", track_key=recording.track_key, unique_neighbours=len(unique))
        self.assertGreaterEqual(useful / len(self.recordings), 0.8)


_RUN_CANDIDATE_LIVE = (
    os.environ.get("AURALIS_RUN_CANDIDATE_CONNECTIVITY_TEST", "").strip()
    == "1"
)


@pytest.mark.skipif(
    not _RUN_CANDIDATE_LIVE,
    reason="set AURALIS_RUN_CANDIDATE_CONNECTIVITY_TEST=1 for the live diagnostic",
)
def test_listenbrainz_candidate_request_returns_results() -> None:
    request = EnrichmentRequest(
        kind="listenbrainz_sitewide_recordings",
        key="all_time",
        pool="popularity",
        relation="broad_global",
        limit=12,
        metadata={"user_scope_id": "connectivity-test", "offset": 0},
    )
    result = materialize_enrichment_plan(
        SimpleNamespace(),
        CandidateEnrichmentPlan(
            user_scope_id="connectivity-test",
            requests=[request],
        ),
        max_workers=1,
        max_pending_jobs=1,
    )

    rows = list(result.pools.get("popularity") or [])
    print(
        "[CANDIDATE-DIAG] "
        f"scheduled={result.diagnostics.get('scheduled_request_count')} "
        f"completed={result.diagnostics.get('completed_request_count')} "
        f"failed={result.diagnostics.get('failed_request_count')} "
        f"results={len(rows)}"
    )
    assert result.diagnostics.get("scheduled_request_count") == 1
    assert result.diagnostics.get("completed_request_count") == 1
    assert result.diagnostics.get("failed_request_count") == 0
    assert rows, "ListenBrainz request completed without candidate results"


_RUN_MUSICBRAINZ_LIVE = os.environ.get("AURALIS_RUN_MUSICBRAINZ_CONNECTIVITY_TEST", "").strip() == "1"


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _resolved_addresses(host: str) -> list[tuple[int, tuple[Any, ...]]]:
    addresses: list[tuple[int, tuple[Any, ...]]] = []
    seen: set[tuple[int, tuple[Any, ...]]] = set()
    for family, _socktype, _proto, _canonname, address in socket.getaddrinfo(
        host,
        443,
        type=socket.SOCK_STREAM,
    ):
        key = (family, address)
        if key not in seen:
            seen.add(key)
            addresses.append(key)
    return addresses


def _probe_tls(host: str, family: int, address: tuple[Any, ...]) -> str:
    started = time.perf_counter()
    raw = socket.socket(family, socket.SOCK_STREAM)
    raw.settimeout(MUSICBRAINZ_ACQUISITION_TIMEOUT_SECONDS)
    try:
        raw.connect(address)
        context = ssl.create_default_context()
        with context.wrap_socket(raw, server_hostname=host) as connection:
            protocol = connection.version() or "unknown"
            peer = connection.getpeername()
            return f"ok peer={peer!r} tls={protocol} elapsed_ms={_elapsed_ms(started)}"
    except Exception as exc:
        raw.close()
        return (
            f"failed error={type(exc).__name__} detail={exc!s} "
            f"elapsed_ms={_elapsed_ms(started)}"
        )


def _provider_failure_detail(exc: MusicBrainzRequestFailure) -> str:
    cause = exc.__cause__
    headers = getattr(cause, "headers", None)
    header_values: dict[str, str] = {}
    if headers is not None:
        for name in (
            "Retry-After",
            "X-RateLimit-Zone",
            "X-RateLimit-Who",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
        ):
            value = str(headers.get(name) or "").strip()
            if value:
                header_values[name] = value
    body = ""
    reader = getattr(cause, "read", None)
    if callable(reader):
        try:
            body = reader(512).decode("utf-8", errors="replace").strip()
        except Exception:
            body = ""
    return f"headers={header_values!r} body={body!r}"


@pytest.mark.skipif(
    not _RUN_MUSICBRAINZ_LIVE,
    reason="set AURALIS_RUN_MUSICBRAINZ_CONNECTIVITY_TEST=1 for the live diagnostic",
)
def test_full_musicbrainz_album_acquisition_request() -> None:
    """Exercise DNS/TCP/TLS and the production artist -> album -> tracks path."""

    host = MUSICBRAINZ_BASE_URL.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    addresses = _resolved_addresses(host)
    print(f"[MB-DIAG] phase=dns host={host} addresses={addresses!r}")
    assert addresses, f"MusicBrainz DNS returned no addresses for {host}"

    for family, address in addresses:
        family_name = "ipv6" if family == socket.AF_INET6 else "ipv4"
        print(
            f"[MB-DIAG] phase=tls family={family_name} address={address!r} "
            f"result={_probe_tls(host, family, address)}"
        )

    request = EnrichmentRequest(
        kind="album_catalog",
        provider="musicbrainz",
        key="Sepultura",
        pool="album",
        relation="artist_catalog_album",
        limit=1,
        metadata={
            "profile_seed_artist": "Sepultura",
            "release_group_offset": 0,
        },
    )
    started = time.perf_counter()
    try:
        rows = _resolve_musicbrainz_album_rows(SimpleNamespace(), request)
    except MusicBrainzRequestFailure as exc:
        cause = exc.__cause__
        pytest.fail(
            "MusicBrainz production acquisition failed: "
            f"phase={exc.path} status={exc.status_code} cause={exc.cause_type} "
            f"detail={cause!s} elapsed_ms={exc.elapsed_ms} "
            f"{_provider_failure_detail(exc)}",
            pytrace=False,
        )

    print(
        f"[MB-DIAG] phase=full_acquisition artist=Sepultura albums={len(rows)} "
        f"tracks={sum(len(row.get('canonical_tracks') or []) for row in rows)} "
        f"elapsed_ms={_elapsed_ms(started)}"
    )
    assert rows, "MusicBrainz responded, but the production acquisition produced no album"
    assert rows[0].get("canonical_tracks"), (
        "MusicBrainz responded, but the selected album had no canonical tracklist"
    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
