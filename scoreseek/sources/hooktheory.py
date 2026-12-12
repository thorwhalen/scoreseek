"""Hooktheory source: search the TheoryTab segments released with Sheet Sage.

Hooktheory's TheoryTab is a crowd-sourced database of pop-song **segments**
(a chorus, a verse, an intro...) annotated *functionally*: the melody as scale
degrees, the chords as degrees of the key (with inversion, applied/secondary
chords and borrowed chords), the key and mode, the meter, and a YouTube
alignment. Donahue, Thickstun and Liang released ~26K of these segments
(~15K songs) with Sheet Sage (ISMIR 2022) under **CC BY-NC-SA 3.0**, so hits are
tagged :attr:`License.NONCOMMERCIAL` (opt in with ``allow_copyrighted=True``).
Hooktheory's own terms forbid scraping their site; this source never touches it:
it reads the published research files you downloaded.

Download once (opt-in) with :func:`download`, or by hand from
``https://github.com/chrisdonahue/sheetsage-data/tree/main/hooktheory``:

* ``Hooktheory_Raw.json.gz`` (96 MB, recommended): the native functional
  format, with proper artist/song names and the **section label** of each segment.
* ``Hooktheory.json.gz`` (20 MB): the simplified, MIR-friendly format, with a
  *refined* beat-to-time alignment against the YouTube audio.

Point the source at the folder holding one or both files (or at one file). With
both, each segment gets the raw annotation plus the refined alignment. The first
search builds a small stdlib ``sqlite3`` index next to the cache (a few seconds,
once); after that a search reads only the index, and :meth:`~HooktheorySource.fetch`
writes the one segment a hit points at as ``<id>.hooktheory.json``.

A hit is one segment, not a whole song: ``metadata["section"]`` names it, and
``metadata`` also carries the mode, the YouTube id and the segment's span in the
audio, so derived features can always be traced back to song, section and time.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
from functools import cached_property
from pathlib import Path
from typing import Iterator, List, Optional

from scoreseek import _http
from scoreseek._match import match_score
from scoreseek.base import License, ScoreRef
from scoreseek.sources.base import Source

DATA_URL = (
    "https://github.com/chrisdonahue/sheetsage-data/raw/refs/heads/main/hooktheory"
)
RAW_FILE = "Hooktheory_Raw.json.gz"
SIMPLE_FILE = "Hooktheory.json.gz"
FORMAT = "hooktheory_json"

#: The keys of a raw record's ``json`` field worth keeping (the rest is editor UI state).
_MUSIC_KEYS = (
    "version",
    "chords",
    "notes",
    "keys",
    "tempos",
    "meters",
    "sections",
    "endBeat",
    "pickup",
    "youtube",
)
#: Bulky or editor-only fields dropped from a raw record's ``json_api``.
_API_DROP = ("xmlData", "jsonData", "dotDNAbin")
_INDEX_VERSION = "1"


def download(target, *, raw: bool = True, simplified: bool = True) -> Path:
    """Download the Sheet Sage Hooktheory files into ``target`` (a folder); return it.

    ``raw`` fetches ``Hooktheory_Raw.json.gz`` (96 MB, has section labels),
    ``simplified`` fetches ``Hooktheory.json.gz`` (20 MB, has refined alignment).
    Files already present are kept.
    """
    target = Path(target).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    wanted = [name for name, on in ((RAW_FILE, raw), (SIMPLE_FILE, simplified)) if on]
    for name in wanted:
        out = target / name
        if not out.exists():
            data = _http.get_bytes(f"{DATA_URL}/{name}", timeout=300)
            out.write_bytes(data)
    return target


def _slim_raw(rec: dict) -> dict:
    """A raw record minus editor state and the XML duplicate of the annotation."""
    api = {k: v for k, v in (rec.get("json_api") or {}).items() if k not in _API_DROP}
    music = rec.get("json") or {}
    return {
        "id": rec.get("hash"),
        "split": rec.get("split"),
        "urls": rec.get("urls"),
        "youtube": rec.get("youtube"),
        "meta": api,
        "json": {k: music[k] for k in _MUSIC_KEYS if k in music},
    }


def _unslug(slug: str) -> str:
    return (slug or "").replace("-", " ").strip()


def _row(rec: dict) -> dict:
    """The searchable columns of a merged segment record."""
    meta = rec.get("meta") or {}
    hook = rec.get("hooktheory") or {}
    keys = (rec.get("json") or {}).get("keys") or []
    yt = rec.get("youtube") or {}
    return {
        "id": rec["id"],
        "artist": meta.get("artist") or _unslug(hook.get("artist", "")),
        "song": meta.get("song") or _unslug(hook.get("song", "")),
        "section": meta.get("section") or "",
        "mode": (keys[0].get("scale") if keys else "") or "",
        "tonic": (keys[0].get("tonic") if keys else "") or "",
        "youtube_id": yt.get("id") or "",
        "split": (rec.get("split") or "").lower(),
        "tags": ",".join(rec.get("tags") or ()),
        "url": (rec.get("urls") or {}).get("song", "")
        or (hook.get("urls") or {}).get("song", ""),
    }


_COLUMNS = (
    "id",
    "artist",
    "song",
    "section",
    "mode",
    "tonic",
    "youtube_id",
    "split",
    "tags",
    "url",
)


class HooktheorySource(Source):
    """Search the Sheet Sage release of Hooktheory TheoryTab segments.

    Args:
        path: Folder holding ``Hooktheory_Raw.json.gz`` and/or ``Hooktheory.json.gz``,
            or the path of one of them.
        name: Registry name (default ``'hooktheory'``).
        index_dir: Where the sqlite index lives (default: scoreseek's cache dir).
        require_melody: Skip segments with no melody notes (default ``True``:
            a segment without melody is a chord loop, not a lead sheet).
    """

    name = "hooktheory"
    license = License.NONCOMMERCIAL
    uniform_license = True

    def __init__(
        self,
        path,
        *,
        name: str = "hooktheory",
        index_dir=None,
        require_melody: bool = True,
    ):
        self.name = name
        self.path = Path(path).expanduser()
        self.raw_path, self.simple_path = self._locate(self.path)
        self.index_dir = Path(index_dir) if index_dir else _http.cache_dir("hooktheory")
        self.require_melody = require_melody

    @staticmethod
    def _locate(path: Path):
        if path.is_dir():
            raw, simple = path / RAW_FILE, path / SIMPLE_FILE
            raw, simple = (
                (raw if raw.exists() else None),
                (simple if simple.exists() else None),
            )
        elif path.exists():
            is_raw = "raw" in path.name.lower()
            raw, simple = (path, None) if is_raw else (None, path)
        else:
            raw = simple = None
        if raw is None and simple is None:
            raise FileNotFoundError(
                f"No Hooktheory data at {path}. Download it once with "
                f"scoreseek.sources.hooktheory.download({str(path)!r}) "
                f"or from {DATA_URL}/{RAW_FILE} (96 MB, recommended)."
            )
        return raw, simple

    # ---------------------------------------------------------------- index

    def _records(self) -> Iterator[dict]:
        """Merged segment records: raw annotation + simplified tags and alignment."""

        def load(p):
            with gzip.open(p, "rt", encoding="utf-8") as f:
                return json.load(f)

        simple = load(self.simple_path) if self.simple_path else {}
        if self.raw_path:
            for key, rec in load(self.raw_path).items():
                if not rec.get("json"):
                    continue
                out = _slim_raw(rec)
                extra = simple.get(key) or {}
                out["tags"] = extra.get("tags", [])
                out["alignment"] = extra.get("alignment")
                yield out
        else:
            for key, rec in simple.items():
                yield {"id": key, **rec}

    @cached_property
    def _db_path(self) -> Path:
        sources = [p for p in (self.raw_path, self.simple_path) if p]
        stamp = "-".join(f"{p.stat().st_size}" for p in sources)
        return self.index_dir / f"index-v{_INDEX_VERSION}-{stamp}.sqlite"

    def _db(self) -> sqlite3.Connection:
        db_path = self._db_path
        if not db_path.exists():
            self._build_index(db_path)
        return sqlite3.connect(db_path)

    def _build_index(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = db_path.with_suffix(".building")
        tmp.unlink(missing_ok=True)
        con = sqlite3.connect(tmp)
        cols = ", ".join(f"{c} TEXT" for c in _COLUMNS)
        con.execute(f"CREATE TABLE seg ({cols}, has_melody INTEGER, record TEXT)")
        rows = []
        for rec in self._records():
            r = _row(rec)
            music = rec.get("json") or rec.get("annotations") or {}
            notes = music.get("notes") or music.get("melody") or []
            has_melody = any(not n.get("isRest") for n in notes)
            rows.append((*(r[c] for c in _COLUMNS), int(has_melody), json.dumps(rec)))
        marks = ", ".join("?" * (len(_COLUMNS) + 2))
        con.executemany(f"INSERT INTO seg VALUES ({marks})", rows)
        con.execute("CREATE UNIQUE INDEX seg_id ON seg(id)")
        con.commit()
        con.close()
        tmp.replace(db_path)

    @cached_property
    def _rows(self) -> List[dict]:
        """The searchable columns of every segment (read once from the index)."""
        where = " WHERE has_melody = 1" if self.require_melody else ""
        with self._db() as con:
            cur = con.execute(f"SELECT {', '.join(_COLUMNS)} FROM seg{where}")
            return [dict(zip(_COLUMNS, row)) for row in cur]

    # ---------------------------------------------------------------- Source

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each segment's song and artist names."""
        hits = []
        for row in self._rows:
            score = match_score(
                query,
                title,
                composer,
                cand_title=row["song"],
                cand_composer=row["artist"],
            )
            if score is None:
                continue
            hits.append(self._hit(row, score))
        hits.sort(key=lambda r: -r.score)
        return hits[:limit]

    def _hit(self, row: dict, score: float) -> ScoreRef:
        return self._ref(
            title=row["song"],
            id=row["id"],
            composer=row["artist"],
            formats=(FORMAT,),
            url=row["url"],
            score=score,
            metadata={
                "section": row["section"],
                "mode": row["mode"],
                "tonic": row["tonic"],
                "youtube_id": row["youtube_id"],
                "split": row["split"],
                "tags": tuple(t for t in row["tags"].split(",") if t),
                "dataset": "hooktheory-sheetsage",
            },
        )

    def record(self, segment_id: str) -> dict:
        """The full annotation record of one segment, as a dict."""
        with self._db() as con:
            row = con.execute(
                "SELECT record FROM seg WHERE id = ?", (segment_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"No Hooktheory segment {segment_id!r}")
        return json.loads(row[0])

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Write the segment's annotation as ``<id>.hooktheory.json``; return its path."""
        if fmt not in (None, FORMAT, "json"):
            raise ValueError(
                f"hooktheory serves {FORMAT!r} only, not {fmt!r}; convert it "
                f"with a music format cast"
            )
        out = self.index_dir / "segments" / f"{ref.id}.hooktheory.json"
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(self.record(ref.id)), encoding="utf-8")
        return str(out)

    def __iter__(self) -> Iterator[ScoreRef]:
        """Every segment as a hit, in index order (for corpus-wide walks)."""
        return (self._hit(row, 0.3) for row in self._rows)
