"""Offline research only. US/GB observations are never a global chart."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import re


def stamp(value):
    try:
        result = datetime.fromisoformat(value)
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def evaluate(snapshots, until):
    days = {}
    for sample in snapshots:
        observed = stamp(sample.get("updated_at"))
        if (not observed or observed > until or sample.get("id") != "tiktok-trending"
                or sample.get("license") != "CC BY 4.0"):
            continue
        day = observed.date()
        if day not in days or observed > days[day][0]:
            days[day] = observed, sample
    seen, hits, authors = {}, Counter(), defaultdict(set)
    invalid = 0
    for observed, sample in sorted(days.values()):
        for group in sample["groups"]:
            if group["group"] not in {"foryou-us", "foryou-gb"}:
                continue
            for item in group["items"]:
                info = item.get("meta") or {}
                sound = str(info.get("sound_id") or "")
                created = stamp(info.get("created_at"))
                video = re.fullmatch(r"https://www\.tiktok\.com/@[^/]+/video/(\d{15,24})", item.get("url") or "")
                author = str(info.get("author") or "").strip().casefold()
                if (not re.fullmatch(r"[0-9]{15,24}", sound) or not author or not video
                        or not created or created > observed):
                    invalid += 1
                    continue
                hits[sound] += 1
                if video[1] in seen:
                    continue
                seen[video[1]] = sound, author, created.date(), info.get("sound_original") is True
                authors[sound].add(author)

    end = until.date()
    coverage = [sum(end - timedelta(days=i) in days for i in range(start, start+7))
                for start in (0, 7)]
    weeks = [defaultdict(set), defaultdict(set)]
    active = defaultdict(dict)
    recent = 0
    for sound, author, created, original in seen.values():
        age = (end-created).days
        if 0 <= age < 14:
            weeks[age//7][sound].add(author)
            if age < 7:
                recent += 1
                first = active[sound]
                first[author] = min(first.get(author, created), created)
    current, previous = weeks
    ranking = []
    if min(coverage) >= 6:
        for sound, creators in current.items():
            # Count new adopters only. Reposts by a prolific account add no weight.
            adopters = creators - previous.get(sound, set())
            new = len(adopters)
            prior = len(previous.get(sound, set()))
            growth = new/coverage[0] - prior/coverage[1]
            if new >= 3 and len({active[sound][a] for a in adopters}) >= 2 and growth > 0:
                ranking.append(dict(sound_id=sound, new_creators=new, previous_creators=prior,
                                    growth_per_sample_day=round(growth, 4)))
    ranking.sort(key=lambda r: (-r["growth_per_sample_day"], -r["new_creators"], r["sound_id"]))
    return dict(as_of=str(end), days=len(days), coverage_days=coverage, invalid=invalid,
                observations=hits.total(), videos=len(seen), sounds=len(authors),
                original_ids=len({s for s, _, _, original in seen.values() if original}),
                repeated_ids=sum(n>1 for n in hits.values()),
                multiple_creators=sum(len(v)>1 for v in authors.values()),
                creator_counts=dict(Counter(map(len, authors.values()))),
                recent_videos=recent, recent_sounds=len(current),
                recent_max_creators=max(map(len, current.values()), default=0), ranking=ranking)
