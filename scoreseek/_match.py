"""Shared, source-agnostic relevance matching for in-memory / cached corpora.

Sources that search a local or cached index (OpenScore Lieder, PDMX, ...) share
this substring matcher so ranking is consistent across them. :func:`match_score`
returns a relevance in ``[0, 1]`` when every provided constraint matches, else
``None`` (meaning "not a hit").
"""

from __future__ import annotations

from typing import Optional

from scoreseek.fold import contains, fold, is_folding

_CONTAINED = 0.6  # a title= or composer= value found inside the candidate's
_SCATTERED = (
    0.7  # a query whose tokens are all there, but not as one piece of the title
)
_QUERY_CONTAINED = (
    0.75  # the whole query inside the title: tighter than scattered tokens
)


def _grade(n: str, h: str, *, contained: float = _CONTAINED) -> Optional[float]:
    if not n:
        return None
    if n == h.strip():
        return 1.0
    if h.startswith(n):
        return 0.8
    if n in h:
        return contained
    return None


def _sub(needle: str, hay: str) -> Optional[float]:
    """Substring relevance: exact=1.0, prefix=0.8, contained=0.6, else None.

    While folding (``scoreseek.search(fold=True)``), the folded spellings are graded too and
    the better grade wins, so folding only adds hits and never lowers one.
    """
    score = _grade(needle.lower().strip(), hay.lower())
    if is_folding():
        folded = _grade(fold(needle).strip(), fold(hay))
        if folded is not None and (score is None or folded > score):
            score = folded
    return score


def _query_grade(query: str, title: str, composer: str) -> Optional[float]:
    """Grade of a free-text query found whole, however it is spaced; None if it is not.

    A title grades as a ``title=`` does, but higher when only contained; the composer
    counts as contained, so that neither field outranks the other on that alone.
    """
    query, title, composer = (" ".join(s.split()) for s in (query, title, composer))
    score = _grade(query, title, contained=_QUERY_CONTAINED)
    if query and query in composer:
        score = max(score or 0, _QUERY_CONTAINED)
    return score


def match_score(
    query: str = "",
    title: str = "",
    composer: str = "",
    *,
    cand_title: str = "",
    cand_composer: str = "",
) -> Optional[float]:
    """Score a candidate against constraints; ``None`` if any constraint misses.

    - ``title`` must substring-match ``cand_title``.
    - ``composer`` must substring-match ``cand_composer``.
    - ``query`` (free text) is token-ANDed against the combined title+composer:
      every whitespace token must appear somewhere in it.

    With no constraints at all, returns a low default (``0.3``) so a bare listing
    still ranks below any real match.
    """
    scores = []
    if title:
        s = _sub(title, cand_title)
        if s is None:
            return None
        scores.append(s)
    if composer:
        s = _sub(composer, cand_composer)
        if s is None:
            return None
        scores.append(s)
    if query:
        hay = f"{cand_title} {cand_composer}"
        if not all(contains(t, hay) for t in query.split()):
            return None
        # the whole query as written in the title or the composer, else its tokens anywhere
        score = _query_grade(query.lower(), cand_title.lower(), cand_composer.lower())
        score = _SCATTERED if score is None else score
        if is_folding():  # a better folded grade wins, so folding never lowers a hit
            folded = _query_grade(fold(query), fold(cand_title), fold(cand_composer))
            if folded is not None and folded > score:
                score = folded
        scores.append(score)
    if not scores:
        return 0.3
    return sum(scores) / len(scores)
