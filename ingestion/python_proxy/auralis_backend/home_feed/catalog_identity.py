"""Recover catalog identity for old Home editions without refreshing audio proof."""
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
import logging
import sqlite3

from ..discovery import source_registry as registry
from ..discovery.candidates import track_id
from ..discovery.home_collections import has_home_playback_proof
from ..discovery.schema import DiscoveryCandidate
from .listening_mix import _finish, listening_mix_ready

_log = logging.getLogger(__name__)


def _expired_id(item, now):
    playback = item.get("playback")
    if not isinstance(playback, dict) or item.get("playable") is False:
        return None
    stamp = playback.get("verified_at")
    source = playback.get("source_id")
    if (playback.get("provider") == "youtube" and not playback.get("identity_matched")
            and isinstance(stamp, (int, float)) and 0 < stamp < now - registry._VERIFIED_TTL_SECONDS
            and isinstance(source, str) and registry._YOUTUBE_ID_RE.fullmatch(source)
            and source == track_id(item)):
        return source
    return None


def _by_source(server, ids):
    """Look up all catalog aliases, since old snapshots can predate a re-key."""
    result = defaultdict(list)
    if not ids or not getattr(server, "RECOMMENDATION_STORE_DB_PATH", None):
        return result
    try:
        with closing(registry.open_recommendation_store_connection_without_init(server)) as db:
            for start in range(0, len(ids), 100):
                batch = ids[start:start + 100]
                marks = ",".join("?" for _ in batch)
                for row in db.execute(f"""SELECT source_key, source_authority, confidence, payload_json
                    FROM catalog_entity_sources WHERE source_provider='youtube'
                    AND entity_type='track' AND source_key IN ({marks})""", batch):
                    key = row["source_key"]
                    result[key].append({**registry._json_loads(row["payload_json"]),
                        "provider": "youtube", "source_id": key, "authority": row["source_authority"],
                        "confidence": row["confidence"]})
    except sqlite3.Error:
        _log.warning("Home identity lookup unavailable")
        return {}
    return result


def _recover(server, items, now):
    if not registry.metadata_discovery():
        return {}
    expired = {id(item): (item, key) for item in items if (key := _expired_id(item, now))}
    sources = _by_source(server, list(dict.fromkeys(key for _, key in expired.values())))
    recovered = {}
    for marker, (item, key) in expired.items():
        matches = sources.get(key, ())
        if not matches or any(registry._source_is_terminal(s) or
                (s.get("failure_diagnostics") or {}).get("provider_reason") == "private_video"
                for s in matches):
            continue
        if registry.catalog_match(matches, item):
            # Preserve the original verification time. No stream was requested.
            recovered[marker] = dict(item, playback={**item["playback"], "identity_matched": True})
    return recovered


def recover_pools(server, pools, now):
    items = (c.item for pool in pools.values() for c in pool if c.item_type == "track")
    recovered = _recover(server, items, now)
    if not recovered:
        return False
    for name, pool in pools.items():
        pools[name] = [replace(c, item=recovered[id(c.item)]) if id(c.item) in recovered else c
                       for c in pool]
    return True


def recover_listening_row(server, rows, now):
    """Repair only the projected response, after applying the listener's exclusions."""
    for index, row in enumerate(rows):
        if row.kind != "because_you_played" or listening_mix_ready(row):
            continue
        recovered = _recover(server, row.items, now)
        if not recovered:
            continue
        verified = []
        seen = set()
        for original in row.items:
            item = recovered.get(id(original), original)
            key = track_id(item)
            if key and key not in seen and has_home_playback_proof(
                    DiscoveryCandidate(item=item, source="similarity"), now):
                verified.append(item)
                seen.add(key)
        rows[index] = _finish(row, verified)
