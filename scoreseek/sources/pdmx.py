"""PDMX source: search a local extraction of the Public Domain MusicXML corpus.

PDMX (>250K CC0/public-domain MusicXML scores scraped from MuseScore) is
distributed **only** as monolithic tarballs -- there is no per-file API (the HF
viewer is disabled and the IPFS CIDs are unpinned). So this is a *local-corpus*
source: point it at a ``pdmx_root`` directory containing ``PDMX.csv`` (and,
for :meth:`~PDMXSource.fetch`, the extracted ``mxl/`` / ``mid/`` trees).

* :meth:`~PDMXSource.search` streams the rich CSV index (stdlib ``csv``) --
  title, composer, genre, per-row license, and relative file paths. Each search
  reads the whole index, so that the best matches come first wherever they are in it.
* :meth:`~PDMXSource.fetch` returns the local file path; if the corpus wasn't
  downloaded it raises an informative error naming the Zenodo tarball.

One-time download (opt-in, heavy -- ~2.1 GB for CSV + MusicXML, more for MIDI/PDF)::

    # index only (225 MB) -- search works, fetch raises until you add the corpus:
    https://zenodo.org/records/15571083/files/PDMX.csv?download=1
    # + the MusicXML corpus (1.9 GB) and optional MIDI (214 MB):
    https://zenodo.org/records/15571083/files/mxl.tar.gz?download=1
    https://zenodo.org/records/15571083/files/mid.tar.gz?download=1
    # extract the tarballs into pdmx_root (they expand to mxl/, mid/, ...).

Stdlib-only for both search and fetch. Per-row license comes from the CSV
``license`` column; ~12% of rows carry ``license_conflict=True`` (PD/CC0 claim
doubtful) -- ``clean_only=True`` (default) drops those from the clean lane.
"""

from __future__ import annotations

import csv
import heapq
from operator import itemgetter
from pathlib import Path
from typing import Iterator, List, Optional

from scoreseek._match import match_score
from scoreseek import picks
from scoreseek.base import UNSET, License, ScoreFile, ScoreRef
from scoreseek.sources.base import Source

_ZENODO = "https://zenodo.org/records/15571083"

#: PDMX ``license`` column value -> :class:`License`.
_LICENSE = {"publicdomain": License.PUBLIC_DOMAIN, "cc-zero": License.CC0}

#: Requested format -> (CSV column, extracted-tree subdir).
_FMT_COL = {"musicxml": "mxl", "mxl": "mxl", "midi": "mid", "mid": "mid", "pdf": "pdf"}


#: The index columns a search reads (the CSV has several dozen).
_COLUMNS = (
    "title",
    "song_name",
    "composer_name",
    "artist_name",
    "license",
    "license_conflict",
    "mxl",
    "mid",
    "genres",
    "n_tracks",
    "rating",
)

_score_of = itemgetter(0)  # of a ``(score, title, composer, row)`` match


def _na(value):
    """PDMX encodes missing values as the literal string ``"NA"``."""
    return None if value in (None, "", "NA") else value


