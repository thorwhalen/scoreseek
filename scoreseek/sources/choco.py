"""ChoCo source: search a local copy of the Chord Corpus (chords only, no melody).

ChoCo (de Berardinis et al., 2023) gathers chord annotations from 18 datasets into
JAMS files, one folder per **partition** under ``partitions/`` (two partitions have
sub-folders, such as ``ireal-pro/choco/forum``). Its repository states that data and
code are released under CC BY 4.0, "with the exception of data derived from
*Chordify Annotator Subjectivity Dataset*, *Mozart Piano Sonata*, and *Jazz
Audio-Aligned Harmony* data", which are CC BY-NC-SA 4.0. So hits of those three
partitions are :attr:`License.NONCOMMERCIAL`. The partitions built from charts that
users uploaded or scanned (iReal Pro, Band-in-a-Box, Wikifonia, the Real Book) are
:attr:`License.GRAY`: the dataset cannot grant a licence on the songs underneath.
The rest are :attr:`License.PERMISSIVE`.

Point the source at a clone::

    git clone --depth 1 https://github.com/smashub/choco

Search reads each partition's ``meta.csv`` files (title, performers and composers); a
partition without one is not searched, and one without a title column (the jazz
corpus) is found by id only. :meth:`~ChoCoSource.fetch` returns the local ``.jams``
path.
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

#: Partitions of charts that users uploaded or scanned: no licence on the songs.
GRAY_PARTITIONS = frozenset(
    {"biab-internet-corpus", "ireal-pro", "real-book", "wikifonia"}
)

#: Partitions the repository releases under CC BY 4.0. A partition in none of the
#: three sets (added or renamed since) is tagged gray until someone reads its terms.
PERMISSIVE_PARTITIONS = frozenset(
    {
        "billboard",
        "isophonics",
        "jazz-corpus",
        "nottingham",
        "robbie-williams",
        "rock-corpus",
        "rwc-pop",
        "schubert-winterreise",
        "uspop2002",
        "weimar",
        "when-in-rome",
    }
)

#: The ``meta.csv`` columns that name a title (first one filled wins) and people
#: (all of them): the partitions do not agree on them.
TITLE_COLUMNS = ("title", "track_title", "file_title", "score_title")
PERSON_COLUMNS = (
    "track_performer",
    "file_performer",
    "performers",
    "performer",
    "file_artists",
    "artists",
    "file_authors",
    "score_authors",
    "composers",
    "composer",
    "score_composers",
)


def _first(row: dict, columns: tuple) -> str:
    return next((v.strip() for c in columns if (v := row.get(c) or "").strip()), "")


def _people(row: dict) -> str:
    """Every person a row names, once each; a ``"['A', 'B']"`` cell loses its syntax.

    >>> _people({'performers': 'Ann', 'composers': "['Bee', 'Cy']", 'composer': 'Ann'})
    'Ann, Bee, Cy'
    """
    names: dict = {}
    for column in PERSON_COLUMNS:
        value = (row.get(column) or "").strip()
        if value.startswith("[") and value.endswith("]"):
            value = value[1:-1].replace("'", "").replace('"', "")
        if value:
            names[value] = None
    return ", ".join(names)


def _license(partition: str) -> License:
    if partition in NONCOMMERCIAL_PARTITIONS:
        return License.NONCOMMERCIAL
    return License.PERMISSIVE if partition in PERMISSIVE_PARTITIONS else License.GRAY


class ChoCoSource(Source):
    """Search a local ChoCo checkout (chord annotations as JAMS; no melody).

    Args:
        root: The repository folder (holding ``partitions/``).
        partitions: The partitions to search (default: every one that has a ``meta.csv``).
        name: Registry name (default ``'choco'``).
    """

    name = "choco"
    license = License.PERMISSIVE
    exhaustive_limit = True  # local: the facade may ask for every match, then filter

    def __init__(self, root, *, partitions=None, name: str = "choco"):
        self.name = name
        self.root = Path(root).expanduser()
        metas: dict = {}
        for pattern in ("partitions/*/choco/meta.csv", "partitions/*/choco/*/meta.csv"):
            for meta in sorted(self.root.glob(pattern)):
                partition = meta.relative_to(self.root).parts[1]
                metas.setdefault(partition, []).append(meta)
        found = sorted(metas)
        if not found:
            raise FileNotFoundError(
                f"No partitions/*/choco/.../meta.csv under {self.root}. "
                f"Clone it once: git clone --depth 1 {REPO_URL}"
            )
        unknown = sorted(set(partitions or ()) - set(found))
        if unknown:
            raise ValueError(f"no partition(s) {unknown}; available: {found}")
        self.partitions = tuple(dict.fromkeys(partitions or found))
        self._metas = metas

    @cached_property
    def _rows(self) -> List[dict]:
        rows = []
        for partition in self.partitions:
            for meta in self._metas[partition]:
                jams = meta.parent.relative_to(self.root).as_posix() + "/jams"
                with meta.open(encoding="utf-8", errors="replace", newline="") as f:
                    for row in csv.DictReader(f):
                        # the recorded path is relative to where ChoCo was built
                        file = PurePosixPath(row.get("jams_path") or "").name
                        if not file:
                            continue
                        movement = _first(row, ("movement_no", "movement"))
                        rows.append(
                            {
                                "id": f"{jams}/{file}",
                                "title": _first(row, TITLE_COLUMNS)
                                or row.get("id", ""),
                                "person": _people(row),
                                "partition": partition,
                                "movement": movement,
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
                    license=_license(partition),
                    formats=("jams",),
                    url=f"{REPO_URL}/blob/main/{row['id']}",
                    score=score,
                    metadata={
                        "dataset": "choco",
                        "partition": partition,
                        "has_melody": False,
                        "has_chords": True,
                        "section": "",
                        "movement": row["movement"],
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
