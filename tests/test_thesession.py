"""Tests for TheSessionSource (network mocked -> offline & deterministic)."""

import os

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
    """A source whose site answers any search with the tunes ``names``; and the URLs asked."""
    src, asked = TheSessionSource(), []

    def answer(url):
        asked.append(url)
        return {"tunes": [{"id": i, "name": name} for i, name in enumerate(names)]}

    monkeypatch.setattr(src, "_get_json", answer)
    return src, asked


@pytest.mark.parametrize("composer", ["Chopin", "Johann Strauss"])
def test_a_named_composer_matches_no_traditional_tune(monkeypatch, composer):
    src, asked = _source_of(monkeypatch, "The Lantern Waltz")
    assert src.search("waltz", composer=composer) == []
    assert src.search(composer=composer) == []
    assert asked == []  # known before asking the site


@pytest.mark.parametrize("composer", ["", "traditional", "Trad.", "[traditional]"])
def test_the_tradition_as_composer_is_no_restriction(monkeypatch, composer):
    src, _ = _source_of(monkeypatch, "The Lantern Waltz")
    (hit,) = src.search("waltz", composer=composer)
    assert (hit.title, hit.score) == ("The Lantern Waltz", 1.0)


def test_title_and_query_must_both_match(monkeypatch):
    src, asked = _source_of(monkeypatch, "The Lantern Waltz", "The Lantern")
    (hit,) = src.search("waltz", title="lantern")
    assert hit.title == "The Lantern Waltz"
    assert "q=lantern" in asked[0]
    assert len(src.search("lantern", title="lantern")) == 2


def test_limit_applies_after_the_second_constraint(monkeypatch):
    names = ["The Lantern"] * 3 + ["Lantern Waltz", "Old Lantern Waltz"]
    src, asked = _source_of(monkeypatch, *names)
    (hit,) = src.search("waltz", title="lantern", limit=1)
    assert hit.title == "Lantern Waltz"
    assert "perpage=50" in asked[0]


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
