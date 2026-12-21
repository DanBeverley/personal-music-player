"""Resolve request ownership through the configured identity service."""
import base64
from concurrent.futures import Future
from collections import OrderedDict
from hashlib import sha256
import json
import os
import re
from threading import BoundedSemaphore, Lock
from contextlib import contextmanager
import time
from urllib.parse import urlsplit
import requests
from fastapi import HTTPException

_verification_slots = BoundedSemaphore(12)
_identity_lock = Lock()
_pending_identities = {}
_verified_identities = OrderedDict()
_guest_home_scope = re.compile(r'guest:web:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
_answer_slots = BoundedSemaphore(2)
_admission_lock = Lock()
_recent_answers = {}


@contextmanager
def assistant_work(scope):
    now = time.monotonic()
    with _admission_lock:
        for key in list(_recent_answers):
            _recent_answers[key] = [at for at in _recent_answers[key] if now-at < 60]
            if not _recent_answers[key]:
                _recent_answers.pop(key)
        recent = _recent_answers.get(scope, [])
        if (len(recent) >= 6 or sum(map(len,_recent_answers.values())) >= 24
                or scope not in _recent_answers and len(_recent_answers) >= 128):
            raise HTTPException(429, detail={'code':'assistant_rate_limited'})
        if not _answer_slots.acquire(blocking=False):
            raise HTTPException(429, detail={'code':'assistant_busy'})
        _recent_answers.setdefault(scope, []).append(now)
    try:
        yield
    finally:
        _answer_slots.release()


def _verify_identity(base, key, authorization):
    headers = {'Authorization': authorization, 'apikey': key}
    for attempt, timeout in enumerate(((2, 3), (.5, .75))):
        try:
            response = requests.get(base + '/auth/v1/user', headers=headers,
                                    timeout=timeout, allow_redirects=False)
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
            continue
        with response as result:
            if attempt == 0 and result.status_code in (502, 503, 504):
                continue
            if result.status_code in (401, 403):
                return None
            if result.status_code != 200:
                raise ValueError('identity_service_unavailable')
            owner = result.json().get('id')
            if not isinstance(owner, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', owner) or owner == 'guest':
                raise ValueError('invalid_user_identity')
            return owner
    raise requests.ReadTimeout()


def _signed_in_scope(authorization: str, claimed: str, prefix: str) -> str:
    if not authorization.startswith('Bearer ') or len(authorization) > 8192:
        raise HTTPException(401, detail={'code': f'{prefix}_auth_required'})
    base = os.environ.get('SUPABASE_URL', '').rstrip('/')
    key = os.environ.get('SUPABASE_ANON_KEY') or os.environ.get('SUPABASE_PUBLISHABLE_KEY')
    if not key or urlsplit(base).scheme != 'https' or not urlsplit(base).netloc:
        raise HTTPException(503, detail={'code': f'{prefix}_auth_unavailable'})

    digest = sha256(f'{base}\0{key}\0{authorization}'.encode()).digest()
    with _identity_lock:
        cached = _verified_identities.get(digest)
        if cached is not None and cached[1] > time.time():
            _verified_identities.move_to_end(digest)
            owner = cached[0]
        else:
            _verified_identities.pop(digest, None)
            pending = _pending_identities.get(digest)
            leader = pending is None
            if leader:
                if not _verification_slots.acquire(blocking=False):
                    raise HTTPException(429, detail={'code': f'{prefix}_busy'})
                pending = _pending_identities[digest] = Future()
            owner = None

    if owner is None:
        # Share only the provider result. Each caller still checks its own claim.
        if leader:
            try:
                verified = _verify_identity(base, key, authorization)
                if verified:
                    _cache_owner(digest, verified, authorization)
                pending.set_result(verified)
            except Exception as exc:
                pending.set_exception(exc)
            finally:
                with _identity_lock:
                    _pending_identities.pop(digest)
                    _verification_slots.release()
        try:
            owner = pending.result(timeout=6.5)
        except (requests.RequestException, TimeoutError, ValueError, TypeError, AttributeError) as exc:
            print(f"[EBB:identity] failed={type(exc).__name__} leader={leader}", flush=True)
            raise HTTPException(503, detail={'code': f'{prefix}_auth_unavailable'}) from None
        if owner is None:
            raise HTTPException(401, detail={'code': f'{prefix}_auth_required'})

    if claimed not in ('guest', owner):
        raise HTTPException(403, detail={'code': f'{prefix}_scope_mismatch'})
    return owner


def _cache_owner(digest, owner, authorization):
    # The provider has verified the token. Its expiry only limits the cache.
    try:
        payload = authorization.split('.')[1]
        expiry = float(json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp'])
    except (IndexError, KeyError, TypeError, ValueError):
        expiry = 0
    now = time.time()
    if expiry > now:
        with _identity_lock:
            _verified_identities[digest] = (owner, min(expiry, now + 30))
            _verified_identities.move_to_end(digest)
            if len(_verified_identities) > 256:
                _verified_identities.popitem(last=False)

def account_scope(request, claimed: str = 'guest', *, allow_guest: bool = True) -> str:
    claimed = claimed.strip() or 'guest'
    authorization = request.headers.get('authorization', '')
    if authorization:
        return _signed_in_scope(authorization, claimed, 'account')
    if allow_guest and (claimed == 'guest' or _guest_home_scope.fullmatch(claimed)):
        return claimed
    raise HTTPException(401, detail={'code': 'account_auth_required'})


def assistant_scope(request, claimed: str = 'guest', *, stateless: bool = False) -> str:
    authorization = request.headers.get('authorization', '')
    if authorization:
        return _signed_in_scope(authorization, claimed, 'assistant')
    if claimed != 'guest' and not claimed.startswith('guest:'):
        raise HTTPException(401, detail={'code':'assistant_auth_required'})
    guest = request.headers.get('x-neatie-guest-key','')
    if re.fullmatch(r'[a-f0-9]{64}', guest):
        return 'guest:'+sha256(guest.encode()).hexdigest()[:48]
    if stateless and not guest:
        # Stateless interpretation cannot read/write saved sessions or memory.
        from uuid import uuid4
        return 'guest:stateless:'+uuid4().hex
    raise HTTPException(401, detail={'code':'assistant_guest_key_required'})
