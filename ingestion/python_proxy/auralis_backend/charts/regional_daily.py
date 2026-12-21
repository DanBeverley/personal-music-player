"""Daily public rank changes. A missing or malformed chart never implies growth."""
from datetime import datetime, timedelta
import logging
import re

from .movement import timestamp

MARKETS = {"VN": "Vietnam", "JP": "Japan", "KR": "South Korea",
           "GB": "United Kingdom", "NZ": "New Zealand"}
log = logging.getLogger(__name__)


def parse(data, market, today):
    from bs4 import BeautifulSoup

    page = BeautifulSoup(data, "html.parser")
    header = page.select_one(".pagetitle")
    heading = header.get_text(strip=True).split("|")[0].strip() if header else ""
    prefix = f"Spotify Daily Chart - {MARKETS[market]} - "
    if not heading.startswith(prefix):
        raise ValueError("unexpected market")
    day = datetime.strptime(heading[len(prefix):], "%Y/%m/%d").date()
    if not 1 <= (today - day).days <= 2:
        raise ValueError("stale or incomplete chart")
    headings = [x.get_text(strip=True) for x in page.select("#spotifydaily thead th")]
    if headings[:2] != ["Pos", "P+"] or headings[6:8] != ["Streams", "Streams+"]:
        raise ValueError("unexpected chart columns")
    results = []
    seen = set()
    rows = page.select("#spotifydaily tbody tr")
    if not 80 <= len(rows) <= 200:
        raise ValueError("incomplete chart")
    for rank, row in enumerate(rows, 1):
        cells = row.find_all("td")
        if len(cells) < 8 or cells[0].get_text(strip=True) != str(rank):
            raise ValueError("broken rank sequence")
        delta = cells[1].get_text(strip=True)
        change = cells[7].get_text(strip=True).replace(",", "")
        if not re.fullmatch(r"\+\d+", delta) or not re.fullmatch(r"\+\d+", change):
            continue
        gain, increase = int(delta), int(change)
        streams = int(cells[6].get_text(strip=True).replace(",", ""))
        if gain < 5 or rank + gain > 200 or not 0 < increase < streams:
            continue
        artists = cells[2].select('a[href*="/artist/"]')
        link = cells[2].select_one('a[href*="/track/"]')
        if len(artists) != 1 or not link:
            continue
        code = link["href"].rsplit("/", 1)[-1].removesuffix(".html")
        artist, title = artists[0].get_text(strip=True), link.get_text(strip=True)
        if not artist or not title or not re.fullmatch("[a-zA-Z0-9]{22}", code) or code in seen:
            continue
        seen.add(code)
        results.append(dict(artist=artist, title=title, chart_rank=rank,
            recommendation_chart_rank_gain=gain,
            recommendation_chart_observed_at=timestamp(day + timedelta(days=1)),
            rise=dict(source="kworb_spotify", market=market, days=1, daily=gain,
                      streams_added=increase, edition=str(day), chart_track=code,
                      reason=f"Up {gain} places in {MARKETS[market]} in a day")))
    return results


def collect(session, today, sources):
    for market in MARKETS:
        url = f"https://kworb.net/spotify/country/{market.lower()}_daily.html"
        try:
            response = session.get(url, timeout=(4, 12))
            response.raise_for_status()
            rows = parse(response.content.decode("utf-8"), market, today)
        except Exception as exc:
            log.warning("Skipping %s daily chart (%s)", market, type(exc).__name__)
            if getattr(getattr(exc, "response", None), "status_code", None) in (403, 429):
                break
            continue
        sources.add(("kworb_spotify", market))
        yield from rows

    try:
        response = session.get("https://www.dnbhq.com/chart", timeout=(4, 12))
        response.raise_for_status()
        rows = drum_and_bass(response.content.decode("utf-8"), today)
    except Exception as exc:
        log.warning("Skipping weekly drum and bass chart (%s)", type(exc).__name__)
        return
    sources.add(("dnbhq", None))
    yield from rows


def drum_and_bass(data, today):
    """Weekly rank gains on the DNBHQ YouTube plays chart, dated by week end."""
    from bs4 import BeautifulSoup

    page = BeautifulSoup(data, "html.parser")
    heading = page.select_one("h1 span")
    rows = page.select(".ch-li")
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    expected = f"Week to Sunday {sunday.day} {sunday:%B}"
    if not heading or heading.get_text(strip=True) != expected or len(rows) != 40:
        raise ValueError("unexpected drum and bass edition")
    result = []
    for rank, row in enumerate(rows, 1):
        if int(row.select_one(".ch-n").get_text()) != rank:
            raise ValueError("invalid weekly chart")
        up = row.select_one(".ch-up")
        if not up:
            continue
        gain = int(up.get_text().split()[-1])
        if gain < 5 or gain + rank > 40:
            continue
        artist = row.select_one(".ch-t span").get_text(strip=False).strip()
        title = row.select_one(".ch-t b a").get_text(strip=True)
        if not artist or not title:
            continue
        result.append(dict(artist=artist, title=title, chart_rank=rank, genre="drum and bass",
            recommendation_chart_rank_gain=gain, recommendation_chart_observed_at=timestamp(sunday),
            rise=dict(source="dnbhq", days=7, weekly=gain, edition=str(sunday),
                      reason=f"Up {gain} places on the weekly DNBHQ chart")))
    return result
