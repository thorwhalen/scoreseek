"""Nottingham source: search a local copy of the Nottingham Music Database (cleaned).

About 1,000 British and American **folk tunes** (jigs, reels, hornpipes, waltzes...)
in ABC notation, each a melody with chord symbols. The cleaned version (Jukedeck)
makes the chords, repeats and parts machine-readable and is GPL-3.0 licensed, so
hits are :attr:`License.PERMISSIVE` (copyleft, commercial use allowed).

Point the source at a clone::

    git clone --depth 1 https://github.com/jukedeck/nottingham-dataset

Each tune is one hit, with id ``"<file>.abc#<X number>"``; :meth:`~NottinghamSource.fetch`
returns that tune's ABC text (format ``"abc"``).
"""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path
from typing import List, Optional

from scoreseek._match import match_score
from scoreseek.base import License, ScoreRef
from scoreseek.sources.base import Source

REPO_URL = "https://github.com/jukedeck/nottingham-dataset"
_X = re.compile(r"^X:\s*(\d+)", re.M)


def split_tunes(text: str) -> dict:
    """``{X number: tune text}`` for an ABC file holding several tunes.

    >>> split_tunes("X: 1\\nT:A\\nK:G\\nGAB|\\n\\nX: 2\\nT:B\\nK:D\\nDEF|\\n")
    {'1': 'X: 1\\nT:A\\nK:G\\nGAB|', '2': 'X: 2\\nT:B\\nK:D\\nDEF|'}
    """
    starts = [m.start() for m in _X.finditer(text)] + [len(text)]
    return {
        _X.match(text, a).group(1): text[a:b].strip()
        for a, b in zip(starts, starts[1:])
    }


def _field(tune: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.*)$", tune, re.M)
    return m.group(1).strip() if m else ""


class NottinghamSource(Source):
    """Search a local Nottingham Music Database checkout (folk tunes, ABC with chords).

    Args:
        root: The repository folder (holding ``ABC_cleaned/``).
        name: Registry name (default ``'nottingham'``).
    """

    name = "nottingham"
    license = License.PERMISSIVE
    uniform_license = True

    def __init__(self, root, *, name: str = "nottingham"):
        self.name = name
        self.root = Path(root).expanduser()
        if not (self.root / "ABC_cleaned").is_dir():
            raise FileNotFoundError(
                f"No ABC_cleaned/ under {self.root}. Clone it once: git clone --depth 1 {REPO_URL}"
            )

    @cached_property
    def _tunes(self) -> dict:
        tunes = {}
        for path in sorted((self.root / "ABC_cleaned").glob("*.abc")):
            text = path.read_text(encoding="utf-8", errors="replace")
            for x, tune in split_tunes(text).items():
                tunes[f"{path.name}#{x}"] = tune
        return tunes

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each tune's title (``T:``) and source (``S:``)."""
        hits = []
        for tid, tune in self._tunes.items():
            name, source = _field(tune, "T"), _field(tune, "S")
            score = match_score(
                query, title, composer, cand_title=name, cand_composer=source
            )
            if score is None:
                continue
            hits.append(
                self._ref(
                    title=name,
                    id=tid,
                    composer=source,
                    formats=("abc",),
                    url=f"{REPO_URL}/blob/master/ABC_cleaned/{tid.split('#')[0]}",
                    score=score,
                    metadata={
                        "dataset": "nottingham",
                        "has_melody": True,
                        "has_chords": True,
                        "section": "",
                        "collection": tid.split(".")[0],
                        "meter": _field(tune, "M"),
                        "key": _field(tune, "K"),
                    },
                )
            )
        hits.sort(key=lambda r: -r.score)
        return hits[:limit]

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None) -> str:
        """Return the tune's ABC text."""
        if fmt not in (None, "abc"):
            raise ValueError(f"nottingham serves ABC only, not {fmt!r}")
        try:
            return self._tunes[ref.id]
        except KeyError:
            raise KeyError(
                f"no tune {ref.id!r} in {self.root / 'ABC_cleaned'}"
            ) from None
