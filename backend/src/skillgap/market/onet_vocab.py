"""Stage a pinned O*NET Software Skills workbook for human vocabulary curation.

This module deliberately does not change the active extraction taxonomy.
"""

import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast
from zipfile import ZipFile

from skillgap.annotation.taxonomy import TAXONOMY_VERSION, TECHNOLOGY_TERMS
from skillgap.ingestion.manifest import sha256_file

ONET_RELEASE = "31.0"
ONET_SOURCE_URL = (
    "https://www.onetcenter.org/dl_files/database/db_31_0_excel/Software%20Skills.xlsx"
)
ONET_SHA256 = "9875a87371c8efc6ea9e1c551271a7fadefe2e6f8f5d1d2bca7b0c55face010f"
EXPECTED_ROWS = 31821
HEADERS = (
    "O*NET-SOC Code",
    "Title",
    "Workplace Example",
    "Element ID",
    "Element Name",
    "Hot Technology",
    "In Demand",
)
NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
COLUMN_RE = re.compile(r"^[A-Z]+")


@dataclass(slots=True)
class _Candidate:
    candidate_id: str
    example: str
    status: str
    local_skill_ids: list[str]
    hot_technology: bool = False
    in_demand_for_any_occupation: bool = False
    occupations: set[tuple[str, str]] = field(default_factory=set)
    elements: set[tuple[str, str]] = field(default_factory=set)
    source_row_count: int = 0


def _cell_values(path: Path) -> list[list[str]]:
    """Read the seven-column O*NET XLSX without adding a runtime dependency."""
    with ZipFile(path) as workbook:
        strings_root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
        shared = ["".join(item.itertext()) for item in strings_root.findall("x:si", NS)]
        sheet = ET.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
    rows: list[list[str]] = []
    for row in sheet.findall("x:sheetData/x:row", NS):
        values = [""] * len(HEADERS)
        for cell in row.findall("x:c", NS):
            column = COLUMN_RE.match(cell.attrib.get("r", ""))
            if column is None or len(column.group()) != 1 or not "A" <= column.group() <= "G":
                continue
            index = ord(column.group()) - ord("A")
            if not 0 <= index < len(HEADERS):
                continue
            value = cell.find("x:v", NS)
            if cell.attrib.get("t") == "inlineStr":
                inline = cell.find("x:is", NS)
                values[index] = "" if inline is None else "".join(inline.itertext())
            elif value is not None and value.text is not None:
                values[index] = (
                    shared[int(value.text)] if cell.attrib.get("t") == "s" else value.text
                )
        rows.append(values)
    return rows


def _key(value: str) -> str:
    return " ".join(value.split()).casefold()


def build_candidates(
    source: Path, *, expected_sha256: str = ONET_SHA256, expected_rows: int = EXPECTED_ROWS
) -> tuple[list[dict[str, object]], dict[str, object]]:
    source_hash = sha256_file(source)
    if source_hash != expected_sha256:
        raise ValueError("O*NET workbook checksum differs from the pinned 31.0 source")
    rows = _cell_values(source)
    if not rows or tuple(rows[0]) != HEADERS:
        raise ValueError("O*NET Software Skills workbook has an unexpected schema")
    if len(rows) - 1 != expected_rows:
        raise ValueError("O*NET Software Skills row count differs from the pinned release")

    local: dict[str, set[str]] = defaultdict(set)
    for term in TECHNOLOGY_TERMS:
        for label in (term.name, *term.aliases):
            local[_key(label)].add(term.id)
    grouped: dict[str, _Candidate] = {}
    for line_number, row in enumerate(rows[1:], start=2):
        code, title, example, element_id, element_name, hot, in_demand = (
            value.strip() for value in row
        )
        if not all((code, title, example, element_id, element_name)):
            raise ValueError(f"Missing required O*NET value on row {line_number}")
        if hot not in {"Y", "N"} or in_demand not in {"Y", "N"}:
            raise ValueError(f"Invalid O*NET technology flag on row {line_number}")
        key = _key(example)
        if key not in grouped:
            grouped[key] = _Candidate(
                candidate_id="onet31:" + hashlib.sha256(key.encode()).hexdigest()[:16],
                example=example,
                status="existing_exact" if local.get(key) else "pending_review",
                local_skill_ids=sorted(local.get(key, set())),
            )
        item = grouped[key]
        item.hot_technology = item.hot_technology or hot == "Y"
        item.in_demand_for_any_occupation = (
            item.in_demand_for_any_occupation or in_demand == "Y"
        )
        item.occupations.add((code, title))
        item.elements.add((element_id, element_name))
        item.source_row_count += 1

    candidates: list[dict[str, object]] = []
    for _, item in sorted(grouped.items()):
        candidates.append({
            "candidate_id": item.candidate_id,
            "example": item.example,
            "status": item.status,
            "local_skill_ids": item.local_skill_ids,
            "hot_technology": item.hot_technology,
            "in_demand_for_any_occupation": item.in_demand_for_any_occupation,
            "source_row_count": item.source_row_count,
            "occupations": [
                {"code": code, "title": title} for code, title in sorted(item.occupations)
            ],
            "elements": [
                {"id": element_id, "name": name} for element_id, name in sorted(item.elements)
            ],
        })
    manifest = {
        "stage_version": "onet-software-candidates/v1",
        "source_release": ONET_RELEASE,
        "source_url": ONET_SOURCE_URL,
        "source_sha256": source_hash,
        "source_rows": len(rows) - 1,
        "distinct_examples": len(candidates),
        "existing_exact": sum(item["status"] == "existing_exact" for item in candidates),
        "pending_review": sum(item["status"] == "pending_review" for item in candidates),
        "active_taxonomy_version": TAXONOMY_VERSION,
        "note": "Candidates only. O*NET flags are not corpus demand or trend statistics.",
    }
    return candidates, manifest


def stage_workbook(
    source: Path,
    output_root: Path,
    *,
    expected_sha256: str = ONET_SHA256,
    expected_rows: int = EXPECTED_ROWS,
) -> Path:
    candidates, manifest = build_candidates(
        source, expected_sha256=expected_sha256, expected_rows=expected_rows
    )
    source_hash = cast(str, manifest["source_sha256"])
    destination = output_root / f"onet-software-{ONET_RELEASE}-{source_hash[:12]}"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite staged vocabulary: {destination}")
    destination.mkdir(parents=True)
    with (destination / "candidates.jsonl").open("w", encoding="utf-8") as output:
        for item in candidates:
            output.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    destination = stage_workbook(args.source, args.output_root)
    print((destination / "manifest.json").read_text(encoding="utf-8"))
    print(f"Staged at {destination}")


if __name__ == "__main__":
    main()
