"""Offline MusicBrainz artist evidence. Never treat it as a recording tag."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tarfile
from contextlib import closing
import unicodedata


def normalized(name):
    return " ".join(unicodedata.normalize("NFC", name or "").casefold().split())


def compact(db):
    # Count homonyms before filtering out untagged artists.
    db.executescript("""
        CREATE TABLE styles AS
        SELECT a.mbid, a.name, a.genres, names.n=1 AS unambiguous
        FROM acts a JOIN (SELECT name,count(*) n FROM acts GROUP BY name) names USING(name)
        WHERE a.genres IS NOT NULL;
        CREATE UNIQUE INDEX style_id ON styles(mbid);
        CREATE INDEX style_name ON styles(name) WHERE unambiguous=1;
    """)


def build(archive, checksum, target):
    """Offline job. Verify the published SHA-256 before reading the artist dump."""
    with Path(archive).open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != checksum:
            raise ValueError("MusicBrainz checksum mismatch")
    temp = Path(target).with_suffix(".building")
    if temp.exists():
        raise FileExistsError(temp)
    with closing(sqlite3.connect(temp)) as db, tarfile.open(archive, "r|xz", bufsize=262144) as stream:
        db.execute("CREATE TABLE acts(name TEXT,mbid TEXT,genres TEXT)")
        member = next(m for m in stream if m.isfile() and m.name == "mbdump/artist")
        for line in stream.extractfile(member):
            artist = json.loads(line)
            tags = sorted(((g["name"], g["count"]) for g in artist.get("genres") or []
                           if (g.get("count") or 0) > 0), key=lambda pair: -pair[1])
            db.execute("INSERT INTO acts VALUES(?,?,?)", (normalized(artist["name"]),
                       artist["id"], json.dumps(tags[:10]) if tags else None))
        db.execute("CREATE INDEX by_name ON acts(name)")
        compact(db)
        db.executescript("DROP TABLE acts; VACUUM;")
    os.replace(temp, target)


def styles(folder, names=(), signals=()):
    """History can use unique exact names. Rising always requires a matching ID too."""
    path = folder / "artist-genres.sqlite"
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            out = {}
            for name in set(map(normalized, names)) - {""}:
                row = db.execute("SELECT genres FROM styles WHERE name=? AND unambiguous=1", (name,)).fetchone()
                if row:
                    out[name] = _strong(row[0])
            for item in signals:
                artist_id = item.get("musicbrainz_artist_id")
                if not artist_id:
                    continue
                row = db.execute("SELECT genres FROM styles WHERE mbid=? AND name=?",
                                 (artist_id, normalized(item.get("artist")))).fetchone()
                if row and (tags := _strong(row[0])):
                    item["artist_styles"] = tags
            return out
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return {}


def _strong(raw):
    return [normalized(name) for name, votes in json.loads(raw) if votes >= 2][:5]
