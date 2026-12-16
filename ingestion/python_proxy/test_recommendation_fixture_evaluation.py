from __future__ import annotations

import pathlib
import sys
import unittest
from typing import Any, Dict, Iterable, List, Sequence

CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from auralis_backend.domain.catalog import canonical_artist_identity, canonical_title_artist_identity


def _visible_items(
    rows: Sequence[Dict[str, Any]] | None,
    *,
    visible_items_per_row: int,
) -> List[Dict[str, Any]]:
    visible: List[Dict[str, Any]] = []
    for row in list(rows or []):
        if not isinstance(row, dict):
            continue
        for item in list(row.get("items") or [])[: max(int(visible_items_per_row or 0), 1)]:
            if isinstance(item, dict):
                visible.append(dict(item))
    return visible


def _supported_languages(profile: Dict[str, Any]) -> set[str]:
    values = profile.get("supported_languages") or []
    if isinstance(values, str):
        values = [values]
    normalized = {
        str(value or "").strip().lower()
        for value in values
        if str(value or "").strip()
    }
    dominant = str(profile.get("dominant_language") or "").strip().lower()
    if dominant:
        normalized.add(dominant)
    return normalized


def _supported_regions(profile: Dict[str, Any]) -> set[str]:
    values = profile.get("supported_regions") or profile.get("regions") or []
    if isinstance(values, str):
        values = [values]
    normalized = {
        str(value or "").strip().lower()
        for value in values
        if str(value or "").strip()
    }
    dominant = str(profile.get("dominant_region") or "").strip().lower()
    if dominant:
        normalized.add(dominant)
    return normalized


