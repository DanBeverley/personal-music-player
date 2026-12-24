"""Opt-in, private daily study of public regional music charts. No paid API."""
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from contextlib import closing

import requests
from bs4 import BeautifulSoup

from .sound_history import History
from .sound_match import prepare

log = logging.getLogger(__name__)
SITE = "https://trendingtiktoksongs.com"
MARKETS = dict(us="United States", ca="Canada", br="Brazil", de="Germany",
               jp="Japan", fr="France", mx="Mexico", kr="South Korea")
RANGE = "tiktok:day"


def parse_page(body, market):
    main = BeautifulSoup(body, "html.parser").find("main")
    if not main:
        raise ValueError("missing chart")
    match = re.search(r"As of ([A-Za-z]+ \d{1,2}, \d{4}), this " +
                      re.escape(MARKETS[market]) + r" Viral chart contains 50 ranked",
                      main.get_text(" ", strip=True))
    if not match:
        raise ValueError("unconfirmed market or date")
    day = datetime.strptime(match[1], "%B %d, %Y").date()
    rows = []
    for li in main.select("ol li"):
        link = li.select_one('a[href^="https://www.tiktok.com/music/"]')
        name = li.select_one('a[href^="/songs/"]')
        if not link or not name:
            continue
        sid = link["href"].rsplit("-", 1)[-1]
        fields = list(li.stripped_strings)
        count = next((v.split()[0] for v in fields if v.endswith(" videos")), None)
        if not name["href"].endswith("-"+sid) or len(fields)<4 or fields[1]!=name.get_text(strip=True):
            raise ValueError("inconsistent song")
        rows.append(dict(id=sid, url=link["href"], rank=int(fields[0]), title=fields[1],
                         artist=fields[2], count=count))
    return dict(date=str(day), market=market, kind="viral", rows=rows)


def fetch(market):
    with requests.get(f"{SITE}/charts/{market}/viral", timeout=(5, 12),
                      stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        body = bytearray()
        for part in response.iter_content(65536):
            body.extend(part)
            if len(body)>4_000_000:
                raise ValueError("oversized page")
        return parse_page(bytes(body).decode("utf8"), market)


def collect(history, today, load=fetch):
    saved = {m for m, in history.db.execute("SELECT market FROM editions WHERE day=?", (str(today),))}
    status = {}
    for market in MARKETS:
        if market in saved:
            status[market]="saved"
            continue
        try:
            sample=load(market)
            if sample["market"]!=market or sample["date"] not in {str(today),str(today-timedelta(days=1))}:
                status[market]="stale"
                continue
            history.ingest(sample,today)
            status[market]=sample["date"]
        except (ValueError,KeyError,TypeError,requests.RequestException) as exc:
            status[market]=type(exc).__name__
            if str(exc) in {"HTTP 403","HTTP 429"}:
                break
    with history.db:
        history.db.execute("DELETE FROM editions WHERE day < ?", (str(today-timedelta(days=60)),))
    return status


def publish(server, repo, history, today, now):
    previous=repo.latest("GLOBAL",RANGE)
    previous_time=(previous or {}).get("provider_status",{}).get("tiktok",{}).get("observed_at",0)
    for day in (today,today-timedelta(days=1)):
        observed=datetime.combine(day,datetime.min.time(),tzinfo=timezone.utc).timestamp()
        if observed<=previous_time:
            return "already published"
        ranked=history.rank(day)[:100]
        if len(ranked)>=25:
            break
    else:
        return "waiting for observations"
    entries=[]
    for rank,r in enumerate(ranked,1):
        sid=r["sound_id"]
        entries.append(dict(r, entity_key="tiktok:"+sid, original_sound=False,
                            provider_ranks={"tiktok":rank},chart_providers=["tiktok"]))
    prepare(server,repo,entries,limit=25)
    resolved=repo.sound_matches(entries,now)
    unique={x["playable_source_id"] for x in resolved.values() if x}
    if len(unique)*5 < len(entries)*4 or len(resolved)*10 < len(entries)*9:
        return "waiting for matches"
    if not repo.claim_tiktok_refresh("regional:publish",now=now,interval=600):
        return "publish busy"
    facts=dict(method="regional_growth",observed_at=observed,edition=str(day),
               source=SITE,verification_status="ok",matched=len(unique),
               markets=sorted({m for r in entries for m in r["ranks"]}))
    repo.publish(country="GLOBAL",range_key=RANGE,entries=entries,provider_status={"tiktok":facts})
    return "published"


def daily(server, repo, path):
    now=time.time()
    today=datetime.fromtimestamp(now,timezone.utc).date()
    if not repo.claim_tiktok_refresh("regional:worker",now=now,interval=1800):
        return
    history=History(path)
    with closing(history.db):
        if repo.claim_tiktok_refresh("regional:fetch",now=now,interval=6*3600):
            log.info("Regional charts %s",collect(history,today))
        result=publish(server,repo,history,today,now)
        log.info("Regional chart %s",result)
        return result
