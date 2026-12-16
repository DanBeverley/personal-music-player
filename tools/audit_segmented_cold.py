"""Offline audit of Neatie's December 16 segmented cold-start study."""
from pathlib import Path
import csv
import math
import statistics

DOCS = Path(__file__).resolve().parents[1] / "docs"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def audit(rows, panel, name, expected):
    runs = [r for r in rows if r["run"] == name]
    check(len(panel) == len(set(panel)) == expected, "invalid planned panel")
    check([r["video_id"] for r in runs] == panel, "incomplete, duplicated or reordered run")
    excluded = {r["video_id"] for r in rows if r["run"] != name}
    check(excluded.isdisjoint(panel), "diagnostic recording in holdout")
    denied = 0
    media = []
    for row in runs:
        key = row["video_id"]
        if "403" in (row["api_error"], row["http_status"]) or row["denied"] == "1":
            denied += 1
            continue
        check(row["denied"] == "0" and not row["api_error"], key + " missing status or API error")
        if row["complete"] != "1":
            check(row["explicit_reason"] == "Sign in to confirm your age"
                  and "LOGIN_REQUIRED" in row["player_status"]
                  and row["media_calls"] == "0" and not row["http_status"],
                  key + " unclassified failure")
            print(f"{key}   age confirmation required before delivery")
            continue
        media.append(row)
        check(not row["error"], key + " unexpected error")
        check(row["format"] == "234" and int(row["matching_streams"]) > 0, key + " wrong source")
        check(row["http_status"] == "200", key + " unexpected final response")
        check(int(row["segments"]) == int(row["segments_decoded"]) > 0, key + " missing media")
        check(int(row["media_calls"]) == int(row["segments"]) + 3, key + " unexpected request count")
        check(abs(float(row["duration"]) - float(row["decoded"])) <= 2, key + " duration mismatch")
        for field in ("first_frame_ms", "seek50_ms", "seek93_ms"):
            check(int(row[field]) > 0, key + " missing timing for " + field)
    n = len(runs)
    print(f"Cold 403s {denied}/{n} ({denied/n:.2%})")
    check(denied == 0, "observed a 403 in the holdout")
    print(f"Independent-trial one-sided 95% upper bound {1 - 0.05 ** (1/n):.4%}")
    print(f"All cold starts completed {len(media)}/{n}. "
          f"Zero-failure playback criterion {'passed' if n == len(media) else 'failed'}.")
    print(f"Among media attempts alone, 0/{len(media)}. "
          f"Independent-trial upper bound {1 - 0.05 ** (1/len(media)):.4%}")
    for label, fields in [("First frame", ["first_frame_ms"]), ("Seek", ["seek50_ms", "seek93_ms"])]:
        times = sorted(int(r[k]) for r in media for k in fields)
        print(f"{label}  n={len(times)}  median={statistics.median(times)} ms  "
              f"p95={times[math.ceil(0.95*len(times))-1]} ms  max={max(times)} ms")


if __name__ == "__main__":
    with (DOCS / "segmented-cold.csv").open(encoding="utf-8", newline="") as f:
        evidence = list(csv.DictReader(f))
    for name, path, expected in [
        ("hold16", "segmented-panel.txt", 149),
        ("extra16", "segmented-extension.txt", 64),
    ]:
        print(name)
        audit(evidence, (DOCS / path).read_text(encoding="ascii").splitlines(), name, expected)

