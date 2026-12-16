from base64 import urlsafe_b64encode
from contextlib import nullcontext
import json
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import HTTPException
import pytest

from auralis_backend.api import assistant_auth


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://identity.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "public-key")
    monkeypatch.setattr(assistant_auth, "_verified_identities", assistant_auth.OrderedDict())
    monkeypatch.setattr(assistant_auth, "time", SimpleNamespace(time=lambda: 100))

    def user(_url, *, headers, **_kwargs):
        owner = "listener-a" if headers["Authorization"].startswith("Bearer a.") else "listener-b"
        return nullcontext(SimpleNamespace(
            status_code=200, raise_for_status=lambda: None, json=lambda: {"id": owner},
        ))

    verify = Mock(side_effect=user)
    monkeypatch.setattr(assistant_auth.requests, "get", verify)
    return verify


def request(identity):
    payload = urlsafe_b64encode(json.dumps({"exp": 120}).encode()).decode().rstrip("=")
    return SimpleNamespace(headers={"authorization": f"Bearer {identity}.{payload}.signature"})


def test_signed_in_requests_derive_scope_and_reuse_verification(auth):
    assert assistant_auth.account_scope(request("a")) == "listener-a"
    assert assistant_auth.account_scope(request("a"), "listener-a") == "listener-a"
    assert assistant_auth.account_scope(request("b")) == "listener-b"
    assert auth.call_count == 2
    assert next(iter(assistant_auth._verified_identities.values()))[1] == 120


def test_verified_scope_must_match_an_explicit_claim(auth):
    with pytest.raises(HTTPException) as error:
        assistant_auth.account_scope(request("a"), "listener-b")
    assert error.value.status_code == 403


def test_only_the_guest_scope_is_available_without_a_session(auth):
    guest = SimpleNamespace(headers={})
    scope = "guest:web:c011ec70-6ee0-4f35-88bd-a363c308af80"
    assert assistant_auth.account_scope(guest, scope) == scope
    assert assistant_auth.account_scope(guest) == "guest"
    with pytest.raises(HTTPException) as error:
        assistant_auth.account_scope(guest, "listener-a")
    assert error.value.status_code == 401
    with pytest.raises(HTTPException) as required:
        assistant_auth.account_scope(guest, allow_guest=False)
    assert required.value.status_code == 401
    auth.assert_not_called()


def test_authentication_service_rejection_returns_no_scope(auth):
    auth.side_effect = None
    auth.return_value = nullcontext(SimpleNamespace(status_code=401))
    with pytest.raises(HTTPException) as error:
        assistant_auth.account_scope(request("a"))
    assert error.value.status_code == 401
    assert not assistant_auth._verified_identities


def test_only_read_timeout_retries_and_failure_is_not_cached(auth):
    success = auth.side_effect
    auth.side_effect = assistant_auth.requests.ReadTimeout()
    with pytest.raises(HTTPException) as error:
        assistant_auth.account_scope(request("a"))
    assert error.value.status_code == 503
    assert [call.kwargs["timeout"] for call in auth.call_args_list] == [(2, 3), (.5, .75)]
    assert not assistant_auth._pending_identities
    auth.side_effect = success
    assert assistant_auth.account_scope(request("a")) == "listener-a"
    assert auth.call_count == 3


def test_shared_timeout_recovery_checks_each_claim(auth):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()
    success = auth.side_effect

    def attempt(*args, **kwargs):
        if auth.call_count == 1:
            started.set()
            assert release.wait(3)
            raise assistant_auth.requests.ReadTimeout()
        return success(*args, **kwargs)

    auth.side_effect = attempt
    with ThreadPoolExecutor(2) as pool:
        owner = pool.submit(assistant_auth.account_scope, request("a"))
        assert started.wait(3)
        other = pool.submit(assistant_auth.assistant_scope, request("a"), "listener-b")
        release.set()
        assert owner.result() == "listener-a"
        with pytest.raises(HTTPException) as error:
            other.result()
    assert error.value.detail["code"] == "assistant_scope_mismatch"
    assert auth.call_count == 2
