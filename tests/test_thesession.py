"""Tests for TheSessionSource (network mocked -> offline & deterministic)."""

import os
from urllib.parse import parse_qsl, urlsplit

import pytest

from scoreseek.base import License
from scoreseek.sources import TheSessionSource

_SEARCH_JSON = {
    "tunes": [
        {
            "id": 1,
            "name": "Cooley's",
            "url": "https://thesession.org/tunes/1",
            "type": "reel",
        }
    ]
}

_TUNE_JSON = {
    "name": "Cooley's",
    "type": "reel",
    "settings": [{"key": "Edor", "abc": "|:D2|EBBA B2 EB|~B3 A B2 EB|"}],
}


def test_search_builds_refs(monkeypatch):
    src = TheSessionSource()
    monkeypatch.setattr(src, "_get_json", lambda url: _SEARCH_JSON)
    hits = src.search("cooley")
    assert len(hits) == 1
    ref = hits[0]
    assert ref.title == "Cooley's"
    assert ref.id == "1"
    assert ref.license == License.PERMISSIVE
    assert ref.formats == ("abc",)
    assert ref.source == "thesession"


def test_search_empty_query_returns_nothing():
    assert TheSessionSource().search("") == []


def test_fetch_writes_valid_abc(monkeypatch):
    src = TheSessionSource()
    monkeypatch.setattr(src, "_get_json", lambda url: _TUNE_JSON)
    ref = src._ref(title="Cooley's", id="1")
    path = src.fetch(ref)
    try:
        assert path.endswith(".abc")
        text = open(path, encoding="utf-8").read()
        assert "T:Cooley's" in text
        assert "K:Edor" in text
        assert "M:4/4" in text  # reel -> 4/4 header injected
        assert "EBBA" in text  # the ABC body
    finally:
        os.remove(path)


def test_cap_is_checked_before_writing_no_temp_leak(monkeypatch, tmp_path):
    import tempfile

    from scoreseek import ScoreTooLargeError

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    src = TheSessionSource()
    monkeypatch.setattr(
        src,
        "_get_json",
        lambda url: {"name": "T", "settings": [{"key": "D", "abc": "abc" * 100}]},
    )
    ref = src._ref(title="T", id="1")
    with pytest.raises(ScoreTooLargeError):
        ref.fetch(max_bytes=10)
    assert list(tmp_path.iterdir()) == []  # nothing written
    path = ref.fetch()
    assert open(path).read().startswith("X:1")


def _source_of(monkeypatch, *names):
    """A source over a small site of tunes, and the searches it was asked.

    As the site does, it returns the first ``perpage`` tunes holding a word of ``q``.
    """
    src, asked = TheSessionSource(), []

    def answer(url):
        params = dict(parse_qsl(urlsplit(url).query))
        asked.append(params["q"])
        words = params["q"].lower().split()
        found = [
            {"id": i, "name": name}
            for i, name in enumerate(names)
            if any(word in name.lower() for word in words)
        ]
        return {"tunes": found[: int(params["perpage"])]}

    monkeypatch.setattr(src, "_get_json", answer)
    return src, asked


def _titles(hits):
    return [hit.title for hit in hits]


def test_a_named_composer_leaves_only_the_tunes_named_after_them(monkeypatch):
    src, _ = _source_of(monkeypatch, "The Lantern Waltz", "Carolan's Lantern")
    assert src.search("waltz", composer="Chopin") == []
    assert src.search(composer="Chopin") == []
    for composer in ("O'Carolan", "Turlough O'Carolan", "Carolan"):
        assert _titles(src.search("lantern", composer=composer)) == [
            "Carolan's Lantern"
        ]
        assert _titles(src.search(composer=composer)) == ["Carolan's Lantern"]


@pytest.mark.parametrize(
    "composer",
    ["", None, "traditional", "Trad.", "[traditional]", "Anonymous", "unknown"],
)
def test_no_known_composer_is_no_restriction(monkeypatch, composer):
    src, _ = _source_of(monkeypatch, "The Lantern Waltz")
    (hit,) = src.search("waltz", composer=composer)
    assert (hit.title, hit.score) == ("The Lantern Waltz", 1.0)


def test_title_and_query_must_both_match(monkeypatch):
    src, _ = _source_of(monkeypatch, "The Lantern Waltz", "The Lantern")
    assert _titles(src.search("waltz", title="lantern")) == ["The Lantern Waltz"]
    assert len(src.search("lantern", title="lantern")) == 2


def test_the_text_that_says_more_is_asked_of_the_site(monkeypatch):
    reels = [f"Reel No {i}" for i in range(60)]
    src, asked = _source_of(monkeypatch, *reels, "Lantern Reel")
    assert _titles(src.search("lantern", title="reel")) == ["Lantern Reel"]
    assert _titles(src.search("reel", title="lantern")) == ["Lantern Reel"]
    assert asked == ["lantern", "lantern"]


def test_the_limit_keeps_the_best(monkeypatch):
    src, _ = _source_of(monkeypatch, "Lantern Old Reel", "Old Lantern Waltz")
    hits = src.search("old lantern waltz", title="lantern", limit=1)
    assert _titles(hits) == ["Old Lantern Waltz"]


def test_the_composer_is_what_the_site_is_asked_for(monkeypatch):
    waltzes = [f"Waltz No {i}" for i in range(60)]
    src, _ = _source_of(monkeypatch, *waltzes, "Carolan's Waltz", "O'Neill's Waltz")
    for composer in ("Carolan", "Carolan (1670-1738)", "Carolan and Friend"):
        assert _titles(src.search("waltz", composer=composer)) == ["Carolan's Waltz"]
    assert _titles(src.search(composer="O'Neill")) == ["O'Neill's Waltz"]
    assert src.search("waltz", composer="Folke Rabe") == []


def test_a_performer_found_by_normalizing_is_not_asked_for_as_composer(monkeypatch):
    import scoreseek

    class Recording:
        def normalize(self, query, *, artist=None):
            return {"title": query, "artist": "An Invented Band", "composer": None}

    src, _ = _source_of(monkeypatch, "The Lantern Waltz")
    monkeypatch.setitem(scoreseek.source_registry, "thesession", src)
    hits = scoreseek.search(
        "lantern waltz", sources=["thesession"], normalizer=Recording()
    )
    assert _titles(hits) == ["The Lantern Waltz"]


def test_a_performer_the_user_named_stays_a_constraint():
    from scoreseek import _normalize_query

    class Recording:
        def normalize(self, query, *, artist=None):
            return {"title": "Lantern", "artist": "The Invented", "composer": None}

    def composer_for(query, composer=""):
        return _normalize_query(query, "", composer, Recording())[2]

    assert composer_for("lantern the invented") == "The Invented"
    assert composer_for("lantern", "the invented") == "The Invented"
    assert composer_for("lantern") == ""
    assert composer_for("lantern invented") == "The Invented"
    assert composer_for("lantern", "Someone Else") == "The Invented"  # canonical


@pytest.mark.parametrize("tune_type", ["polka", "reel", "unheard-of"])
def test_the_header_says_the_notes_are_eighths(monkeypatch, tmp_path, tune_type):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    src = TheSessionSource()
    tune = {"name": "T", "type": tune_type, "settings": [{"key": "D", "abc": "d2 e2"}]}
    monkeypatch.setattr(src, "_get_json", lambda url: tune)
    lines = open(src._ref(title="T", id="1").fetch()).read().splitlines()
    assert "L:1/8" in lines
    assert lines.index("L:1/8") < lines.index("K:D")  # K: ends the header
