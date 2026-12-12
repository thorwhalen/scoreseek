"""Tests for HooktheorySource over tiny synthetic Sheet Sage files (no network)."""

import gzip
import json

import pytest

from scoreseek.base import License
from scoreseek.sources.hooktheory import (
    RAW_FILE,
    SIMPLE_FILE,
    HooktheorySource,
)


def _raw_rec(hash_, artist, song, section, *, notes=True):
    note = {"sd": "3", "octave": 0, "beat": 1, "duration": 1, "isRest": not notes}
    return {
        "id": 1,
        "hash": hash_,
        "split": "train",
        "urls": {"song": f"https://example.org/{hash_}"},
        "youtube": {"id": f"yt-{hash_}", "sync": {"abs": [1.0, 9.0], "rel": None}},
        "json": {
            "keys": [{"beat": 1, "scale": "major", "tonic": "C"}],
            "chords": [{"root": 1, "beat": 1, "duration": 4, "type": 5}],
            "notes": [note],
            "meters": [{"beat": 1, "numBeats": 4, "beatUnit": 1}],
            "settings": {"zoom": 1},  # editor state, dropped
        },
        "json_api": {
            "artist": artist,
            "song": song,
            "section": section,
            "xmlData": "<super/>",
        },
    }


def _write(folder, *, raw=True, simple=True):
    recs = {
        "aaa": _raw_rec("aaa", "The Beatles", "Let It Be", "Chorus"),
        "bbb": _raw_rec("bbb", "The Beatles", "Let It Be", "Verse"),
        "ccc": _raw_rec("ccc", "Someone", "Loop Only", "Intro", notes=False),
        "ddd": {**_raw_rec("ddd", "X", "Y", "Z"), "json": None},  # no annotation
    }
    if raw:
        with gzip.open(folder / RAW_FILE, "wt") as f:
            json.dump(recs, f)
    if simple:
        simple_recs = {
            k: {
                "tags": ["MELODY", "HARMONY"],
                "hooktheory": {"artist": "the-beatles", "song": "let-it-be"},
                "alignment": {"refined": {"beats": [0, 4], "times": [1.0, 3.0]}},
                "annotations": {"melody": [{"onset": 0, "offset": 1}]},
            }
            for k in recs
        }
        with gzip.open(folder / SIMPLE_FILE, "wt") as f:
            json.dump(simple_recs, f)
    return folder


def test_search_returns_section_level_hits(tmp_path):
    src = HooktheorySource(_write(tmp_path), index_dir=tmp_path / "idx")
    hits = src.search("let it be")
    assert {h.metadata["section"] for h in hits} == {"Chorus", "Verse"}
    assert all(h.license is License.NONCOMMERCIAL for h in hits)
    assert all(h.composer == "The Beatles" for h in hits)
    assert hits[0].metadata["youtube_id"].startswith("yt-")


def test_melodyless_segments_skipped_by_default(tmp_path):
    folder = _write(tmp_path)
    assert HooktheorySource(folder, index_dir=tmp_path / "i1").search("loop") == []
    keep = HooktheorySource(folder, index_dir=tmp_path / "i2", require_melody=False)
    assert [h.id for h in keep.search("loop")] == ["ccc"]


def test_fetch_writes_one_slim_merged_record(tmp_path):
    src = HooktheorySource(_write(tmp_path), index_dir=tmp_path / "idx")
    hit = src.search("let it be", limit=1)[0]
    rec = json.loads(open(hit.fetch()).read())
    assert rec["meta"]["section"] in {"Chorus", "Verse"}
    assert "xmlData" not in rec["meta"] and "settings" not in rec["json"]
    assert rec["alignment"]["refined"]["times"] == [1.0, 3.0]  # merged from simplified
    assert rec["tags"] == ["MELODY", "HARMONY"]
    with pytest.raises(ValueError):
        hit.fetch(fmt="midi")


def test_simplified_file_alone(tmp_path):
    src = HooktheorySource(_write(tmp_path, raw=False), index_dir=tmp_path / "idx")
    hits = src.search("let it be")
    assert hits and hits[0].composer == "the beatles"  # names from the slugs
    assert hits[0].metadata["section"] == ""  # the simplified file has none


def test_iteration_walks_the_corpus(tmp_path):
    src = HooktheorySource(_write(tmp_path), index_dir=tmp_path / "idx")
    assert sorted(h.id for h in src) == ["aaa", "bbb"]


def test_missing_data_says_how_to_download(tmp_path):
    with pytest.raises(FileNotFoundError, match="download"):
        HooktheorySource(tmp_path / "nowhere")
