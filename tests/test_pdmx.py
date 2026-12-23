"""Tests for PDMXSource (a local-corpus source -> no network at all)."""

import pytest

from scoreseek.base import License
from scoreseek.sources import PDMXSource

_HEADER = "title,song_name,composer_name,artist_name,license,license_conflict,mxl,mid,genres,n_tracks,rating"
_ROWS = [
    # clean public-domain row (has both mxl + mid)
    "Helvic Head,Helvic Head,NA,NA,publicdomain,False,./mxl/1/11/QmABC.mxl,./mid/1/11/QmABC.mid,NA,2,4.66",
    # cc-zero row
    "Sunset Waltz,Sunset Waltz,From Harts Gallopades,NA,cc-zero,False,./mxl/2/22/QmCC0.mxl,NA,classical,1,NA",
    # license-conflict row (dropped in clean lane, GRAY otherwise)
    "Doubtful,Doubtful,Somebody,NA,publicdomain,True,./mxl/3/33/QmDEF.mxl,NA,pop,3,NA",
    # unrecognized license string -> GRAY (finding #10), clean (no conflict)
    "WeirdLic,WeirdLic,NA,NA,mystery-terms,False,./mxl/4/44/QmWWW.mxl,NA,NA,1,NA",
]


def _make_corpus(tmp_path, *, with_mxl=True):
    (tmp_path / "PDMX.csv").write_text(
        _HEADER + "\n" + "\n".join(_ROWS) + "\n", encoding="utf-8"
    )
    if with_mxl:
        f = tmp_path / "mxl" / "1" / "11" / "QmABC.mxl"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"PK\x03\x04fake")
    return tmp_path


