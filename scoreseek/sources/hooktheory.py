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
* ``Hooktheory.json.gz`` (20 MB): the simplified, MIR-friendly format: pitch
  content resolved to pitch classes (key as tonic + scale intervals, chords as
  root + intervals + inversion) and a *refined* beat-to-time alignment.

Point the source at the folder holding one or both files (or at one file). With
both, each segment record carries the raw annotation (``json``, ``meta``) and the
simplified one (``annotations``, ``alignment``, ``tags``). The first search builds
a ``sqlite3`` index in the cache (streamed: tens of seconds and a few hundred MB
of memory for the full release, ~100-200 MB on disk, compressed); after that a
search reads only the index, and :meth:`~HooktheorySource.fetch` writes the one
segment a hit points at as a ``.hooktheory.json`` file.

A hit is one segment, not a whole song: ``metadata["section"]`` names it, and
``metadata`` also carries the mode, the tonic and the YouTube id, so derived
features can always be traced back to song, section and time.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
import zlib
from contextlib import closing
from functools import cached_property
from pathlib import Path
from typing import IO, Iterator, List, Optional, Tuple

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
_INDEX_VERSION = "2"
_PITCH_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
#: Simplified-format ``scale_degree_intervals`` -> the raw format's scale name.
_SCALE_STEPS = {
    (2, 2, 1, 2, 2, 2): "major",
    (2, 1, 2, 2, 1, 2): "minor",
    (2, 2, 1, 2, 2, 1): "mixolydian",
    (2, 1, 2, 2, 2, 1): "dorian",
    (2, 2, 2, 1, 2, 2): "lydian",
    (1, 2, 2, 2, 1, 2): "phrygian",
    (1, 2, 2, 1, 2, 2): "locrian",
    (2, 1, 2, 2, 1, 3): "harmonicMinor",
    (1, 3, 1, 2, 1, 2): "phrygianDominant",
}


def download(target, *, raw: bool = True, simplified: bool = True) -> Path:
    """Download the Sheet Sage Hooktheory files into ``target`` (a folder); return it.

    ``raw`` fetches ``Hooktheory_Raw.json.gz`` (96 MB, has section labels),
    ``simplified`` fetches ``Hooktheory.json.gz`` (20 MB, has resolved pitches and
    the refined alignment). Files already present are kept.
    """
    target = Path(target).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    wanted = [name for name, on in ((RAW_FILE, raw), (SIMPLE_FILE, simplified)) if on]
    for name in wanted:
        out = target / name
        if not out.exists():
            data = _http.get_bytes(f"{DATA_URL}/{name}", timeout=300)
            _atomic_write(out, data)
    return target


def iter_json_object(fileobj: IO[str], *, chunk_size: int = 1 << 20):
    """Yield ``(key, value)`` pairs of a top-level JSON object, one at a time.

    Streams the text so only one value (plus a chunk) is in memory at once: the
    raw Hooktheory release is 1.5 GB of JSON once decompressed.

    >>> import io
    >>> list(iter_json_object(io.StringIO('{"a": [1, 2], "b": {"c": 3}}'), chunk_size=3))
    [('a', [1, 2]), ('b', {'c': 3})]
    """
    decoder = json.JSONDecoder()
    buf, pos, eof = "", 0, False

    def more():
        nonlocal buf, pos, eof
        chunk = fileobj.read(chunk_size)
        eof = not chunk
        buf, pos = buf[pos:] + chunk, 0

    def skip(chars):
        nonlocal pos
        while True:
            while pos < len(buf) and buf[pos] in chars:
                pos += 1
            if pos < len(buf) or eof:
                return
            more()

    def decode():
        nonlocal pos
        while True:
            try:
                value, end = decoder.raw_decode(buf, pos)
            except json.JSONDecodeError:
                if eof:
                    raise
                more()
                continue
            if end == len(buf) and not eof:  # a number may continue in the next chunk
                more()
                continue
            pos = end
            return value

    more()
    skip(" \t\r\n")
    if buf[pos : pos + 1] != "{":
        raise ValueError("expected a JSON object")
    pos += 1
    while True:
        skip(" \t\r\n,")
        if buf[pos : pos + 1] == "}" or (eof and pos >= len(buf)):
            return
        key = decode()
        skip(" \t\r\n:")
        yield key, decode()


