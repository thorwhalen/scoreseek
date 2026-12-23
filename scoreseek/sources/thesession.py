"""The Session (thesession.org) source: Irish/folk traditional tunes in ABC.

A real, zero-config, no-auth source with a clean JSON API and openly-licensed
content (CC-BY-SA 4.0). Search returns tune references; fetching writes a valid
ABC file (ready for ``audiate.render``). Networking uses only the standard
library, so scoreseek's core needs no third-party HTTP dependency.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.parse
import urllib.request
from typing import List, Optional

from scoreseek.base import (
    DEFAULT_MAX_BYTES,
    UNSET,
    License,
    ScoreRef,
    ScoreTooLargeError,
)
from scoreseek.fold import fold
from scoreseek.sources.base import Source

_BASE = "https://thesession.org"
_UA = "scoreseek/0.0.1 (+https://github.com/thorwhalen/scoreseek)"

#: tune "type" -> a sensible default meter (for cleaner ABC rendering).
_METER = {
    "reel": "4/4",
    "jig": "6/8",
    "slip jig": "9/8",
    "hornpipe": "4/4",
    "polka": "2/4",
    "slide": "12/8",
    "waltz": "3/4",
    "march": "4/4",
    "strathspey": "4/4",
    "barndance": "4/4",
    "mazurka": "3/4",
    "three-two": "3/2",
}


#: The note length The Session's settings are written in, whatever the meter. Without an
#: ``L:`` line, ABC readers take sixteenths for a meter under 3/4 (a polka's 2/4).
_NOTE_LENGTH = "1/8"
#: The composer of every hit: the site's tunes are traditional, and it names no composer.
_COMPOSER = "traditional"
#: Words that say a tune has no known composer (and any word in ``tradi...``).
_NO_COMPOSER = {"trad", "anon", "anonymous", "unknown", "folk"}
#: How many tunes to ask for when the reply is filtered by a second constraint.
_FILTERED_PER_PAGE = 50


def _surname(composer: str) -> str:
    """The surname in ``composer``; empty when it names nobody (or in under 3 letters).

    >>> [_surname(c) for c in ("Turlough O'Carolan", "Bach, J.S.", "Trad.")]
    ['Carolan', 'Bach', '']
    """
    said = re.findall(r"\w+", composer.lower())
    if any(word in _NO_COMPOSER or word.startswith("tradi") for word in said):
        return ""
    names = [
        w
        for w in re.findall(r"\w+", re.split(r"[,(&/;]| and ", composer)[0])
        if len(w) > 2 and w.isalpha()
    ]
    return names[-1] if names else ""


def _name_score(query: str, name: str) -> float:
    """Fraction of the query's words that appear in the tune name (spellings folded)."""
    words = [fold(w) for w in query.split() if w]
    have = {fold(w) for w in name.split()}
    if not words:
        return 0.0
    hit = sum(1 for w in words if any(w == h or (len(w) > 3 and w in h) for h in have))
    return hit / len(words)


class TheSessionSource(Source):
    """Search thesession.org's traditional-tune database (ABC, CC-BY-SA 4.0)."""

    name = "thesession"
    license = License.PERMISSIVE  # CC-BY-SA 4.0
    max_bytes = DEFAULT_MAX_BYTES  # downloads: capped by default

    def __init__(self, *, timeout: float = 15.0, min_score: float = 0.6):
        self.timeout = timeout
        #: Hits scoring below this are dropped: the site's fuzzy search returns
        #: unrelated tunes for a query it has no match for ("Aye Right" for "aye
        #: malik"). ``0`` keeps everything.
        self.min_score = min_score

    def _get_json(self, url: str) -> dict:
        req = urllib.request.Request(
            url, headers={"User-Agent": _UA, "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search(
        self,
        query: str = "",
        *,
        title: str = "",
        composer: str = "",
        limit: int = 10,
    ) -> List[ScoreRef]:
        """Search tunes by name. Returns ABC-format :class:`ScoreRef` hits.

        ``query`` and ``title`` are both matched against the tune's name; given both,
        a tune must match each. The site names no composers, so with a ``composer``
        other than "traditional" only the tunes named after them are left.
        """
        surname = _surname(composer or "")
        wanted = [t for t in dict.fromkeys((title, query)) if t and t.strip()]
        if not (wanted or surname):
            return []
        # the site takes one text: the most telling is sent, the rest filters its reply
        asked = surname or max(wanted, key=len)
        filtered = surname or wanted[1:]
        page = max(limit or 0, _FILTERED_PER_PAGE) if filtered else limit
        url = f"{_BASE}/tunes/search?" + urllib.parse.urlencode(
            {"q": asked, "format": "json", "perpage": page}
        )
        data = self._get_json(url)
        hits = []
        for tune in data.get("tunes", []):
            name = tune.get("name", "")
            scores = [_name_score(text, name) for text in wanted]
            if min(scores, default=1) < self.min_score:
                continue
            if surname and fold(surname) not in map(fold, re.findall(r"\w+", name)):
                continue
            hits.append(
                self._ref(
                    title=name,
                    id=str(tune.get("id", "")),
                    composer=_COMPOSER,
                    formats=("abc",),
                    url=tune.get("url", ""),
                    score=sum(scores) / len(scores) if scores else 1.0,
                    metadata={"type": tune.get("type", "")},
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:limit]

    def fetch(
        self, ref: ScoreRef, *, fmt: Optional[str] = None, max_bytes=UNSET
    ) -> str:
        """Fetch the tune's first ABC setting and write it to a temp ``.abc`` file.

        ``max_bytes`` is checked before the file is written (no temp file leaks).
        """
        data = self._get_json(f"{_BASE}/tunes/{ref.id}?format=json")
        settings = data.get("settings") or []
        if not settings:
            raise RuntimeError(f"No ABC settings for tune {ref.id!r} on thesession.org")
        setting = settings[0]
        name = data.get("name", ref.title)
        tune_type = data.get("type", ref.metadata.get("type", ""))
        header = f"X:1\nT:{name}\n"
        if tune_type in _METER:
            header += f"M:{_METER[tune_type]}\n"
        header += f"L:{_NOTE_LENGTH}\n"
        if setting.get("key"):
            header += f"K:{setting['key']}\n"
        abc = header + (setting.get("abc", "") or "").replace("\r\n", "\n")
        cap = self._cap(max_bytes)
        size = len(abc.encode("utf-8"))
        if cap is not None and size > cap:
            raise ScoreTooLargeError(
                f"thesession: tune {ref.id!r} is {size} bytes of ABC, over "
                f"max_bytes={cap}. Pass a larger max_bytes, or max_bytes=None."
            )

        fd, path = tempfile.mkstemp(suffix=".abc")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            f.write(abc)
        return path
