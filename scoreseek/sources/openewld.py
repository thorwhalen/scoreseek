"""OpenEWLD source: search a local copy of the Open Enhanced Wikifonia Leadsheet Dataset.

OpenEWLD (Simonetta et al., 2018) is the public-domain subset of EWLD: about 500
**lead sheets** (melody with chord symbols, MusicXML ``.mxl``) from the Wikifonia
collection, whose songs and composers are out of copyright. The repository is MIT
licensed and the songs are public domain, so hits are :attr:`License.PUBLIC_DOMAIN`.

Point the source at a clone::

    git clone --depth 1 https://github.com/00sapo/OpenEWLD

Search reads the bundled SQLite catalogue (title, authors, genres, language);
:meth:`~OpenEWLDSource.fetch` returns the local ``.mxl`` path (format ``"mxl"``).
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from functools import cached_property
from pathlib import Path
from typing import List, Optional

from scoreseek._match import match_score
from scoreseek.base import License, ScoreRef
from scoreseek.sources.base import Source
from scoreseek.sources.lakh import _is_safe

REPO_URL = "https://github.com/00sapo/OpenEWLD"


class OpenEWLDSource(Source):
    """Search a local OpenEWLD checkout (public-domain lead sheets, MusicXML).

    Args:
        root: The repository folder (holding ``OpenEWLD.db`` and ``dataset/``).
        name: Registry name (default ``'openewld'``).
    """

    name = "openewld"
    license = License.PUBLIC_DOMAIN
    uniform_license = True

    def __init__(self, root, *, name: str = "openewld"):
        self.name = name
        self.root = Path(root).expanduser()
        if not (self.root / "OpenEWLD.db").exists():
            raise FileNotFoundError(
                f"No OpenEWLD.db under {self.root}. Clone it once: git clone --depth 1 {REPO_URL}"
            )

    @cached_property
    def _rows(self) -> List[dict]:
        uri = f"file:{self.root / 'OpenEWLD.db'}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as con:
            works = con.execute(
                "select id, title, language, path_leadsheet from works"
            ).fetchall()
            authors = {}
            for wid, name in con.execute("select id, author from work_author"):
                authors.setdefault(wid, []).append(name)
            genres = {}
            for wid, genre in con.execute(
                "select id, genre from work_genres order by occurrences desc"
            ):
                genres.setdefault(wid, []).append(genre)
        return [
            {
                "id": path,
                "title": title,
                "authors": [a for a in authors.get(wid, []) if a != "[Traditional]"]
                or authors.get(wid, []),
                "language": language or "",
                "genres": genres.get(wid, []),
            }
            for wid, title, language, path in works
        ]

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each lead sheet's title and authors."""
        hits = []
        for row in self._rows:
            authors = ", ".join(row["authors"])
            score = match_score(
                query, title, composer, cand_title=row["title"], cand_composer=authors
            )
            if score is None:
                continue
            hits.append(
                self._ref(
                    title=row["title"],
                    id=row["id"],
                    composer=authors,
                    formats=("mxl",),
                    url=f"{REPO_URL}/blob/master/{row['id']}",
                    score=score,
                    metadata={
                        "dataset": "openewld",
                        "has_melody": True,
                        "has_chords": True,
                        "section": "",
                        "language": row["language"],
                        "genres": row["genres"],
                    },
                )
            )
        hits.sort(key=lambda r: -r.score)
        return hits[:limit]

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Return the local ``.mxl`` path."""
        if fmt not in (None, "mxl", "musicxml"):
            raise ValueError(f"openewld serves MusicXML (.mxl) only, not {fmt!r}")
        if not _is_safe(ref.id) or not ref.id.startswith("dataset/"):
            raise ValueError(f"refusing unsafe path {ref.id!r}")
        path = self.root / ref.id
        if not path.exists():
            raise FileNotFoundError(f"{path} is gone; re-clone {REPO_URL}")
        return str(path)
