"""ChoCo source: search a local copy of the Chord Corpus (chords only, no melody).

ChoCo (de Berardinis et al., 2023) gathers about 20,000 chord annotations from 18
datasets into JAMS files, one folder per **partition** under ``partitions/``. Its
repository states that data and code are released under CC BY 4.0, "with the
exception of data derived from *Chordify Annotator Subjectivity Dataset*, *Mozart
Piano Sonata*, and *Jazz Audio-Aligned Harmony* data", which are CC BY-NC-SA 4.0.
Hits are therefore :attr:`License.PERMISSIVE`, except those of these three
partitions, which are :attr:`License.NONCOMMERCIAL`.

Point the source at a clone::

    git clone --depth 1 https://github.com/smashub/choco

Search reads each partition's ``choco/meta.csv`` (title, performer or composer); a
partition without one is not searched. :meth:`~ChoCoSource.fetch` returns the
local ``.jams`` path.
"""

from __future__ import annotations

import csv
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import List, Optional

from scoreseek._match import match_score
from scoreseek.base import License, ScoreRef
from scoreseek.sources.base import Source
from scoreseek.sources.lakh import _is_safe

REPO_URL = "https://github.com/smashub/choco"

#: Partitions the repository releases under CC BY-NC-SA 4.0 instead of CC BY 4.0.
NONCOMMERCIAL_PARTITIONS = frozenset({"chordify", "jaah", "mozart-piano-sonatas"})

#: The ``meta.csv`` columns that name a title and a person, in order of preference:
#: the partitions do not agree on them.
TITLE_COLUMNS = ("title", "track_title", "file_title")
PERSON_COLUMNS = (
    "track_performer",
    "file_performer",
    "performers",
    "performer",
    "file_artists",
    "composers",
)


def _first(row: dict, columns: tuple) -> str:
    return next((v.strip() for c in columns if (v := row.get(c) or "").strip()), "")


class ChoCoSource(Source):
    """Search a local ChoCo checkout (chord annotations as JAMS; no melody).

    Args:
        root: The repository folder (holding ``partitions/``).
        partitions: The partitions to search (default: every one that has a ``meta.csv``).
        name: Registry name (default ``'choco'``).
    """

    name = "choco"
    license = License.PERMISSIVE

    def __init__(self, root, *, partitions=None, name: str = "choco"):
        self.name = name
        self.root = Path(root).expanduser()
        found = sorted(
            p.parent.parent.name for p in self.root.glob("partitions/*/choco/meta.csv")
        )
        if not found:
            raise FileNotFoundError(
                f"No partitions/*/choco/meta.csv under {self.root}. "
                f"Clone it once: git clone --depth 1 {REPO_URL}"
            )
        unknown = sorted(set(partitions or ()) - set(found))
        if unknown:
            raise ValueError(f"no partition(s) {unknown}; available: {found}")
        self.partitions = tuple(partitions) if partitions else tuple(found)

    @cached_property
    def _rows(self) -> List[dict]:
        rows = []
        for partition in self.partitions:
            meta = self.root / "partitions" / partition / "choco" / "meta.csv"
            with meta.open(encoding="utf-8", errors="replace", newline="") as f:
                for row in csv.DictReader(f):
                    # the recorded path is relative to where ChoCo was built: keep the file name
                    file = PurePosixPath(row.get("jams_path") or "").name
                    if not file:
                        continue
                    rows.append(
                        {
                            "id": f"partitions/{partition}/choco/jams/{file}",
                            "title": _first(row, TITLE_COLUMNS) or row.get("id", ""),
                            "person": _first(row, PERSON_COLUMNS),
                            "partition": partition,
                        }
                    )
        return rows

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each annotation's title and performer or composer."""
        hits = []
        for row in self._rows:
            score = match_score(
                query,
                title,
                composer,
                cand_title=row["title"],
                cand_composer=row["person"],
            )
            if score is None:
                continue
            partition = row["partition"]
            hits.append(
                self._ref(
                    title=row["title"],
                    id=row["id"],
                    composer=row["person"],
                    license=(
                        License.NONCOMMERCIAL
                        if partition in NONCOMMERCIAL_PARTITIONS
                        else self.license
                    ),
                    formats=("jams",),
                    url=f"{REPO_URL}/blob/main/{row['id']}",
                    score=score,
                    metadata={
                        "dataset": "choco",
                        "partition": partition,
                        "has_melody": False,
                        "has_chords": True,
                        "section": "",
                    },
                )
            )
        hits.sort(key=lambda r: -r.score)
        return hits[:limit]

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Return the local ``.jams`` path."""
        if fmt not in (None, "jams"):
            raise ValueError(f"choco serves JAMS only, not {fmt!r}")
        if not _is_safe(ref.id) or not ref.id.startswith("partitions/"):
            raise ValueError(f"refusing unsafe path {ref.id!r}")
        path = self.root / ref.id
        if not path.exists():
            raise FileNotFoundError(f"{path} is gone; re-clone {REPO_URL}")
        return str(path)
