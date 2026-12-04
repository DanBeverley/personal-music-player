#!/usr/bin/env python3
"""Summarize a closed UTC attempt cohort from the API's structured log lines."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
import statistics
import sys


TAG = "[EBB:playback-metric] "


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Specify a timezone offset")
    return parsed


def summarize(lines, start: datetime, end: datetime) -> dict:
    attempts = {}
    signals = defaultdict(dict)
    for line in lines:
        if TAG not in line:
            continue
        try:
            event = json.loads(line.split(TAG, 1)[1])
            received = timestamp(event["received_at"])
            key = event["attempt_id"]
            name = event["event"]
            kind = event["kind"]
        except (KeyError, TypeError, ValueError):
            continue
        if name == "attempt":
            attempts.setdefault(key, (received, kind))
        else:
            signals[key].setdefault((name, event.get("sequence")), event)

    counts = defaultdict(Counter)
    startup = defaultdict(list)
    for key, (received, kind) in attempts.items():
        if not start <= received < end:
            continue
        events = signals.get(key, {})
        names = {name for name, _ in events}
        row = counts[kind]
        row["attempts"] += 1
        row["started"] += int("start" in names)
        row["stalled_attempts"] += int("stall" in names)
        row["stalls"] += sum(name == "stall" for name, _ in events)
        row["interrupted_after_progress"] += int("interrupted" in names)
        if "success" in names:
            row["successful_3s"] += 1
        elif "failure" in names:
            row["failed"] += 1
        elif "cancelled" in names:
            row["cancelled"] += 1
        else:
            row["unobserved_outcome"] += 1
        if "start" in names:
            startup[kind].append(events[("start", None)]["duration_ms"])

    def timings(values):
        values = sorted(values)
        return ({"median": statistics.median(values), "p95": values[math.ceil(len(values) * .95) - 1]}
                if values else {})

    def describe(row, samples):
        observed = row["successful_3s"] + row["failed"]
        return {**row, "started_rate": row["started"] / row["attempts"] if row["attempts"] else None,
                "success_rate_known_outcomes": row["successful_3s"] / observed if observed else None,
                "startup_ms": timings(samples)}

    total = sum(counts.values(), Counter())
    return {"start": start.isoformat(), "end_exclusive": end.isoformat(),
            "totals": describe(total, [duration for values in startup.values() for duration in values]),
            "by_kind": {kind: describe(row, startup[kind])
                        for kind, row in sorted(counts.items())}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=timestamp, required=True)
    parser.add_argument("--end", type=timestamp, required=True)
    args = parser.parse_args()
    if args.end <= args.start:
        parser.error("The window end must follow its start.")
    print(json.dumps(summarize(sys.stdin, args.start, args.end), indent=2))


if __name__ == "__main__":
    main()