def _recent_track_keys(profile: Dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for track in list(profile.get("recent_track_snapshots") or []) + list(
        profile.get("last_played_tracks") or []
    ):
        if not isinstance(track, dict):
            continue
        key = canonical_title_artist_identity(track)
        if key:
            keys.add(key)
    return keys


def artifact_repetition_reasons(
    rows: Sequence[Dict[str, Any]] | None,
    *,
    visible_items_per_row: int = 6,
    max_visible_same_artist: int = 4,
) -> List[str]:
    visible_track_keys: set[str] = set()
    duplicate_tracks = 0
    artist_counts: Dict[str, int] = {}
    for item in _visible_items(
        rows,
        visible_items_per_row=visible_items_per_row,
    ):
        track_key = canonical_title_artist_identity(item) or str(item.get("id") or "").strip()
        if track_key:
            if track_key in visible_track_keys:
                duplicate_tracks += 1
            else:
                visible_track_keys.add(track_key)
        artist_key = canonical_artist_identity(
            {
                "id": item.get("artist_id"),
                "name": item.get("channel") or item.get("artist") or item.get("author"),
            }
        )
        if artist_key:
            artist_counts[artist_key] = int(artist_counts.get(artist_key) or 0) + 1

    reasons: List[str] = []
    if duplicate_tracks:
        reasons.append(f"visible_duplicate_tracks:{duplicate_tracks}")
    max_artist_count = max(artist_counts.values(), default=0)
    if max_artist_count >= int(max_visible_same_artist):
        reasons.append(f"visible_artist_concentration:{max_artist_count}")
    return reasons


def evaluate_home_fixture(
    *,
    profile: Dict[str, Any],
    rows: Sequence[Dict[str, Any]] | None,
    row_diagnostics: Dict[str, Dict[str, Any]] | None = None,
    visible_items_per_row: int = 6,
    required_rows: Iterable[str] = (),
) -> Dict[str, Any]:
    visible = _visible_items(rows, visible_items_per_row=visible_items_per_row)
    track_counts: Dict[str, int] = {}
    artist_counts: Dict[str, int] = {}
    language_mismatch_count = 0
    region_mismatch_count = 0
    search_only_source_count = 0
    unknown_source_count = 0
    unknown_album_artist_count = 0
    recent_repeat_count = 0
    supported_languages = _supported_languages(profile)
    supported_regions = _supported_regions(profile)
    recent_track_keys = _recent_track_keys(profile)

    for item in visible:
        track_key = canonical_title_artist_identity(item)
        if track_key:
            track_counts[track_key] = int(track_counts.get(track_key) or 0) + 1
            if track_key in recent_track_keys:
                recent_repeat_count += 1
        artist_key = canonical_artist_identity(
            {
                "id": item.get("artist_id"),
                "name": item.get("channel") or item.get("artist") or item.get("author"),
            }
        )
        if artist_key:
            artist_counts[artist_key] = int(artist_counts.get(artist_key) or 0) + 1
        language = str(item.get("language") or "").strip().lower()
        if (
            language
            and language != "unknown"
            and supported_languages
            and language not in supported_languages
        ):
            language_mismatch_count += 1
        region = str(item.get("region") or "").strip().lower()
        if (
            region
            and region != "unknown"
            and supported_regions
            and region not in supported_regions
        ):
            region_mismatch_count += 1
        authority = str(item.get("source_authority") or "").strip().lower()
        if authority == "search_only":
            search_only_source_count += 1
        elif authority in {"", "unknown"}:
            unknown_source_count += 1
        if item.get("album_source") and not str(
            item.get("artist") or item.get("artist_name") or item.get("channel") or ""
        ).strip():
            unknown_album_artist_count += 1

    emitted_rows = {
        str(row.get("kind") or "")
        for row in list(rows or [])
        if isinstance(row, dict) and str(row.get("kind") or "").strip()
    }
    if row_diagnostics:
        for row_kind, diagnostics in dict(row_diagnostics or {}).items():
            if str((diagnostics or {}).get("status") or "").strip().lower() == "emitted":
                emitted_rows.add(str(row_kind or ""))

    missing_required_rows = [
        row_kind for row_kind in list(required_rows or []) if str(row_kind or "") not in emitted_rows
    ]
    duplicate_track_count = sum(max(count - 1, 0) for count in track_counts.values())
    max_artist_concentration = max(artist_counts.values(), default=0)
    emitted_row_count = len(emitted_rows)

    reasons: List[str] = []
    if duplicate_track_count > 0:
        reasons.append(f"visible_duplicate_tracks:{duplicate_track_count}")
    if max_artist_concentration >= 4:
        reasons.append(f"visible_artist_concentration:{max_artist_concentration}")
    if language_mismatch_count > 0:
        reasons.append(f"off_profile_language_items:{language_mismatch_count}")
    if region_mismatch_count > 0:
        reasons.append(f"off_profile_region_items:{region_mismatch_count}")
    if search_only_source_count > 0:
        reasons.append(f"search_only_source_items:{search_only_source_count}")
    if unknown_album_artist_count > 0:
        reasons.append(f"unknown_album_artist_items:{unknown_album_artist_count}")
    if recent_repeat_count > 0:
        reasons.append(f"recent_repeat_items:{recent_repeat_count}")
    if missing_required_rows:
        reasons.append(f"missing_required_rows:{','.join(missing_required_rows)}")

    return {
        "visible_item_count": len(visible),
        "emitted_row_count": emitted_row_count,
        "duplicate_track_count": duplicate_track_count,
        "unique_artist_count": len(artist_counts),
        "max_artist_concentration": max_artist_concentration,
        "off_profile_language_count": language_mismatch_count,
        "off_profile_region_count": region_mismatch_count,
        "search_only_source_count": search_only_source_count,
        "unknown_source_count": unknown_source_count,
        "unknown_album_artist_count": unknown_album_artist_count,
        "recent_repeat_count": recent_repeat_count,
        "missing_required_rows": missing_required_rows,
        "reasons": reasons,
    }


class RecommendationFixtureEvaluationTests(unittest.TestCase):
    def test_fixture_evaluation_flags_duplicates_language_mismatch_and_missing_rows(self) -> None:
        metrics = evaluate_home_fixture(
            profile={
                "supported_languages": ["english"],
                "recent_track_snapshots": [
                    {
                        "title": "Stairway to Heaven",
                        "channel": "Led Zeppelin",
                    }
                ],
            },
            rows=[
                {
                    "kind": "continue_listening",
                    "items": [
                        {
                            "id": "track_1",
                            "title": "Stairway to Heaven (Remastered 2012)",
                            "channel": "Led Zeppelin - Topic",
                            "language": "english",
                        },
                        {
                            "id": "track_2",
                            "title": "Stairway To Heaven",
                            "artist": "Led Zeppelin",
                            "language": "english",
                        },
                    ],
                },
                {
                    "kind": "quiet_picks",
                    "items": [
                        {
                            "id": "track_3",
                            "title": "Tokyo Nights",
                            "channel": "City Pop Artist",
                            "language": "japanese",
                        }
                    ],
                },
            ],
            row_diagnostics={
                "continue_listening": {"status": "emitted"},
                "quiet_picks": {"status": "emitted"},
            },
            required_rows=(
                "continue_listening",
                "because_you_played",
                "quiet_picks",
            ),
        )
        self.assertEqual(metrics["duplicate_track_count"], 1)
        self.assertEqual(metrics["off_profile_language_count"], 1)
        self.assertEqual(metrics["recent_repeat_count"], 2)
        self.assertEqual(metrics["missing_required_rows"], ["because_you_played"])
        self.assertIn("visible_duplicate_tracks:1", metrics["reasons"])
        self.assertIn("off_profile_language_items:1", metrics["reasons"])

    def test_artifact_repetition_reasons_uses_canonical_title_artist_identity(self) -> None:
        reasons = artifact_repetition_reasons(
            [
                {
                    "kind": "continue_listening",
                    "items": [
                        {
                            "id": "track_1",
                            "title": "Sweet Child O' Mine (Remastered)",
                            "channel": "Guns N' Roses - Topic",
                        },
                        {
                            "id": "track_2",
                            "title": "Sweet Child O' Mine",
                            "artist": "Guns N' Roses",
                        },
                    ],
                },
                {
                    "kind": "because_you_played",
                    "items": [
                        {
                            "id": "track_3",
                            "title": "Paradise City",
                            "channel": "Guns N' Roses",
                        },
                        {
                            "id": "track_4",
                            "title": "Welcome to the Jungle",
                            "channel": "Guns N' Roses",
                        },
                    ],
                },
            ],
            max_visible_same_artist=3,
        )
        self.assertIn("visible_duplicate_tracks:1", reasons)
        self.assertIn("visible_artist_concentration:4", reasons)

    def test_fixture_evaluation_rejects_search_only_sources_and_unknown_album_artists(self) -> None:
        metrics = evaluate_home_fixture(
            profile={
                "supported_languages": ["english"],
                "supported_regions": ["us", "global"],
            },
            rows=[
                {
                    "kind": "made_for_you",
                    "items": [
                        {
                            "id": "tribute",
                            "title": "Rock Tribute",
                            "artist": "Tribute Band",
                            "language": "english",
                            "region": "us",
                            "source_authority": "search_only",
                        }
                    ],
                },
                {
                    "kind": "recommended_albums",
                    "items": [
                        {
                            "id": "album-without-artist",
                            "title": "Unknown Collection",
                            "album_source": "album_search",
                            "language": "spanish",
                            "region": "latin_america",
                            "source_authority": "unknown",
                        }
                    ],
                },
            ],
        )
        self.assertEqual(metrics["search_only_source_count"], 1)
        self.assertEqual(metrics["unknown_album_artist_count"], 1)
        self.assertEqual(metrics["off_profile_language_count"], 1)
        self.assertEqual(metrics["off_profile_region_count"], 1)
        self.assertIn("search_only_source_items:1", metrics["reasons"])
        self.assertIn("unknown_album_artist_items:1", metrics["reasons"])


if __name__ == "__main__":
    unittest.main()
