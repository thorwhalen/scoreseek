"""Tests for CoCoPopsSource and POP909Source over tiny synthetic folders (no network)."""

import zipfile

import pytest

from scoreseek.base import License
from scoreseek.sources import CoCoPopsSource, POP909Source
from scoreseek.sources.pop909 import read_xlsx_rows

_HUM = "!!!OTL: Dancing Queen\n!!!COC: Abba\n!!!RRD: 1976/\n**harm\t**kern\n*>Intro\t*>Intro\nI\t.\n*-\t*-\n"


def _cocopops(root):
    rs = root / "RollingStone" / "Data"
    bb = root / "Billboard" / "Data"
    rs.mkdir(parents=True)
    bb.mkdir(parents=True)
    (rs / "ABBA_DancingQueen_1976.hum").write_text(_HUM)
    (bb / "ABBA_Fernando_1976.harm").write_text("**harm\nI\n*-\n")  # no refs: filename
    (bb / "AndyGibb_IfICantHaveYou_1978.harm").write_text(
        "**harm\nI\n*-\n!!!OTL: If I Can't Have You\n!!!COC: Andy Gibb\n"
    )  # Billboard .harm files put the reference records at the end
    return root


def test_cocopops_reads_reference_records(tmp_path):
    src = CoCoPopsSource(_cocopops(tmp_path))
    (hit,) = src.search("dancing queen")
    assert (hit.title, hit.composer, hit.metadata["year"]) == (
        "Dancing Queen",
        "Abba",
        "1976",
    )
    assert hit.license is License.NONCOMMERCIAL and hit.metadata["has_melody"]
    assert hit.fetch().endswith("ABBA_DancingQueen_1976.hum")


def test_cocopops_filename_fallback_and_melody_filter(tmp_path):
    root = _cocopops(tmp_path)
    (hit,) = CoCoPopsSource(root).search("fernando")
    assert (hit.composer, hit.metadata["has_melody"]) == ("ABBA", False)
    assert CoCoPopsSource(root, require_melody=True).search("fernando") == []


def test_cocopops_reference_records_at_the_end(tmp_path):
    (hit,) = CoCoPopsSource(_cocopops(tmp_path)).search("if i can't have you")
    assert hit.composer == "Andy Gibb"
    with pytest.raises(ValueError, match="no \\*\\*kern"):
        hit.fetch(fmt="kern")
    assert hit.fetch().endswith(".harm")


def test_cocopops_missing_says_how_to_get_it(tmp_path):
    with pytest.raises(FileNotFoundError, match="git clone"):
        CoCoPopsSource(tmp_path)


def _xlsx(path, rows):
    cells = "".join(
        f'<row r="{i}">'
        + "".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in row)
        + "</row>"
        for i, row in enumerate(rows, 1)
    )
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{cells}</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)


def _pop909(root):
    pop = root / "POP909"
    (pop / "004").mkdir(parents=True)
    _xlsx(
        pop / "index.xlsx",
        [["song_id", "name", "artist"], ["004", "Dear Friend", "Shunza"]],
    )
    (pop / "004" / "004.mid").write_bytes(b"MThd")
    (pop / "004" / "chord_midi.txt").write_text("0.0\t1.0\tC:maj\n")
    return root


def test_xlsx_reader(tmp_path):
    _xlsx(tmp_path / "x.xlsx", [["a", "b"], ["1", "2"]])
    assert read_xlsx_rows(tmp_path / "x.xlsx") == [["a", "b"], ["1", "2"]]


def test_pop909_search_and_fetch(tmp_path):
    src = POP909Source(_pop909(tmp_path))  # repo folder: finds POP909/ inside
    (hit,) = src.search("dear friend")
    assert (hit.id, hit.composer, hit.license) == ("004", "Shunza", License.GRAY)
    assert hit.fetch().endswith("004/004.mid")
    assert {(f.filename, f.kind) for f in hit.files()} == {
        ("004.mid", "midi"),
        ("chord_midi.txt", "chords"),
    }
    assert hit.fetch(pick="chord_midi.txt").endswith("chord_midi.txt")
    assert hit.fetch(pick=lambda fs: [f for f in fs if f.kind == "chords"][0]).endswith(
        "chord_midi.txt"
    )
    with pytest.raises(ValueError):
        hit.fetch(fmt="pdf")
    with pytest.raises(ValueError):
        hit.fetch(pick="../../etc/passwd")


def test_xlsx_reader_places_cells_by_column(tmp_path):
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>a</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>c</t></is></c></row></sheetData></worksheet>'
    )
    with zipfile.ZipFile(tmp_path / "x.xlsx", "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    assert read_xlsx_rows(tmp_path / "x.xlsx") == [["a", "", "c"]]
