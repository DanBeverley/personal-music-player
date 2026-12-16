"""Offline paired replay. Run from the backend directory under test."""

import contextlib
from dataclasses import replace
import io
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from auralis_backend.discovery import source_registry as reg
from auralis_backend.discovery.enrichment import MaterializedCandidateSupply
from auralis_backend.discovery.schema import DiscoveryCandidate, TasteProfile
from auralis_backend.discovery.home_collections import has_home_playback_proof
from auralis_backend.api import stream_core_runtime, stream_cache

from auralis_backend.discovery.ranking import rank_tracks
from auralis_backend.discovery.schema import RowRecipe

recipe = RowRecipe(
    "recommended",
    "Recommended",
    "track",
    False,
    1,
    10,
    10,
    10,
    False,
    ("similarity",),
    "discovery",
)

pairs = list(
    dict.fromkeys(
        (r["expected_title"], r["expected_artist"])
        for r in json.loads(Path("catalog_acceptance_fixtures.json").read_text())
    )
)
taste = TasteProfile(
    user_scope_id="offline", profile_key="control", signal_tier="established"
)


def track(i):
    title, artist = pairs[i % len(pairs)]
    return dict(
        title=title,
        artist=artist,
        duration=200 + i,
        relationship_score=1 - i / 1000,
        materialized_relation="track_radio",
        musicbrainz_recording_id=f"00000000-0000-4000-8000-{i:012d}",
    )


def panel(case):
    registry, calls, days, ranked, history = {}, [], [], [], []
    count = len(pairs)
    items = [track(i) for i in range(count)]

    def enumerate_sources(server, item):
        i = int(item["musicbrainz_recording_id"][-12:])
        row = dict(
            title=item["title"],
            channel=item["artist"] + " - Topic",
            source_id=f"Y{i:010d}",
            duration=item["duration"],
            provider="youtube",
        )
        if case == "wrong":
            if i % 3 == 0:
                row["title"] += " (Live at Wembley)"
            elif i % 3 == 1:
                row["channel"] = "Unrelated Performer"
            else:
                row["duration"] += 180
        match = reg._match_source(reg.CanonicalRecording.from_item(item), row)
        return [match] if match else []

    def get_audio(server, key, **kwargs):
        calls.append(key)
        if case == "hidden_failure" and key == "Y0000000000":
            raise RuntimeError("video unavailable")
        return {"url": "https://offline.invalid/media"}

    def store(server, rows, **kwargs):
        for key, row in rows:
            registry.setdefault(key, {})[row["source_id"]] = row

    def load(server, keys):
        return {key: list(registry.get(key, {}).values()) for key in keys}

    with (
        patch.object(reg, "_load_sources", load),
        patch.object(reg, "_store_sources", store),
        patch.object(reg, "_enumerate_youtube_sources", enumerate_sources),
        patch.object(reg, "_provider_is_blocked", lambda *_: case == "blocked"),
        patch.object(reg, "_set_provider_health", lambda *a, **kw: None),
        patch.object(
            stream_cache, "get_stream_cache", lambda *_: SimpleNamespace(enabled=False)
        ),
        patch.object(stream_core_runtime, "get_stream_info", get_audio),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        longitudinal = case in {"rotation", "sparse", "repeat", "changing", "explore"}
        for day in range(28 if longitudinal else 1):
            now = 1770000000 + day * 86400
            rows = items.copy()
            if longitudinal:
                random.Random(day).shuffle(rows)
                rows = rows[:20]
            with patch.object(reg.time, "time", return_value=now):
                resolved = reg.verify_materialized_supply(
                    object(),
                    MaterializedCandidateSupply(pools={"similarity": rows}),
                    taste,
                    max_new_verifications=count,
                    max_workers=1,
                    hydrate_artist_artwork=False,
                )
            ids = [
                x["videoId"]
                for x in resolved.pools["similarity"]
                if has_home_playback_proof(DiscoveryCandidate(x, "similarity", 0), now)
            ]
            days.append(ids)
            candidates = [
                DiscoveryCandidate(x, "similarity", x["relationship_score"])
                for x in resolved.pools["similarity"]
                if x["videoId"] in ids
            ]
            profile = replace(
                taste,
                recent_tracks=history[-4:],
                full_history_tracks=list(history),
                top_artists=list(dict.fromkeys(t["artist"] for t in history[-7:])),
            )
            result = rank_tracks({"similarity": candidates}, profile, recipe, limit=10)
            ranked.append([x["videoId"] for x in result])
            if case == "sparse" and day % 7:
                continue
            consumed = rows[day % len(rows)]
            if case == "repeat":
                consumed = items[day % 3]
            elif case == "changing":
                consumed = items[(0 if day < 14 else 40) + day % 7]
            elif case == "explore":
                consumed = items[day * 5 % count]
            history.append(
                dict(
                    consumed,
                    videoId="Y%010d" % int(consumed["musicbrainz_recording_id"][-12:]),
                )
            )
    return dict(
        audio=len(calls),
        shown=sum(map(len, days)),
        distinct=len(set(sum(days, []))),
        artists=len({pairs[int(k[1:])][1] for k in sum(days, [])}),
        unplayable=(
            sum(d.count("Y0000000000") for d in days) if case == "hidden_failure" else 0
        ),
        ranked=sum(map(len, ranked)),
        ranked_unique=len(set(sum(ranked, []))),
        adjacent_repeats=sum(len(set(a) & set(b)) for a, b in zip(ranked, ranked[1:])),
        top10=ranked,
    )


def search():
    """Replay one frozen candidate order per query. Measure local ranking only."""
    from time import perf_counter_ns
    from statistics import median
    from auralis_backend.search.pipeline import rank_provider_inventory

    cases = json.loads(Path("catalog_acceptance_fixtures.json").read_text())
    inventory = [
        dict(id=f"Y{i:010d}", title=t, artist=a, search_provider_kind="songs")
        for i, (t, a) in enumerate(pairs)
    ]
    ids = []
    times = []
    for repeat in range(6):
        for i, case in enumerate(cases):
            target = pairs.index((case["expected_title"], case["expected_artist"]))
            rng = random.Random(i)
            candidates = rng.sample(
                [t for t in inventory if t["id"] != inventory[target]["id"]], 23
            )
            candidates.insert(i % 8, inventory[target])
            start = perf_counter_ns()
            results, _ = rank_provider_inventory(case["query"], candidates, [])
            elapsed = (perf_counter_ns() - start) / 1e6
            if repeat:
                times.append(elapsed)
            else:
                ids.append([x["id"] for x in results[:5]])
    return dict(
        top5=ids,
        median_ms=round(median(times), 3),
        p95_ms=round(sorted(times)[int(len(times) * 0.95)], 3),
        samples=len(times),
    )


if __name__ == "__main__":
    results = {
        case: panel(case)
        for case in (
            "clean",
            "wrong",
            "rotation",
            "sparse",
            "repeat",
            "changing",
            "explore",
            "blocked",
            "hidden_failure",
        )
    }
    results["search"] = search()
    print(json.dumps(results))
