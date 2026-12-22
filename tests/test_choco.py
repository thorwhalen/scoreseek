"""ChoCo source on a synthetic checkout (every title and name is invented)."""

import pytest

import scoreseek
from scoreseek.base import License
from scoreseek.sources import ChoCoSource


def _partition(root, name, header, *rows, files=()):
    folder = root / "partitions" / name / "choco"
    (folder / "jams").mkdir(parents=True)
    (folder / "meta.csv").write_text(
        "\n".join([header, *rows]) + "\n", encoding="utf-8"
    )
    for file in files:
        (folder / "jams" / file).write_text("{}", encoding="utf-8")


@pytest.fixture
def choco(tmp_path):
    base = "../../partitions"
    _partition(
        tmp_path,
        "isophonics",
        "id,file_performer,file_title,jams_path",
        f"iso_0,The Invented,Paper Lanterns,{base}/isophonics/choco/jams/iso_0.jams",
        "iso_1,Nobody,No File,",
        files=["iso_0.jams"],
    )
    _partition(
        tmp_path,
        "jaah",
        "id,track_title,track_performer,jams_path",
        f"jaah_0,Paper Lanterns Blues,A. Player,{base}/jaah/choco/jams/jaah_0.jams",
    )
    _partition(
        tmp_path,
        "jazz-corpus",
        "id,jams_path",
        f"jazz-corpus_2,{base}/jazz-corpus/choco/jams/jazz-corpus_2.jams",
    )
    return tmp_path


def test_choco_searches_every_partition_and_tags_licenses(choco):
    src = ChoCoSource(choco)
    assert src.partitions == ("isophonics", "jaah", "jazz-corpus")
    hits = {h.metadata["partition"]: h for h in src.search("paper lanterns")}
    assert hits["isophonics"].license is License.PERMISSIVE
    assert hits["jaah"].license is License.NONCOMMERCIAL
    assert hits["isophonics"].composer == "The Invented"
    assert hits["isophonics"].metadata["has_melody"] is False
    assert src.fetch(hits["isophonics"]).endswith("iso_0.jams")
    with pytest.raises(FileNotFoundError, match="re-clone"):
        src.fetch(hits["jaah"])
    with pytest.raises(ValueError, match="JAMS only"):
        src.fetch(hits["isophonics"], fmt="midi")
    assert not src.search("no file")  # a row naming no file is not a hit
    assert [h.title for h in src.search("jazz-corpus_2")] == ["jazz-corpus_2"]


def test_choco_partitions_and_missing_clone(choco, tmp_path_factory):
    assert [
        h.metadata["partition"]
        for h in ChoCoSource(choco, partitions=["jaah"]).search("paper lanterns")
    ] == ["jaah"]
    with pytest.raises(ValueError, match="no partition"):
        ChoCoSource(choco, partitions=["jah"])
    with pytest.raises(FileNotFoundError, match="git clone"):
        ChoCoSource(tmp_path_factory.mktemp("empty"))


def test_choco_refuses_a_ref_outside_the_partitions(choco):
    src = ChoCoSource(choco)
    (hit,) = src.search("invented", composer="invented")
    hit.id = "partitions/../../etc/passwd"
    with pytest.raises(ValueError, match="unsafe"):
        src.fetch(hit)


def _jams_row(partition, sub, name):
    return f"../../partitions/{partition}/choco/{sub}jams/{name}.jams"


@pytest.fixture
def real_shapes(tmp_path):
    """One partition per header shape the real repository uses (values invented)."""
    for partition, sub, header, row in [
        (
            "ireal-pro",
            "forum/",
            "id,title,artists,jams_path",
            "f1,Glass Orchard,Ann Bee",
        ),
        (
            "biab-internet-corpus",
            "",
            "id,score_title,score_authors,jams_path",
            "b1,Glass Harbour   ,Cy Dee",
        ),
        (
            "wikifonia",
            "",
            "id,file_authors,score_composers,file_title,jams_path",
            "w1,Ed Eff,Gee Aitch,Glass Meadow",
        ),
        (
            "weimar",
            "",
            "id,title,performers,composers,jams_path",
            "m1,Glass Bridge,Ivy Jay,\"['Kay, Ell']\"",
        ),
        (
            "mozart-piano-sonatas",
            "",
            "id,composers,title,movement_no,jams_path",
            "z1,Em En,Glass Sonata,2",
        ),
        (
            "chordify",
            "",
            "id,track_title,track_performer,jams_path",
            "c1,Glass Road,Oh Pea",
        ),
    ]:
        folder = tmp_path / "partitions" / partition / "choco" / sub
        (folder / "jams").mkdir(parents=True)
        name = row.split(",")[0]
        (folder / "jams" / f"{name}.jams").write_text("{}", encoding="utf-8")
        (folder / "meta.csv").write_text(
            f"{header}\n{row},{_jams_row(partition, sub, name)}\n", encoding="utf-8"
        )
    return tmp_path


def test_every_real_header_shape_is_found_tagged_and_fetched(real_shapes):
    src = ChoCoSource(real_shapes)
    hits = {h.metadata["partition"]: h for h in src.search("glass", limit=None)}
    assert {p: (h.title, h.license) for p, h in hits.items()} == {
        "ireal-pro": ("Glass Orchard", License.GRAY),
        "biab-internet-corpus": ("Glass Harbour", License.GRAY),
        "wikifonia": ("Glass Meadow", License.GRAY),
        "weimar": ("Glass Bridge", License.PERMISSIVE),
        "mozart-piano-sonatas": ("Glass Sonata", License.NONCOMMERCIAL),
        "chordify": ("Glass Road", License.NONCOMMERCIAL),
    }
    assert hits["weimar"].composer == "Ivy Jay, Kay, Ell"
    assert hits["wikifonia"].composer == "Ed Eff, Gee Aitch"
    assert hits["mozart-piano-sonatas"].metadata["movement"] == "2"
    for hit in hits.values():
        assert src.fetch(hit).endswith(".jams")
    hits["weimar"].id = "/etc/passwd"
    with pytest.raises(ValueError, match="unsafe"):
        src.fetch(hits["weimar"])
    assert ChoCoSource(real_shapes, partitions=["weimar", "weimar"]).partitions == (
        "weimar",
    )


def test_restricted_hits_do_not_crowd_out_permitted_ones(real_shapes, monkeypatch):
    from scoreseek import registry

    monkeypatch.setitem(registry.sources, "choco", ChoCoSource(real_shapes))
    safe = scoreseek.search("glass", sources=["choco"], limit=1)
    assert [h.title for h in safe] == ["Glass Bridge"]
    everything = scoreseek.search(
        "glass", sources=["choco"], limit=10, allow_copyrighted=True
    )
    assert len(everything) == 6


def test_a_partition_nobody_has_read_the_terms_of_is_gray():
    from scoreseek.sources.choco import _license

    assert _license("isophonics") is License.PERMISSIVE
    assert _license("a-partition-added-later") is License.GRAY