class PDMXSource(Source):
    """Search a local PDMX corpus (CC0/public-domain MusicXML) by its CSV index.

    Args:
        pdmx_root: Directory holding ``PDMX.csv`` and (for fetch) the extracted
            ``mxl/``/``mid/`` trees.
        name: Registry name (default ``'pdmx'``).
        clean_only: Drop rows flagged ``license_conflict`` (default ``True``) so
            the lane stays cleanly PD/CC0.
        csv_name: Index filename under ``pdmx_root`` (default ``'PDMX.csv'``).
    """

    name = "pdmx"
    license = License.PUBLIC_DOMAIN
    exhaustive_limit = True  # local: the facade may ask for every match, then filter

    def __init__(
        self,
        pdmx_root,
        *,
        name: str = "pdmx",
        clean_only: bool = True,
        csv_name: str = "PDMX.csv",
    ):
        self.name = name
        self.root = Path(pdmx_root).expanduser()
        self.clean_only = clean_only
        self.csv_path = self.root / csv_name

    def _iter_rows(self):
        if not self.csv_path.exists():
            raise FileNotFoundError(
                f"PDMX index not found at {self.csv_path}. Download it once from "
                f"{_ZENODO}/files/PDMX.csv?download=1 (225 MB) into {self.root}."
            )
        # one undecodable byte must not end a search of the whole index
        with open(self.csv_path, newline="", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f)
            header = {name: i for i, name in enumerate(next(reader, []))}
            # only the columns a search needs: quicker and smaller than DictReader's rows
            at = [(name, header[name]) for name in _COLUMNS if name in header]
            for row in reader:
                yield {name: row[i] for name, i in at if i < len(row)}

    def search(self, query="", *, title="", composer="", limit=10) -> List[ScoreRef]:
        """The index's title/composer/query matches, best first, at most ``limit``.

        ``limit=None`` returns every match. Equal scores stay in the index's order.
        """
        matches = self._matches(query, title, composer)
        if limit is None:
            best = sorted(matches, key=_score_of, reverse=True)
        else:  # the same order, holding only ``limit`` rows of the index in memory
            best = heapq.nlargest(limit, matches, key=_score_of)
        return [self._hit(*match) for match in best]

    def _matches(self, query: str, title: str, composer: str) -> Iterator[tuple]:
        """``(score, title, composer, row)`` of every matching row, in index order."""
        for row in self._iter_rows():
            if self.clean_only and row.get("license_conflict") == "True":
                continue
            if _na(row.get("mxl")) is None and _na(row.get("mid")) is None:
                continue  # skip the handful of corrupt rows with no score file
            cand_title = _na(row.get("title")) or _na(row.get("song_name")) or ""
            cand_comp = (
                _na(row.get("composer_name")) or _na(row.get("artist_name")) or ""
            )
            score = match_score(
                query, title, composer, cand_title=cand_title, cand_composer=cand_comp
            )
            if score is not None:
                yield score, cand_title, cand_comp, row

    def _hit(self, score: float, title: str, composer: str, row: dict) -> ScoreRef:
        """The :class:`ScoreRef` of one matching row of the index."""
        conflict = row.get("license_conflict") == "True"
        # Unknown/unspecified license strings default to the gated GRAY lane
        # (matches imslp.py + base.py's "scraped/unspecified -> GRAY" rule).
        lic = (
            License.GRAY
            if conflict
            else _LICENSE.get(_na(row.get("license")) or "", License.GRAY)
        )
        mxl, mid = _na(row.get("mxl")), _na(row.get("mid"))
        return self._ref(
            title=title or "(untitled)",
            id=_cid(mxl or mid or ""),
            composer=composer,
            formats=tuple(
                f for f, present in (("musicxml", mxl), ("midi", mid)) if present
            ),
            license=lic,
            url=_ZENODO,
            score=score,
            metadata={
                "mxl": mxl,
                "mid": mid,
                "genres": _na(row.get("genres")),
                "n_tracks": _na(row.get("n_tracks")),
                "rating": _na(row.get("rating")),
                "license_conflict": conflict,
            },
        )

    def _local(self, rel: str) -> Path:
        return self.root / rel.lstrip("./")

    def files(self, ref: ScoreRef) -> List[ScoreFile]:
        """*ref*'s MusicXML and MIDI files, MusicXML first (sizes from disk;
        ``None`` until that corpus is extracted)."""
        out = []
        for col, kind in (("mxl", "musicxml"), ("mid", "midi")):
            rel = ref.metadata.get(col)
            if rel:
                local = self._local(rel)
                out.append(
                    ScoreFile(
                        filename=rel.rsplit("/", 1)[-1],
                        kind=kind,
                        size=local.stat().st_size if local.exists() else None,
                        license=ref.license,
                        metadata={"col": col, "rel": rel},
                    )
                )
        return out

    def fetch(
        self,
        ref: ScoreRef,
        *,
        fmt: Optional[str] = None,
        max_bytes=UNSET,
        pick=None,
    ) -> str:
        """Return the local path to *ref*'s score file (no network).

        With no ``fmt``/``pick`` this is the MusicXML file. ``pick`` (a filename
        from :meth:`files`, or a strategy) chooses between MusicXML and MIDI;
        ``max_bytes`` caps the file size (default: no cap -- nothing is
        downloaded).

        Raises ``FileNotFoundError`` with the exact Zenodo tarball URL if the
        corpus for the chosen format hasn't been downloaded/extracted.
        """
        max_bytes = self._cap(max_bytes)
        if fmt is None and pick is None:
            fmt = "musicxml"  # the default is unchanged: the MusicXML file
        if fmt is not None:
            col = _FMT_COL.get(fmt.lower())
            if col is None:
                raise ValueError(
                    f"PDMX: unsupported fmt {fmt!r} (use 'musicxml' or 'midi')"
                )
            # search() only indexes the mxl/mid paths, so only those are fetchable.
            if not ref.metadata.get(col):
                have = [k for k in ("mxl", "mid") if ref.metadata.get(k)]
                raise ValueError(
                    f"PDMX ref {ref.title!r} has no {col!r} file for fmt={fmt!r} "
                    f"(available: {have})"
                )
        files = self.files(ref)
        where = f"PDMX: {ref.title!r} "
        if isinstance(pick, str):
            chosen = picks.by_filename(
                files, pick, fmt=fmt, max_bytes=max_bytes, where=where
            )
        else:
            pool = picks.candidates(files, fmt=fmt, max_bytes=max_bytes, where=where)
            # a strategy chooses among extracted files (their size is known);
            # if none is extracted, the choice below raises the download hint
            extracted = [f for f in pool if f.size is not None]
            chosen = picks.apply_pick(
                pick or (lambda fs: fs[0]), extracted or pool, where=where
            )
        col = chosen.metadata["col"]
        local = self._local(chosen.metadata["rel"])
        if not local.exists():
            tar = {"mxl": "mxl.tar.gz", "mid": "mid.tar.gz"}[col]
            raise FileNotFoundError(
                f"PDMX file not found: {local}. Download the {col} corpus once from "
                f"{_ZENODO}/files/{tar}?download=1 and extract it into {self.root}."
            )
        return str(local)


def _cid(rel_path: str) -> str:
    """Extract the content-addressed id (CID) from a PDMX relative file path."""
    stem = rel_path.rsplit("/", 1)[-1]
    return stem.rsplit(".", 1)[0] if "." in stem else stem
