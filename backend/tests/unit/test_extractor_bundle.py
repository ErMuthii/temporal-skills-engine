import ast
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from skillgap.market.extractor_bundle import build_bundle, collect_files


def _dataset(tmp_path: Path) -> Path:
    directory = tmp_path / "dataset"
    directory.mkdir()
    (directory / "manifest.json").write_text(json.dumps({"dataset_id": "d" * 64}))
    (directory / "train.jsonl").write_text('{"tokenized_text": ["a"], "ner": []}\n')
    (directory / "validation.jsonl").write_text('{"tokenized_text": ["b"], "ner": []}\n')
    (directory / "index.jsonl").write_text("not part of the bundle\n")
    return directory


def _sample(tmp_path: Path) -> Path:
    directory = tmp_path / "sample"
    directory.mkdir()
    for name in ("manifest.json", "sample.jsonl", "human-reviews.jsonl"):
        (directory / name).write_text("{}\n")
    (directory / "notes.txt").write_text("private\n")
    return directory


def test_bundle_holds_only_allowlisted_files(tmp_path: Path) -> None:
    files = collect_files(_dataset(tmp_path), _sample(tmp_path))
    assert "dataset/index.jsonl" not in files
    assert "dev_sample/notes.txt" not in files
    assert {name for name in files if not name.startswith("backend/src/skillgap/")} == {
        "backend/pyproject.toml", "dataset/manifest.json", "dataset/train.jsonl",
        "dataset/validation.jsonl", "dev_sample/manifest.json", "dev_sample/sample.jsonl",
        "dev_sample/human-reviews.jsonl",
    }
    assert all(not name.endswith((".env", ".pyc")) for name in files)


def test_unreviewed_sample_is_refused(tmp_path: Path) -> None:
    sample = _sample(tmp_path)
    (sample / "human-reviews.jsonl").unlink()
    with pytest.raises(ValueError, match="must be reviewed"):
        collect_files(_dataset(tmp_path), sample)


def test_bundle_is_reproducible_and_notebook_matches_it(tmp_path: Path) -> None:
    dataset, sample = _dataset(tmp_path), _sample(tmp_path)
    first = build_bundle(dataset, sample, tmp_path / "one")
    second = build_bundle(dataset, sample, tmp_path / "two")
    assert first["zip_sha256"] == second["zip_sha256"]
    archive_path = Path(first["zip"])
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == first["zip_sha256"]
    with zipfile.ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read("bundle-manifest.json"))
        assert set(archive.namelist()) == set(manifest["files"]) | {"bundle-manifest.json"}

    notebook = json.loads(Path(first["notebook"]).read_text())
    code = [cell["source"] for cell in notebook["cells"] if cell["cell_type"] == "code"]
    assert any(first["zip_sha256"] in source for source in code)
    for source in code:
        ast.parse("\n".join(line for line in source.splitlines() if not line.startswith("!")))
    assert all(cell["outputs"] == [] for cell in notebook["cells"] if cell["cell_type"] == "code")


def test_notebook_skips_scoring_without_a_sample(tmp_path: Path) -> None:
    result = build_bundle(_dataset(tmp_path), None, tmp_path / "out")
    text = Path(result["notebook"]).read_text()
    assert "extractor_eval" not in text and not result["includes_dev_sample"]
