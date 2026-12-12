"""OpenEWLD and Nottingham sources on synthetic checkouts."""

import sqlite3

import pytest

from scoreseek.base import License
from scoreseek.sources import NottinghamSource, OpenEWLDSource


def _openewld(root):
    sheet = root / "dataset" / "A_B" / "Song" / "Song.mxl"
    sheet.parent.mkdir(parents=True)
    sheet.write_bytes(b"PK")
    con = sqlite3.connect(root / "OpenEWLD.db")
    con.executescript(
        """
        create table works (id integer primary key, title string, first_performance_date date,
            language string, path_lyrics string not null, path_leadsheet string not null);
        create table work_author (id integer, author string);
        create table work_genres (id integer, genre string, occurrences integer);
        insert into works values (1, 'Some Song', null, 'English', 'x.txt', 'dataset/A_B/Song/Song.mxl');
        insert into work_author values (1, 'Ann Bee');
        insert into work_genres values (1, 'Jazz', 3);
        """
    )
    con.commit()
    con.close()
    return root


def test_openewld(tmp_path):
    src = OpenEWLDSource(_openewld(tmp_path))
    (hit,) = src.search("some song")
    assert hit.composer == "Ann Bee" and hit.license is License.PUBLIC_DOMAIN
    assert hit.metadata["genres"] == ["Jazz"] and hit.formats == ("mxl",)
    assert src.fetch(hit).endswith("Song.mxl")
    with pytest.raises(ValueError):
        src.fetch(hit, fmt="midi")


def test_openewld_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="git clone"):
        OpenEWLDSource(tmp_path)


ABC = """X: 1
T:Abacus
S:By Someone
M:6/8
K:G
"G"g2g B^AB|"D7"ABc "G"BAG|


X: 2
T:The Other Tune
M:4/4
K:D
"D"DEF|
"""


def test_nottingham(tmp_path):
    (tmp_path / "ABC_cleaned").mkdir()
    (tmp_path / "ABC_cleaned" / "jigs.abc").write_text(ABC)
    src = NottinghamSource(tmp_path)
    (hit,) = src.search("abacus")
    assert hit.id == "jigs.abc#1" and hit.license is License.PERMISSIVE
    assert hit.metadata["meter"] == "6/8" and hit.metadata["key"] == "G"
    tune = src.fetch(hit)
    assert tune.startswith("X: 1") and "Other Tune" not in tune
    assert len(src.search(limit=10)) == 2
