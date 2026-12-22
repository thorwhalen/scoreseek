"""Spelling folds, aliases and score floors: one call covers the spellings of a title."""

import pytest

import scoreseek
from scoreseek.fold import devanagari_to_latin, fold, folding
from scoreseek.sources import PDMXSource, TheSessionSource

_HEADER = "title,song_name,composer_name,artist_name,license,license_conflict,mxl,mid,genres,n_tracks,rating"
_ROWS = [
    "Om Jai Jagadish Hare,Om Jai Jagadish Hare,NA,NA,cc-zero,False,./mxl/1/11/QmOM.mxl,./mid/1/11/QmOM.mid,NA,2,4",
    "Raghupati Raghav Raja Ram,Raghupati Raghav,NA,NA,cc-zero,False,./mxl/2/22/QmRR.mxl,NA,NA,1,NA",
    "Cooley's,Cooley's,NA,NA,cc-zero,False,./mxl/3/33/QmCO.mxl,NA,NA,1,NA",
]


@pytest.fixture
def pdmx(tmp_path):
    (tmp_path / "PDMX.csv").write_text(_HEADER + "\n" + "\n".join(_ROWS) + "\n")
    name = "pdmx_fold_test"
    scoreseek.register_source(PDMXSource(tmp_path, name=name))
    yield name
    del scoreseek.source_registry[name]


@pytest.mark.parametrize(
    "a, b",
    [
        ("jagdish", "jagadish"),
        ("malik", "maalik"),
        ("raghupati", "raghupathi"),
        ("jagadish", "जगदीश"),
        ("Hanuman", "HANUMAAN"),
    ],
)
def test_spellings_fold_together(a, b):
    assert fold(a) == fold(b)


@pytest.mark.parametrize(
    "a, b", [("tarpat", "tadpat"), ("ram", "rim"), ("jai", "jaya")]
)
def test_different_words_stay_different(a, b):
    assert fold(a) != fold(b)


def test_devanagari_transliteration():
    assert devanagari_to_latin("राम") == "raama"
    assert fold("राम") == fold("ram")


def test_the_unfolded_search_misses_the_other_spelling(pdmx):
    assert scoreseek.search("jagdish", sources=[pdmx]) == []
    assert scoreseek.search("jagadish", sources=[pdmx])


def test_fold_finds_it_under_any_spelling(pdmx):
    for spelling in ("jagdish", "jagadish", "jagadeesh", "जगदीश"):
        hits = scoreseek.search(spelling, sources=[pdmx], fold=True)
        assert [h.title for h in hits] == ["Om Jai Jagadish Hare"], spelling
    assert scoreseek.search("raghupathi", sources=[pdmx], fold=True)


def test_folding_is_off_outside_a_search_and_restored_after(pdmx):
    from scoreseek.fold import is_folding

    scoreseek.search("jagdish", sources=[pdmx], fold=True)
    assert is_folding() is False
    with folding():
        assert is_folding() is True


def test_aliases_are_searched_and_merged(pdmx):
    hits = scoreseek.search("nope", aliases=["jagadish", "raghupati"], sources=[pdmx])
    assert sorted(h.title for h in hits) == [
        "Om Jai Jagadish Hare",
        "Raghupati Raghav Raja Ram",
    ]
    twice = scoreseek.search(
        "jagadish", aliases=["jagadish", "Jagadish"], sources=[pdmx]
    )
    assert len(twice) == 1, "one hit per score, at its best"


def test_aliases_stand_in_for_the_title_when_there_is_no_query(pdmx):
    hits = scoreseek.search(title="Zzz", aliases=["Cooley"], sources=[pdmx])
    assert [h.title for h in hits] == ["Cooley's"]


def test_min_score_drops_weak_hits(pdmx):
    everything = scoreseek.search("o", sources=[pdmx])
    assert everything
    assert scoreseek.search("o", sources=[pdmx], min_score=0.99) == []


# --- thesession's noise ----------------------------------------------------------

_TUNES = {
    "tunes": [
        {"name": "Aye Right", "id": 1, "type": "reel", "url": "u1"},
        {"name": "Cooley's", "id": 2, "type": "reel", "url": "u2"},
    ]
}


def test_thesession_drops_unrelated_fuzzy_hits_by_default(monkeypatch):
    src = TheSessionSource()
    monkeypatch.setattr(src, "_get_json", lambda url: _TUNES)
    assert src.search("aye malik") == []  # one word of two: 0.5, under the floor
    assert [h.title for h in src.search("cooley")] == ["Cooley's"]
    assert src.search("cooley")[0].score == 1.0


def test_thesession_floor_is_a_keyword(monkeypatch):
    src = TheSessionSource(min_score=0.0)
    monkeypatch.setattr(src, "_get_json", lambda url: _TUNES)
    assert {h.title for h in src.search("aye malik")} == {"Aye Right", "Cooley's"}


def test_the_shared_matcher_under_fold_only_adds_hits():
    from scoreseek._match import match_score

    with folding():
        # a mid-word token still matches as written
        assert match_score("adish", cand_title="Om Jai Jagadish Hare") is not None
        # the better of the plain and folded grades wins (a prefix, not just "contained")
        assert match_score(title="जगदीश", cand_title="Jagdish जगदीश") == 0.8
        # a constraint that folds to nothing, or is only whitespace, matches nothing
        assert match_score(title="\u094d", cand_title="Jagdish") is None
        assert match_score(title="   ", cand_title="Jagdish") is None


def test_fold_never_lowers_a_free_text_hit():
    from scoreseek._match import match_score

    title = "Om Jai  Jagadish Hare"  # a double space: tokens match, the whole query does not
    plain = match_score("jai jagadish", cand_title=title)
    with folding():
        assert match_score("jai jagadish", cand_title=title) >= plain


@pytest.mark.parametrize("fold_on", [False, True])
def test_a_whole_query_hit_ranks_above_a_scattered_token_hit(fold_on):
    from contextlib import nullcontext

    from scoreseek._match import match_score

    with folding() if fold_on else nullcontext():
        whole = match_score("jai jagadish", cand_title="Om Jai Jagadish Hare")
        scattered = match_score("jai jagadish", cand_title="Jagadish says Jai")
        prefix = match_score("jai jagadish", cand_title="Jai Jagadish Hare")
    assert scattered < whole < prefix


def test_a_hit_contained_only_once_folded_ranks_above_scattered_tokens():
    from scoreseek._match import match_score

    with folding():
        folded = match_score("jai jagdish", cand_title="Om Jai Jagadish Hare")
        scattered = match_score("jai jagdish", cand_title="Jagadish says Jai")
    assert scattered < folded


def test_a_whole_query_in_the_composer_is_not_outranked_by_one_in_the_title():
    from scoreseek._match import match_score

    theirs = match_score("bach", cand_title="Minuet in G", cand_composer="J.S. Bach")
    titled = match_score("bach", cand_title="Offenbach Medley")
    assert theirs == titled


def test_the_spacing_of_a_query_or_title_does_not_scatter_it():
    from scoreseek._match import match_score

    spaced = match_score("jai   jagadish", cand_title="Om Jai  Jagadish Hare")
    assert spaced == match_score("jai jagadish", cand_title="Om Jai Jagadish Hare")