def _atomic_write(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a private temp file and an atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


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


def _key_of(rec: dict) -> Tuple[str, str]:
    """``(mode, tonic)`` from the raw keys, else from the simplified ones."""
    keys = (rec.get("json") or {}).get("keys") or []
    if keys:
        return keys[0].get("scale") or "", keys[0].get("tonic") or ""
    simple = (rec.get("annotations") or {}).get("keys") or []
    if simple:
        steps = tuple(simple[0].get("scale_degree_intervals") or ())
        pc = simple[0].get("tonic_pitch_class")
        tonic = _PITCH_NAMES[pc % 12] if isinstance(pc, int) else ""
        return _SCALE_STEPS.get(steps, ""), tonic
    return "", ""


def _has_melody(rec: dict) -> bool:
    raw_notes = (rec.get("json") or {}).get("notes")
    if raw_notes is not None:
        return any(not n.get("isRest") for n in raw_notes)
    return bool((rec.get("annotations") or {}).get("melody"))


def _row(rec: dict) -> dict:
    """The searchable columns of a merged segment record."""
    meta = rec.get("meta") or {}
    hook = rec.get("hooktheory") or {}
    mode, tonic = _key_of(rec)
    return {
        "id": rec["id"],
        "artist": meta.get("artist") or _unslug(hook.get("artist", "")),
        "song": meta.get("song") or _unslug(hook.get("song", "")),
        "section": meta.get("section") or "",
        "mode": mode,
        "tonic": tonic,
        "youtube_id": (rec.get("youtube") or {}).get("id") or "",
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


def _segment_filename(segment_id: str) -> str:
    """A cache file name that stays unique on case-insensitive file systems.

    Hooktheory ids are case-sensitive (``nRPxeV--ob_`` and ``nRPxev--ob_`` are two
    songs), so the name carries a hash of the exact id.
    """
    digest = hashlib.sha1(segment_id.encode()).hexdigest()[:12]
    return f"{digest}-{segment_id}.hooktheory.json"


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
            raw = raw if raw.exists() else None
            simple = simple if simple.exists() else None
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

    @cached_property
    def _stamp(self) -> str:
        """Identifies the data files' version (size and modification time)."""
        parts = []
        for p in (self.raw_path, self.simple_path):
            if p:
                st = p.stat()
                parts.append(f"{p.name}:{st.st_size}:{st.st_mtime_ns}")
        digest = hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]
        return f"v{_INDEX_VERSION}-{digest}"

    @property
    def _db_path(self) -> Path:
        return self.index_dir / f"index-{self._stamp}.sqlite"

    def _connect(self) -> sqlite3.Connection:
        if not self._db_path.exists():
            self._build_index()
        return sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)

    def _build_index(self) -> None:
        """Stream the data files into a fresh sqlite index, then publish it atomically."""
        self.index_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.index_dir, prefix=".building-")
        os.close(fd)
        try:
            with closing(sqlite3.connect(tmp)) as con:
                self._fill(con)
                con.commit()
            os.replace(tmp, self._db_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        for old in self.index_dir.glob("index-*.sqlite"):  # earlier data versions
            if old != self._db_path:
                old.unlink(missing_ok=True)

    def _fill(self, con: sqlite3.Connection) -> None:
        cols = ", ".join(f"{c} TEXT" for c in _COLUMNS)
        con.execute(f"CREATE TABLE seg ({cols}, has_melody INTEGER, record BLOB)")
        con.execute("CREATE TABLE simple (id TEXT PRIMARY KEY, record BLOB)")

        def stream(path):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                yield from iter_json_object(f)

        def pack(rec):
            return zlib.compress(json.dumps(rec).encode())

        if self.simple_path:
            con.executemany(
                "INSERT OR REPLACE INTO simple VALUES (?, ?)",
                ((k, pack(v)) for k, v in stream(self.simple_path)),
            )

        def merged() -> Iterator[dict]:
            if not self.raw_path:
                rows = con.execute("SELECT id, record FROM simple").fetchall()
                for key, blob in rows:
                    yield {"id": key, **json.loads(zlib.decompress(blob))}
                return
            for key, rec in stream(self.raw_path):
                if not rec.get("json"):
                    continue
                out = _slim_raw(rec)
                found = con.execute(
                    "SELECT record FROM simple WHERE id = ?", (key,)
                ).fetchone()
                extra = json.loads(zlib.decompress(found[0])) if found else {}
                for field in ("tags", "alignment", "annotations"):
                    out[field] = extra.get(field)
                yield out

        marks = ", ".join("?" * (len(_COLUMNS) + 2))
        batch = []
        for rec in merged():  # batched: `merged` reads `con` between inserts
            r = _row(rec)
            batch.append((*(r[c] for c in _COLUMNS), int(_has_melody(rec)), pack(rec)))
            if len(batch) >= 1000:
                con.executemany(f"INSERT INTO seg VALUES ({marks})", batch)
                batch.clear()
        con.executemany(f"INSERT INTO seg VALUES ({marks})", batch)
        con.execute("DROP TABLE simple")
        con.execute("CREATE UNIQUE INDEX seg_id ON seg(id)")

    @cached_property
    def _rows(self) -> List[dict]:
        """The searchable columns of every segment (read once from the index)."""
        where = " WHERE has_melody = 1" if self.require_melody else ""
        with closing(self._connect()) as con:
            cur = con.execute(
                f"SELECT {', '.join(_COLUMNS)}, has_melody FROM seg{where}"
            )
            return [
                {**dict(zip(_COLUMNS, row)), "has_melody": bool(row[-1])} for row in cur
            ]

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
                "dataset": "hooktheory-sheetsage",
                "section": row["section"],
                "mode": row["mode"],
                "tonic": row["tonic"],
                "has_melody": row["has_melody"],
                "has_chords": True,
                "youtube_id": row["youtube_id"],
                "split": row["split"],
                "tags": tuple(t for t in row["tags"].split(",") if t),
            },
        )

    def record(self, segment_id: str) -> dict:
        """The full annotation record of one segment, as a dict."""
        with closing(self._connect()) as con:
            row = con.execute(
                "SELECT record FROM seg WHERE id = ?", (segment_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"No Hooktheory segment {segment_id!r}")
        return json.loads(zlib.decompress(row[0]))

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Write the segment's annotation as a ``.hooktheory.json`` file; return its path."""
        if fmt not in (None, FORMAT, "json"):
            raise ValueError(
                f"hooktheory serves {FORMAT!r} only, not {fmt!r}; convert it "
                f"with a music format cast"
            )
        out = self.index_dir / f"segments-{self._stamp}" / _segment_filename(ref.id)
        if out.exists():
            try:
                if json.loads(out.read_text(encoding="utf-8")).get("id") == ref.id:
                    return str(out)
            except ValueError:
                pass  # a damaged cache file: rewrite it
        _atomic_write(out, json.dumps(self.record(ref.id)).encode("utf-8"))
        return str(out)

    def __iter__(self) -> Iterator[ScoreRef]:
        """Every segment as a hit, in index order (for corpus-wide walks)."""
        return (self._hit(row, 0.3) for row in self._rows)
