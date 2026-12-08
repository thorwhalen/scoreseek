"""Spelling folds, so one query covers the spellings of a transliterated title.

Songs from Hindi, Sanskrit and other Indic repertoires are spelled many ways in Latin
letters (``jagdish``/``jagadish``, ``malik``/``maalik``, ``raghupati``/``raghupathi``),
and by Devanagari. :func:`fold` maps each spelling to one skeleton, so they compare
equal; it is deliberately lossy and is used only to *compare*, never to display.

>>> fold("Jagadish") == fold("jagdish") == fold("जगदीश")
True
>>> fold("Maalik") == fold("malik"), fold("Raghupathi") == fold("raghupati")
(True, True)
>>> fold("Tarpat") == fold("Tadpat")
False

Folding is off unless asked for: ``scoreseek.search(..., fold=True)`` turns it on for the
shared matcher (:func:`folding`), so every local-corpus source honours it.
"""

from __future__ import annotations

import contextlib
import contextvars
import re
import unicodedata
from collections.abc import Iterator

_FOLDING: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "scoreseek_folding", default=False
)

_VOWELS = dict(
    zip("अआइईउऊएऐओऔऋ", ["a", "aa", "i", "ii", "u", "uu", "e", "ai", "o", "au", "ri"])
)
_MATRAS = dict(zip("ािीुूेैोौृ", ["aa", "i", "ii", "u", "uu", "e", "ai", "o", "au", "ri"]))
_CONSONANTS = dict(
    zip(
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
        [
            "k",
            "kh",
            "g",
            "gh",
            "n",
            "ch",
            "chh",
            "j",
            "jh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "p",
            "ph",
            "b",
            "bh",
            "m",
            "y",
            "r",
            "l",
            "v",
            "sh",
            "sh",
            "s",
            "h",
            "l",
        ],
    )
)
_VIRAMA, _ANUSVARA, _NUKTA = "्", "ं", "़"


def devanagari_to_latin(text: str) -> str:
    """A rough ITRANS-like transliteration of Devanagari (other characters pass through).

    >>> devanagari_to_latin("जगदीश")
    'jagadiisha'
    """
    out, chars = [], list(unicodedata.normalize("NFC", text))
    for i, ch in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in _CONSONANTS:
            out.append(_CONSONANTS[ch])
            if nxt not in _MATRAS and nxt != _VIRAMA and nxt != _NUKTA:
                out.append("a")  # the inherent vowel (kept: fold drops schwas anyway)
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch == _ANUSVARA:
            out.append("n")
        elif ch in (_VIRAMA, _NUKTA):
            continue
        else:
            out.append(ch)
    return "".join(out)


def fold(text: str) -> str:
    """One skeleton for the common Latin spellings of an Indic word (see module doc).

    Lowercases; transliterates Devanagari; strips accents; then folds long vowels
    (``aa``→``a``, ``ee``/``ii``→``i``, ``oo``/``uu``→``u``), aspirates (``th``→``t``,
    ``sh``→``s``, ``ph``→``f``...), ``w``→``v``, and drops every ``a`` that is not the
    first letter of a word (the schwa that Latin spellings keep or drop).
    """
    text = devanagari_to_latin(text).lower()
    text = "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    )
    text = re.sub(r"(aa+)", "a", text)
    text = re.sub(r"(ee+|ii+|ei)", "i", text)
    text = re.sub(r"(oo+|uu+)", "u", text)
    text = re.sub(r"(ch)h?", "c", text)
    text = re.sub(r"([kgcjtdpb])h", r"\1", text)
    text = text.replace("sh", "s").replace("ph", "f").replace("w", "v")
    text = re.sub(r"(?<=\w)a", "", text)
    text = re.sub(r"(.)\1+", r"\1", text)
    return text


def contains(needle: str, hay: str) -> bool:
    """Whether ``needle`` is in ``hay``, ignoring case, and, while folding, also when their
    folded spellings are: folding only ever adds hits, so a needle that starts mid-word
    (``adish`` in ``Jagadish``) still matches. A needle that folds to nothing (a lone
    virama) matches only as written.

    >>> contains("jagdish", "Om Jai Jagadish Hare")
    False
    >>> with folding():
    ...     contains("jagdish", "Om Jai Jagadish Hare"), contains("adish", "Jagadish")
    (True, True)
    """
    if needle.lower() in hay.lower():
        return True
    if not is_folding():
        return False
    folded = fold(needle)
    return bool(folded) and folded in fold(hay)


def is_folding() -> bool:
    """Whether the shared matcher folds spellings right now."""
    return _FOLDING.get()


@contextlib.contextmanager
def folding(on: bool = True) -> Iterator[None]:
    """Within the block, the shared matcher compares folded spellings."""
    token = _FOLDING.set(on)
    try:
        yield
    finally:
        _FOLDING.reset(token)
