"""Foreground renewal and reuse of locally verified audio."""

from time import monotonic
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from auralis_backend.api import stream_runtime as runtime
from auralis_backend.api.stream_verified_audio import VerifiedAudio
from test_stream_prepare_latency import _fake_server


@pytest.mark.parametrize(
    "extra, byte_range, expected",
    [
        ({}, "bytes=0-1", True),
        ({}, "bytes=0-", True),
        ({}, "bytes=100-", False),
        ({"background": "true"}, "bytes=0-", False),
        ({"playback_session": ""}, "bytes=0-", False),
        ({"stream_version": "pinned"}, "bytes=0-", False),
        ({"cache_version": "pinned"}, "bytes=0-", False),
    ],
)
def test_renewal_scope(monkeypatch, extra, byte_range, expected):
    req = SimpleNamespace(
        query_params={"playback_session": "play", **extra},
        headers={"range": byte_range},
    )
    monkeypatch.delenv("NEATIE_FOREGROUND_RENEWAL", raising=False)
    assert not runtime._renew_foreground_source(req)
    monkeypatch.setenv("NEATIE_FOREGROUND_RENEWAL", "1")
    assert runtime._renew_foreground_source(req) is expected


def test_verified_replay_survives_provider_outage(tmp_path, monkeypatch):
    server = _fake_server()
    monkeypatch.setenv("NEATIE_SHARED_AAC_REPLAY", "1")
    monkeypatch.setattr(
        runtime, "get_stream_cache", lambda _: SimpleNamespace(enabled=False)
    )
    file = tmp_path / "recording"
    file.write_bytes(bytes(range(256)) * 512)
    item = VerifiedAudio(file, file.stat().st_size, 180, monotonic() + 60)
    find = MagicMock(return_value=item)
    monkeypatch.setattr(runtime.verified_audio, "find", find)
    monkeypatch.setattr(runtime.verified_audio, "persist_replay", MagicMock())
    upstream = MagicMock(side_effect=AssertionError("unexpected fresh resolution"))
    monkeypatch.setattr(runtime, "get_stream_info", upstream)
    app = FastAPI()

    @app.get("/")
    def play(request: Request):
        return runtime._proxy_stream(server, "Y0000000001", request)

    url = "/?playback_session=test&preferred_cached_variant=aac-v1&duration=180"
    with server.stream_warm_executor, TestClient(app) as client:
        assert client.get(url, headers={"range": "bytes=0-1"}).content == bytes([0, 1])
        assert client.get(url).content == file.read_bytes()
        assert client.get(url, headers={"range": "bytes=101-108"}).content == bytes(
            range(101, 109)
        )
    find.assert_called_once_with("Y0000000001")
    upstream.assert_not_called()


@pytest.mark.parametrize("same_url", [False, True])
def test_expired_standard_link_renews_once(monkeypatch, same_url):
    import requests
    from auralis_backend.api import stream_sources as sources

    server = _fake_server()
    monkeypatch.setenv("NEATIE_DIRECT_CLIENT", "default")
    monkeypatch.setenv("NEATIE_FOREGROUND_RENEWAL", "1")
    monkeypatch.setattr(sources, "_load_persisted_stream_info", lambda *_: None)
    monkeypatch.setattr(sources, "_defer_stream_store", lambda *a, **kw: None)
    attempts, validated = [], []

    def extract(server, key, refresh=False):
        client = sources._ytdlp_opts(server)["extractor_args"]["youtube"][
            "player_client"
        ][0]
        attempts.append(client)
        expired = len(attempts) == 1 or (same_url and client == "default")
        return {
            "url": "https://example.invalid/" + ("old" if expired else "new"),
            "direct_client": client,
        }

    def validate(server, key, info):
        validated.append(info["url"].split("/")[-1])
        if validated[-1] == "old":
            response = requests.Response()
            response.status_code = 403
            failure = requests.HTTPError(response=response)
            sources._mark_failure_stage(failure, "media_preflight")
            raise failure
        return info

    monkeypatch.setattr(sources, "extract_stream_info", extract)
    monkeypatch.setattr(sources, "validate_stream_info", validate)
    request = SimpleNamespace(
        query_params={"playback_session": "interactive"}, headers={}
    )
    with server.stream_warm_executor, sources.verified_foreground_start(
        runtime._renew_foreground_source(request)
    ):
        result = sources.get_stream_info(server, "Y0000000001", session="interactive")
    assert result["url"].endswith("/new")
    assert attempts == ["default", "default"] + (["web_music"] if same_url else [])
    assert validated == ["old", "new"]
    assert not server.stream_failure_cache
