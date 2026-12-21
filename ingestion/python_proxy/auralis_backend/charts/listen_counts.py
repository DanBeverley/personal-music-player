"""Daily public listen counts. Heavy dependencies stay out of the API process."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tarfile
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ARCHIVE = "https://data.metabrainz.org/pub/musicbrainz/listenbrainz/incremental/"
MAX_DOWNLOAD = 2_000_000_000


def editions(index: str, day: date):
    # Some days also have a nearly empty export. Check the actual interval.
    pattern = rf'href="listenbrainz-(dump-\d+-{day:%Y%m%d}-\d{{6}}-incremental)/"'
    for name in sorted(set(re.findall(pattern, index))):
        yield f"{ARCHIVE}listenbrainz-{name}/listenbrainz-spark-{name}.tar"


def download(session, url, path):
    checksum = session.get(url + ".sha256", timeout=20)
    checksum.raise_for_status()
    expected = checksum.text.strip().split()[0]
    digest = hashlib.sha256()
    with session.get(url, stream=True, timeout=(10, 60)) as response:
        response.raise_for_status()
        with path.open("wb") as sink:
            for block in response.iter_content(1024 * 1024):
                if sink.tell() + len(block) > MAX_DOWNLOAD:
                    raise ValueError("oversize archive")
                digest.update(block)
                sink.write(block)
    if digest.hexdigest() != expected:
        raise ValueError("checksum mismatch")


def extract(path, day):
    with tarfile.open(path, "r:") as tar:
        files = {Path(m.name).name: m for m in tar if m.isfile()}
        for key, target in (("START_TIMESTAMP", day), ("END_TIMESTAMP", day + timedelta(days=1))):
            stamp = datetime.fromisoformat(tar.extractfile(files[key]).read(128).decode().strip())
            midnight = datetime.combine(target, datetime.min.time(), tzinfo=timezone.utc)
            if abs((stamp - midnight).total_seconds()) > 300:
                raise ValueError("wrong listen interval")
        parts = [m for name, m in files.items() if name.endswith(".parquet")]
        if not parts:
            raise ValueError("no parquet")
        for i, member in enumerate(parts):
            with (path.parent / f"part{i}.parquet").open("wb") as sink:
                shutil.copyfileobj(tar.extractfile(member), sink, 1024 * 1024)


def aggregate(temp, day):
    import duckdb

    # Never publish raw listener IDs. UTC event time excludes historical imports.
    with duckdb.connect(config={"threads": 2, "memory_limit": "384MB",
                                "temp_directory": str(temp / "spill")}) as db:
        events = db.read_parquet(str(temp / "part*.parquet"))
        if "artist_credit_mbids" not in events.columns:
            events = events.project("*, NULL::VARCHAR[] AS artist_credit_mbids")
        events.create_view("events")
        db.execute("""CREATE TEMP TABLE active AS
            SELECT lower(trim(artist_name)) artist, lower(trim(recording_name)) title,
                   user_id, recording_mbid,
                   CASE WHEN len(artist_credit_mbids)=1 AND recording_mbid IS NOT NULL
                        THEN artist_credit_mbids[1] END artist_mbid
            FROM events WHERE listened_at >= ? AND listened_at < ?
              AND length(trim(artist_name)) BETWEEN 1 AND 200
              AND length(trim(recording_name)) BETWEEN 1 AND 300""",
                   [day, day + timedelta(days=1)])
        people = db.execute("SELECT count(distinct user_id) FROM active").fetchone()[0]
        if people < 1000:
            raise ValueError("insufficient active listeners")
        # Split by recording to bound the exact distinct-count hash tables.
        db.execute("""CREATE TEMP TABLE counts AS SELECT artist, title, user_id AS listeners,
                      recording_mbid AS mbid, artist_mbid FROM active LIMIT 0""")
        for bucket in range(8):
            db.execute("""INSERT INTO counts
                SELECT artist, title, count(distinct user_id), min(recording_mbid),
                       CASE WHEN count(distinct artist_mbid)=1 AND count(artist_mbid)=count(recording_mbid)
                            THEN min(artist_mbid) END
                FROM active WHERE hash(artist,title) % 8 = ?
                GROUP BY artist,title HAVING count(distinct user_id) >= 3
                AND count(distinct recording_mbid) <= 1""", [bucket])
        db.sql(f"SELECT *, {people} AS population FROM counts").write_parquet(
            str(temp / "counts.parquet"), compression="zstd")


def collect_day(session, index, day, directory):
    target = directory / f"counts-{day}.parquet"
    if target.is_file():
        return
    with tempfile.TemporaryDirectory(dir=directory) as work:
        temp = Path(work)
        archive = temp / "export.tar"
        for url in editions(index, day + timedelta(days=1)):
            download(session, url, archive)
            try:
                extract(archive, day)
            except (ValueError, KeyError, tarfile.TarError):
                continue
            aggregate(temp, day)
            os.replace(temp / "counts.parquet", target)
            return
    raise ValueError("no complete ListenBrainz edition")
