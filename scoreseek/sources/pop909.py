"""POP909 source: search a local copy of the POP909 piano-arrangement dataset.

POP909 (Wang et al., ISMIR 2020) is 909 Chinese pop songs as piano arrangements
in MIDI, each with a separate **MELODY** track, a BRIDGE (secondary melody)
track and a PIANO accompaniment, plus beat, chord and key annotations
(``beat_midi.txt``, ``chord_midi.txt``, ``key_audio.txt``). The repository is
MIT-licensed, but the songs are transcriptions of copyrighted recordings, so hits
are tagged :attr:`License.GRAY` (opt in with ``allow_copyrighted=True``), as for
the Lakh MIDI source.

Point the source at the ``POP909`` folder (holding ``index.xlsx`` and the
``001/`` ... ``909/`` song folders), e.g. after::

    git clone --depth 1 https://github.com/music-x-lab/POP909-Dataset

Song names and artists come from ``index.xlsx``, read with the standard library.
:meth:`~POP909Source.fetch` returns the song's MIDI by default. Each hit also
lists its annotation files with :meth:`~scoreseek.base.ScoreRef.files` (kinds
``chords``, ``beats``, ``key``); fetch one with ``pick="chord_midi.txt"``.
"""

from __future__ import annotations

import zipfile
from functools import cached_property
from pathlib import Path
from typing import List, Optional
from xml.etree import ElementTree

from scoreseek._match import match_score
from scoreseek.base import License, ScoreFile, ScoreRef
from scoreseek.sources.base import Source

REPO_URL = "https://github.com/music-x-lab/POP909-Dataset"
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
#: The files of a song folder (``{id}`` = song id) -> their kind.
_FILES = {
    "{id}.mid": "midi",
    "chord_midi.txt": "chords",
    "beat_midi.txt": "beats",
    "key_audio.txt": "key",
}


def _column_index(ref: str) -> int:
    """``"C7"`` -> 2 (the zero-based column of a cell reference)."""
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - 64)
    return n - 1


def read_xlsx_rows(path) -> List[List[str]]:
    """The first sheet of an ``.xlsx`` as rows of strings (stdlib only).

    Handles inline strings, the shared-strings table, and omitted empty cells
    (each cell is placed by its column reference); enough for simple index
    spreadsheets like POP909's.
    """
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{_NS}t")) for si in root]
        sheet = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for row in sheet.iter(f"{_NS}row"):
        cells: List[str] = []
        for c in row.iter(f"{_NS}c"):
            kind = c.get("t")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{_NS}t"))
            else:
                v = c.find(f"{_NS}v")
                text = v.text if v is not None else ""
                text = shared[int(text)] if kind == "s" and text else text or ""
            col = _column_index(c.get("r", "")) if c.get("r") else len(cells)
            if col >= len(cells):
                cells.extend([""] * (col - len(cells) + 1))
            cells[col] = text
        rows.append(cells)
    return rows


class POP909Source(Source):
    """Search a local POP909 folder by song name and artist.

    Args:
        root: The ``POP909`` folder (or the repository folder that contains it).
        name: Registry name (default ``'pop909'``).
    """

    name = "pop909"
    license = License.GRAY
    uniform_license = True

    def __init__(self, root, *, name: str = "pop909"):
        self.name = name
        root = Path(root).expanduser()
        self.root = root / "POP909" if (root / "POP909").is_dir() else root
        if not (self.root / "index.xlsx").exists():
            raise FileNotFoundError(
                f"No POP909 index.xlsx under {self.root}. Clone it once: "
                f"git clone --depth 1 {REPO_URL}"
            )

    @cached_property
    def _rows(self) -> List[dict]:
        rows = read_xlsx_rows(self.root / "index.xlsx")
        header, body = rows[0], rows[1:]
        if "song_id" not in header:
            raise ValueError(
                f"{self.root / 'index.xlsx'} has no song_id column: {header}"
            )
        return [dict(zip(header, r)) for r in body if r and r[0]]

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """Match the query against each song's name and artist."""
        hits = []
        for row in self._rows:
            song_id = row["song_id"].zfill(3)
            score = match_score(
                query,
                title,
                composer,
                cand_title=row.get("name", ""),
                cand_composer=row.get("artist", ""),
            )
            if score is None:
                continue
            hits.append(
                self._ref(
                    title=row.get("name", ""),
                    id=song_id,
                    composer=row.get("artist", ""),
                    formats=("midi",),
                    url=f"{REPO_URL}/tree/master/POP909/{song_id}",
                    score=score,
                    metadata={
                        "dataset": "pop909",
                        "has_melody": True,
                        "has_chords": True,
                        "section": "",
                        "melody_track": "MELODY",
                        "beats_per_measure": row.get("num_beats_per_measure", ""),
                    },
                )
            )
        hits.sort(key=lambda r: -r.score)
        return hits[:limit]

    def _song_dir(self, ref: ScoreRef) -> Path:
        if not (ref.id.isdigit() and len(ref.id) <= 4):
            raise ValueError(f"not a POP909 song id: {ref.id!r}")
        return self.root / ref.id

    def files(self, ref: ScoreRef) -> List[ScoreFile]:
        """The song's MIDI and its annotation files (kinds ``chords``, ``beats``, ``key``)."""
        folder = self._song_dir(ref)
        out = []
        for pattern, kind in _FILES.items():
            path = folder / pattern.format(id=ref.id)
            if path.exists():
                out.append(
                    ScoreFile(
                        path.name, kind, path.stat().st_size, license=self.license
                    )
                )
        return out

    def fetch(self, ref: ScoreRef, *, fmt: Optional[str] = None, pick=None) -> str:
        """Return the song's MIDI path, or the file ``pick`` names (see :meth:`files`)."""
        if fmt not in (None, "midi", "mid"):
            raise ValueError(f"pop909 serves MIDI (plus annotation files), not {fmt!r}")
        folder = self._song_dir(ref)
        if pick is None:
            name = f"{ref.id}.mid"
        elif isinstance(pick, str):
            name = pick
        else:  # a strategy over the listed files
            name = pick(self.files(ref)).filename
        if name not in {p.format(id=ref.id) for p in _FILES}:
            raise ValueError(
                f"{name!r} is not one of {ref.id}'s files: {self.files(ref)}"
            )
        path = folder / name
        if not path.exists():
            raise FileNotFoundError(f"{path} not found under {self.root}")
        return str(path)
