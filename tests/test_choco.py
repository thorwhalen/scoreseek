"""ChoCo source on a synthetic checkout (every title and name is invented)."""

import pytest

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
