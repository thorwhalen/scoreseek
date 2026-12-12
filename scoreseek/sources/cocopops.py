"""CoCoPops source: search a local copy of the Coordinated Corpus of Popular Musics.

CoCoPops (Arthur and Condit-Schultz, ISMIR 2023) holds expert **melodic and
harmonic transcriptions** of popular songs in Humdrum format: Roman-numeral
harmony (``**harm``, two analysts in the Rolling Stone subset), Harte chord
symbols (``**harte``), the melody (``**kern``), form labels (``*>Verse``,
``*>Refrain``...) and audio timestamps. Two subsets:

* ``RollingStone``: the whole RS200 corpus (de Clercq and Temperley), 200 songs
  with melody.
* ``Billboard``: the McGill Billboard harmony (``.harm`` files, no melody) and
  ~214 songs with new melodic transcriptions (``.hum``).

Licensed **CC BY-NC 4.0**, so hits are :attr:`License.NONCOMMERCIAL`. Point the
source at a clone of the repository (or its ``main.zip`` extracted), e.g.::

    git clone --depth 1 https://github.com/Computational-Cognitive-Musicology-Lab/CoCoPops

Search reads each file's Humdrum reference records (``!!!OTL`` title,
``!!!COC`` artist, ``!!!RRD`` date); :meth:`~CoCoPopsSource.fetch` returns the
local ``.hum``/``.harm`` path (format ``"humdrum"``).
"""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path
from typing import List, Optional

from scoreseek._match import match_score
from scoreseek.base import License, ScoreRef
from scoreseek.sources.base import Source
from scoreseek.sources.lakh import _is_safe

REPO_URL = "https://github.com/Computational-Cognitive-Musicology-Lab/CoCoPops"
SUBSETS = ("RollingStone", "Billboard")
_REF = re.compile(r"^!!!\s*([^:]+):\s*(.*)$")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _reference_records(path: Path) -> dict:
    """Humdrum ``!!!KEY: value`` reference records, wherever they sit in the file.

    The Billboard ``.harm`` files put them at the end, so the whole (small) file is read.
    """
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("!!!"):
                m = _REF.match(line.strip())
                if m:
                    out.setdefault(m.group(1).strip(), m.group(2).strip())
    return out


def _from_filename(stem: str):
    """``ABBA_DancingQueen_1976`` -> ``("ABBA", "Dancing Queen", "1976")``."""
    parts = stem.split(".")[0].split("_")
    year = parts[-1] if len(parts) >= 3 and parts[-1].isdigit() else ""
    artist = parts[0] if parts else ""
    title = " ".join(parts[1:-1] if year else parts[1:])
    return _CAMEL.sub(" ", artist), _CAMEL.sub(" ", title), year


class CoCoPopsSource(Source):
    """Search a local CoCoPops checkout (RS200 + McGill Billboard, in Humdrum).

    Args:
        root: The repository folder (holding ``RollingStone/`` and ``Billboard/``).
        name: Registry name (default ``'cocopops'``).
        subsets: Which sub-corpora to search (default both).
        require_melody: Skip harmony-only files (``.harm``); default ``False``.
    """

    name = "cocopops"
    license = License.NONCOMMERCIAL
    uniform_license = True

    def __init__(
        self,
        root,
        *,
        name: str = "cocopops",
        subsets=SUBSETS,
        require_melody: bool = False,
    ):
        self.name = name
        self.root = Path(root).expanduser()
        self.subsets = tuple(subsets)
        self.require_melody = require_melody
        if not any((self.root / s / "Data").is_dir() for s in self.subsets):
            raise FileNotFoundError(
                f"No CoCoPops data under {self.root} (expected "
                f"{'/ or '.join(self.subsets)}/Data/). Clone it once: "
                f"git clone --depth 1 {REPO_URL}"
            )

    @cached_property
    def _rows(self) -> List[dict]:
        rows = []
        for subset in self.subsets:
            data = self.root / subset / "Data"
            if not data.is_dir():
                continue
            for path in sorted(data.iterdir()):
                if path.suffix not in (".hum", ".harm"):
                    continue
                has_melody = path.suffix == ".hum"  # .harm files carry harmony only
                if self.require_melody and not has_melody:
                    continue
                refs = _reference_records(path)
                f_artist, f_title, f_year = _from_filename(path.stem)
                rows.append(
                    {
                        "path": path,
                        "id": f"{subset}/{path.name}",
                        "title": refs.get("OTL") or f_title,
                        "artist": refs.get("COC") or refs.get("COA") or f_artist,
                        "year": (refs.get("RRD") or f_year).strip("/"),
                        "subset": subset,
                        "has_melody": has_melody,
                    }
                )
        return rows

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each song's title and artist."""
        hits = []
        for row in self._rows:
            score = match_score(
                query,
                title,
                composer,
                cand_title=row["title"],
                cand_composer=row["artist"],
            )
            if score is None:
                continue
            hits.append(
                self._ref(
                    title=row["title"],
                    id=row["id"],
                    composer=row["artist"],
                    formats=("humdrum",),
                    url=f"{REPO_URL}/blob/main/{row['subset']}/Data/{row['path'].name}",
                    score=score,
                    metadata={
                        "dataset": "cocopops",
                        "subset": row["subset"],
                        "year": row["year"],
                        "has_melody": row["has_melody"],
                        "has_chords": True,
                        "section": "",  # whole songs; form labels are inside the file
                    },
                )
            )
        hits.sort(key=lambda r: (-r.score, not r.metadata["has_melody"]))
        return hits[:limit]

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Return the local Humdrum file's path (``fmt="kern"`` only when it has a melody)."""
        if fmt not in (None, "humdrum", "hum", "harm", "kern"):
            raise ValueError(f"cocopops serves Humdrum only, not {fmt!r}")
        if fmt == "kern" and not ref.id.endswith(".hum"):
            raise ValueError(f"{ref.id} has harmony only (**harm), no **kern melody")
        if not _is_safe(ref.id):
            raise ValueError(f"refusing unsafe path {ref.id!r}")
        path = self.root / ref.id.replace("/", "/Data/", 1)
        if not path.exists():
            raise FileNotFoundError(f"{path} is gone; re-clone {REPO_URL}")
        return str(path)
