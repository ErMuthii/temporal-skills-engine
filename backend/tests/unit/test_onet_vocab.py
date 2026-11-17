"""Synthetic workbook checks for the pinned O*NET candidate staging path."""

import hashlib
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

from skillgap.market.onet_vocab import HEADERS, build_candidates, stage_workbook


def _workbook(path: Path, rows: list[tuple[str, ...]]) -> str:
    xml_rows = []
    for number, row in enumerate((HEADERS, *rows), start=1):
        cells = "".join(
            f'<c r="{chr(65 + index)}{number}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
            for index, value in enumerate(row)
        )
        xml_rows.append(f'<row r="{number}">{cells}</row>')
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(path, "w") as output:
        output.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}"/>')
        output.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{ns}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>',
        )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_stage_preserves_occupation_metadata_without_promoting_terms(tmp_path: Path) -> None:
    source = tmp_path / "Software Skills.xlsx"
    digest = _workbook(
        source,
        [
            ("15-1252.00", "Software Developers", "Python", "2.E.1", "Programming", "Y", "N"),
            ("15-1253.00", "Testers", " python ", "2.E.1", "Programming", "N", "Y"),
            ("15-1252.00", "Software Developers", "Groovy", "2.E.1", "Programming", "N", "N"),
        ],
    )
    candidates, manifest = build_candidates(source, expected_sha256=digest, expected_rows=3)
    assert manifest["distinct_examples"] == 2
    assert manifest["source_rows"] == 3
    assert manifest["existing_exact"] == 1
    python = next(item for item in candidates if item["example"] == "Python")
    assert python["status"] == "existing_exact"
    assert python["local_skill_ids"] == ["skill:python"]
    assert python["hot_technology"] is True
    assert python["in_demand_for_any_occupation"] is True
    assert python["occupations"] == [
        {"code": "15-1252.00", "title": "Software Developers"},
        {"code": "15-1253.00", "title": "Testers"},
    ]
    groovy = next(item for item in candidates if item["example"] == "Groovy")
    assert groovy["status"] == "pending_review"


def test_rejects_changed_checksum_and_schema(tmp_path: Path) -> None:
    source = tmp_path / "Software Skills.xlsx"
    digest = _workbook(
        source,
        [("15-1252.00", "Developers", "Python", "2.E.1", "Programming", "N", "N")],
    )
    with pytest.raises(ValueError, match="checksum"):
        build_candidates(source, expected_rows=1)
    with pytest.raises(ValueError, match="row count"):
        build_candidates(source, expected_sha256=digest, expected_rows=2)


def test_rejects_overwriting_a_staged_version(tmp_path: Path) -> None:
    source = tmp_path / "Software Skills.xlsx"
    digest = _workbook(
        source,
        [("15-1252.00", "Developers", "Python", "2.E.1", "Programming", "N", "N")],
    )
    destination = stage_workbook(
        source, tmp_path / "staged", expected_sha256=digest, expected_rows=1
    )
    assert (destination / "manifest.json").exists()
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        stage_workbook(source, tmp_path / "staged", expected_sha256=digest, expected_rows=1)