def test_search_clean_only_drops_conflict(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    hits = src.search("")  # bare listing
    titles = {h.title for h in hits}
    assert "Doubtful" not in titles  # license_conflict -> dropped
    assert {"Helvic Head", "Sunset Waltz"} <= titles


def test_license_mapping(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    by_title = {h.title: h for h in src.search("")}
    assert by_title["Helvic Head"].license == License.PUBLIC_DOMAIN
    assert by_title["Sunset Waltz"].license == License.CC0
    assert by_title["Helvic Head"].formats == ("musicxml", "midi")
    assert by_title["Sunset Waltz"].formats == ("musicxml",)  # mid is NA
    assert by_title["Helvic Head"].id == "QmABC"


def test_conflict_row_tagged_gray_when_not_clean(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path), clean_only=False)
    by_title = {h.title: h for h in src.search("")}
    assert by_title["Doubtful"].license == License.GRAY


def test_fetch_returns_local_path(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    ref = next(h for h in src.search("Helvic") if h.title == "Helvic Head")
    path = src.fetch(ref)
    assert path.endswith("QmABC.mxl")
    assert open(path, "rb").read().startswith(b"PK\x03\x04")


def test_unknown_license_defaults_gray(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    by_title = {h.title: h for h in src.search("")}
    assert by_title["WeirdLic"].license == License.GRAY  # not PUBLIC_DOMAIN


def test_fetch_missing_corpus_raises_with_zenodo_hint(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    ref = next(h for h in src.search("Helvic") if h.title == "Helvic Head")
    with pytest.raises(FileNotFoundError) as e:
        src.fetch(ref, fmt="midi")  # mid file was never created
    assert "mid.tar.gz" in str(e.value)


def test_fetch_pdf_does_not_silently_return_mxl(tmp_path):
    # fmt="pdf" must raise, not silently hand back the MusicXML file (finding #3)
    src = PDMXSource(_make_corpus(tmp_path))
    ref = next(h for h in src.search("Helvic") if h.title == "Helvic Head")
    with pytest.raises(ValueError):
        src.fetch(ref, fmt="pdf")


def test_search_missing_index_raises(tmp_path):
    src = PDMXSource(tmp_path)  # no PDMX.csv here
    with pytest.raises(FileNotFoundError) as e:
        src.search("anything")
    assert "PDMX.csv" in str(e.value)


def _helvic(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path))
    return src, next(h for h in src.search("Helvic") if h.title == "Helvic Head")


def test_files_lists_mxl_then_mid_with_disk_sizes(tmp_path):
    _, ref = _helvic(tmp_path)
    files = ref.files()
    assert [(f.filename, f.kind) for f in files] == [
        ("QmABC.mxl", "musicxml"),
        ("QmABC.mid", "midi"),
    ]
    assert files[0].size == len(b"PK\x03\x04fake")
    assert files[1].size is None  # mid corpus not extracted


def test_fetch_pick_by_filename_and_strategy(tmp_path):
    src, ref = _helvic(tmp_path)
    assert ref.fetch(pick="QmABC.mxl").endswith("QmABC.mxl")
    with pytest.raises(FileNotFoundError, match="mid.tar.gz"):
        ref.fetch(pick="QmABC.mid")
    # a strategy only sees extracted files: here just the MusicXML one
    assert ref.fetch(pick=lambda files: files[-1]).endswith("QmABC.mxl")
    assert ref.fetch(pick=ref.files()[0]).endswith("QmABC.mxl")  # a ScoreFile
    with pytest.raises(RuntimeError, match="is a musicxml file, not midi"):
        ref.fetch(fmt="midi", pick="QmABC.mxl")


def test_fetch_max_bytes(tmp_path):
    from scoreseek import ScoreTooLargeError

    _, ref = _helvic(tmp_path)
    assert ref.fetch().endswith("QmABC.mxl")  # local corpus: no default cap
    with pytest.raises(ScoreTooLargeError, match="Smallest: QmABC.mxl"):
        ref.fetch(fmt="musicxml", max_bytes=2)


def test_cap_on_default_fetch_names_the_musicxml_file(tmp_path):
    # the cap must not steer the default to an unextracted MIDI (review #1)
    from scoreseek import ScoreTooLargeError

    _, ref = _helvic(tmp_path)
    with pytest.raises(ScoreTooLargeError, match="QmABC.mxl"):
        ref.fetch(max_bytes=2)


def test_default_fetch_of_a_midi_only_hit_is_unchanged(tmp_path):
    # default fetch stays "the MusicXML file": a MIDI-only hit raises as on main
    (tmp_path / "PDMX.csv").write_text(
        _HEADER
        + "\nOnlyMid,OnlyMid,NA,NA,publicdomain,False,NA,./mid/5/55/QmMID.mid,NA,1,NA\n",
        encoding="utf-8",
    )
    ref = PDMXSource(tmp_path).search("OnlyMid")[0]
    with pytest.raises(ValueError, match="available: \\['mid'\\]"):
        ref.fetch()


def test_strategy_with_nothing_extracted_gives_the_download_hint(tmp_path):
    src = PDMXSource(_make_corpus(tmp_path, with_mxl=False))
    ref = next(h for h in src.search("Helvic") if h.title == "Helvic Head")
    with pytest.raises(FileNotFoundError, match="tar.gz"):
        ref.fetch(pick=lambda files: files[0])


def _corpus_of(tmp_path, rows):
    """An index of ``(title, license)`` rows, each with a MusicXML path."""
    lines = [
        f"{title},{title},NA,NA,{license},False,./mxl/{i}.mxl,NA,NA,1,NA"
        for i, (title, license) in enumerate(rows)
    ]
    (tmp_path / "PDMX.csv").write_text("\n".join([_HEADER, *lines]), encoding="utf-8")
    return PDMXSource(tmp_path)


def test_the_best_matches_come_first_wherever_they_are_in_the_index(tmp_path):
    rows = [(f"Some Lantern No {i}", "cc-zero") for i in range(12)]
    src = _corpus_of(
        tmp_path, [*rows, ("Lantern Song", "cc-zero"), ("Lantern", "cc-zero")]
    )
    hits = src.search("lantern", limit=3)
    assert [h.title for h in hits] == ["Lantern", "Lantern Song", "Some Lantern No 0"]
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert len(src.search("lantern")) == 10
    assert len(src.search("lantern", limit=None)) == 14


def test_unclear_licenses_do_not_take_the_places_of_reusable_scores(
    tmp_path, monkeypatch
):
    import scoreseek

    gray = [("Lantern", "mystery-terms")] * 4
    src = _corpus_of(tmp_path, [*gray, ("Old Lantern", "cc-zero")])
    monkeypatch.setitem(scoreseek.source_registry, "pdmx", src)
    (hit,) = scoreseek.search("lantern", sources=["pdmx"], limit=2)
    assert hit.title == "Old Lantern"


def test_an_empty_or_short_index_row_is_no_error(tmp_path):
    (tmp_path / "PDMX.csv").write_text(f"{_HEADER}\nLantern\n", encoding="utf-8")
    assert PDMXSource(tmp_path).search("lantern") == []
    (tmp_path / "PDMX.csv").write_text("", encoding="utf-8")
    assert PDMXSource(tmp_path).search("lantern") == []


def test_an_undecodable_byte_ends_no_search(tmp_path):
    _corpus_of(tmp_path, [("Lantern", "cc-zero"), ("Broken ?", "cc-zero")])
    index = tmp_path / "PDMX.csv"
    index.write_bytes(index.read_bytes().replace(b"?", b"\xff"))
    (hit,) = PDMXSource(tmp_path).search("lantern")
    assert hit.title == "Lantern"
