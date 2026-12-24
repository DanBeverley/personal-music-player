"""Local daily chart history. Input is explicitly supplied, never fetched by Home."""
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal


def bounds(raw):
    """Keep display precision. A count of 1.2K can stand for 1150 to 1250 posts."""
    m = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?([KMB]?)", str(raw))
    if not m or (m[2] and not m[3]):
        raise ValueError("invalid post count")
    scale = {"": 1, "K": 1000, "M": 10**6, "B": 10**9}[m[3]]
    value = Decimal(m[1].replace(",", "") + (m[2] or "")) * scale
    error = Decimal(scale) / 2 / 10**len((m[2] or "")[1:]) if m[3] else 0
    return max(0, int(value-error)), int((value+error).__ceil__())


class History:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS editions(
            day TEXT, market TEXT, payload TEXT NOT NULL, PRIMARY KEY(day, market))""")

    def ingest(self, sample, today):
        day = date.fromisoformat(sample["date"])
        market = sample["market"]
        rows = sample["rows"]
        if (day > today or sample["kind"] != "viral" or not re.fullmatch("[a-z]{2}", market)
                or len(rows) != 50 or {r["rank"] for r in rows} != set(range(1,51))
                or len({r["id"] for r in rows}) != len(rows)):
            raise ValueError("bad edition")
        clean = []
        for r in sorted(rows, key=lambda r:r["rank"]):
            sid = r["id"]
            if (not re.fullmatch("[0-9]{15,24}", sid) or type(r["rank"]) is not int
                    or not r["title"].strip() or not r["artist"].strip()
                    or not re.fullmatch(r"https://www\.tiktok\.com/music/(?:[^/?#]+-)?"+sid, r["url"])):
                raise ValueError("bad sound")
            low, high = bounds(r["count"])
            clean.append(dict(sound_id=sid, sound_url=r["url"], title=r["title"],
                              artist=r["artist"], low=low, high=high, rank=r["rank"],
                              original=bool(r.get("original") or r.get("soundIsOriginal"))))
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO editions VALUES (?,?,?)",
                                   (day.isoformat(), market, json.dumps(clean))).rowcount

    def rank(self, today, *, inferred=None, minimum=6):
        # Use actual IDs for regular imports. Inferred intervals only for archive replay.
        pool = defaultdict(dict)
        markets = set()
        for stamp, market, payload in self.db.execute(
                "SELECT day,market,payload FROM editions WHERE day BETWEEN ? AND ? ORDER BY day,market",
                ((today-timedelta(days=14)).isoformat(),today.isoformat())):
            age = (today-date.fromisoformat(stamp)).days
            if not age:
                markets.add(market)
            for item in json.loads(payload):
                pool[item["sound_id"]].setdefault(age, []).append((market,item))
        if len(markets) < minimum:
            return []
        ranked = []
        for sid, dates in pool.items():
            if 0 not in dates:
                continue
            current = dates[0][0][1]
            if (any(v["original"] or (v["title"],v["artist"]) != (current["title"],current["artist"])
                    for group in dates.values() for _,v in group)
                    or re.match(r"^(original sound|sonido original|som original)\b", current["title"], re.I)):
                continue
            # A global post count is seen in many markets. Never sum those counts.
            series = {age:(min(v["low"] for _,v in group),max(v["high"] for _,v in group))
                      for age,group in dates.items()}
            inferred_days = set()
            for age,interval in (inferred or {}).get(sid,{}).items():
                if age in (1,5) and age not in series:
                    series[age]=interval
                    inferred_days.add(age)
            ages = sorted(series)
            if len(ages)<2 or ages[1]>7:
                continue
            age = ages[1]
            gain = (series[0][0] - series[age][1])/age
            if gain <= 0:
                continue
            acceleration = None
            if len(ages)>=3 and ages[2]-age<=7:
                earlier=ages[2]
                acceleration=gain-(series[age][1]-series[earlier][0])/(earlier-age)
            ranks={m:v["rank"] for m,v in dates[0]}
            ranked.append(dict(sound_id=sid,title=current["title"],artist=current["artist"],
                               sound_url=current["sound_url"], ranks=ranks, period=age,
                               lower=gain, acceleration_floor=acceleration,
                               inferred=bool(inferred_days.intersection(ages[:3])),
                               score=sum(1/(20+p) for p in ranks.values())))
        return sorted(ranked,key=lambda r:(-r["lower"],-r["score"],r["sound_id"]))


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from datetime import datetime, timezone

    parser = argparse.ArgumentParser(description="Import local daily Viral chart files")
    parser.add_argument("database")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date()
    history = History(args.database)
    for file in args.files:
        history.ingest(json.loads(file.read_bytes()), today)
    print(json.dumps(history.rank(today)))
