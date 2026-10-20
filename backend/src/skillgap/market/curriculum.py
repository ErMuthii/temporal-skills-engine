"""Compare course outlines with the skills named in job postings.

A skill counts as covered only when an outline *names* it (dictionary match against the same
taxonomy version the market report used). Optional semantic matching lists skills that are merely
close to an outline topic as "possibly covered"; those never change the coverage figures.

An outline that does not name a skill may still teach it, and a market mention is not a hiring
requirement. Both limits are written into every report.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from skillgap.annotation.suggestions import alias_matches
from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.core.config import settings
from skillgap.market.corpus import digest_json

VERSION = "curriculum-gap/v1"
PINNED_TAXONOMY_ID = "6a1c8b7ee55ff4b4d1dba3c42c00b40c12a1ebfff468d6ea2141a89fa92ba870"
SUPPORTED_SUFFIXES = (".txt", ".md", ".docx", ".pdf")
SOURCE_KINDS = ("real", "synthetic_example")
MAX_COURSE_CHARS = 500_000
MIN_MARKET_POSTINGS = 30
DEFAULT_TOP_N = 30
RARE_SHARE_PCT = 1.0
SEMANTIC_THRESHOLD = 0.5  # untuned heuristic: related topics are shown for review, not counted
SEMANTIC_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LIMITATIONS = (
    "An outline that does not name a skill may still teach it, for example in labs or projects.",
    "A skill's share is how often postings name it; it does not show employers require it.",
    "Only skills in the project's dictionary are recognised, and matches are by name.",
    "The market data is one source over a few months, not all jobs.",
)


class TextEncoder(Protocol):
    def encode(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Course:
    course_id: str
    title: str
    text: str
    sha256: str
    source_file: str


# ---- reading outlines -------------------------------------------------------------------


def read_outline(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".docx":
        document = importlib.import_module("docx").Document(str(path))
        parts = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            parts += [cell.text for row in table.rows for cell in row.cells]
        return "\n".join(parts)
    if suffix == ".pdf":
        reader = importlib.import_module("pypdf").PdfReader(str(path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if len(text.strip()) < 50:
            raise ValueError(
                f"{path.name} has no selectable text (a scanned PDF?). Export it as text or "
                "Word, or run it through OCR first."
            )
        return text
    raise ValueError(f"Unsupported file type: {path.name}")


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "course"


def load_courses(folder: Path) -> tuple[list[Course], dict[str, Any]]:
    """Every supported file in the folder is one course; programme.json is optional metadata."""
    meta_path = folder / "programme.json"
    meta: dict[str, Any] = (
        json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    )
    meta.setdefault("source_kind", "real")
    meta.setdefault("institution", "Not stated")
    meta.setdefault("programme", folder.name)
    if meta["source_kind"] not in SOURCE_KINDS:
        raise ValueError(f"source_kind must be one of {SOURCE_KINDS}")
    courses: list[Course] = []
    seen: set[str] = set()
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in SUPPORTED_SUFFIXES or path.name.startswith("."):
            continue
        text = read_outline(path)[:MAX_COURSE_CHARS].strip()
        if not text:
            raise ValueError(f"{path.name} is empty")
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest in seen:
            continue  # the same outline saved twice
        seen.add(digest)
        first = next((line.strip(" #*-\t") for line in text.splitlines() if line.strip()), "")
        courses.append(Course(
            course_id=_slug(path.stem), title=first[:120] if first else path.stem, text=text,
            sha256=digest, source_file=path.name,
        ))
    if not courses:
        raise ValueError(f"No course outlines found in {folder} ({', '.join(SUPPORTED_SUFFIXES)})")
    if len({course.course_id for course in courses}) != len(courses):
        raise ValueError("Two files give the same course id; rename one")
    return courses, meta


def load_vocabulary(taxonomy_file: Path | None = None) -> TechnologyVocabulary:
    path = taxonomy_file or settings.skill_taxonomy_file or (
        settings.annotation_data_root / "processed" / "vocabulary_versions"
        / PINNED_TAXONOMY_ID / "taxonomy.json"
    )
    return TechnologyVocabulary.model_validate_json(path.read_text(encoding="utf-8"))


# ---- skills named in the outlines --------------------------------------------------------


def named_skills(course: Course, terms: list[TechnologyTerm]) -> dict[str, list[str]]:
    """Skill id -> distinct surfaces found in the course text (explicit matches only)."""
    found: dict[str, list[str]] = defaultdict(list)
    for term, match in alias_matches(course.text, terms):
        if match.group() not in found[term.id]:
            found[term.id].append(match.group())
    return {skill_id: surfaces[:3] for skill_id, surfaces in found.items()}


# ---- optional semantic matching ----------------------------------------------------------


class SentenceEncoder:
    """A small general-purpose sentence model, loaded lazily."""

    def __init__(self, model_id: str = SEMANTIC_MODEL) -> None:
        try:
            module = importlib.import_module("sentence_transformers")
        except ImportError as error:
            raise RuntimeError("Install the optional role-model dependency first") from error
        self.model = module.SentenceTransformer(model_id)

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [[float(value) for value in vector] for vector in vectors]


def topic_lines(text: str) -> list[str]:
    """Short topic statements from an outline: bullets and sentences (not the title line)."""
    lines: list[str] = []
    body = text.split("\n", 1)[1] if "\n" in text.strip() else ""
    for raw in body.splitlines():
        for piece in re.split(r"(?<=[.;])\s+", raw.strip(" \t-*#•")):
            piece = piece.strip(" \t-*#•")
            if 15 <= len(piece) <= 240:
                lines.append(piece)
    return lines


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def related_topics(
    courses: list[Course],
    candidates: list[TechnologyTerm],
    encoder: TextEncoder,
    threshold: float,
) -> dict[str, dict[str, Any]]:
    """For each skill the outlines do not name, the closest outline topic if it is close enough."""
    entries = [
        (course, line) for course in courses for line in topic_lines(course.text)
    ]
    if not entries or not candidates:
        return {}
    line_vectors = [_unit(v) for v in encoder.encode([line for _, line in entries])]
    skill_vectors = [
        _unit(v) for v in encoder.encode([f"{term.name}, a {term.category}" for term in candidates])
    ]
    related: dict[str, dict[str, Any]] = {}
    for term, skill_vector in zip(candidates, skill_vectors, strict=True):
        scores = [sum(a * b for a, b in zip(skill_vector, vector, strict=True))
                  for vector in line_vectors]
        best = max(range(len(scores)), key=scores.__getitem__)
        if scores[best] >= threshold:
            course, line = entries[best]
            related[term.id] = {
                "course_id": course.course_id, "course_title": course.title,
                "line": line, "similarity": round(scores[best], 3),
            }
    return related


# ---- the gap report ---------------------------------------------------------------------


def _latest_complete_period(report: dict[str, Any]) -> str:
    complete = [row["period"] for row in report["periods"] if row["state"] == "complete"]
    if not complete:
        raise ValueError("The market report has no complete month to compare with")
    return str(complete[-1])


def build_gap_report(
    market: dict[str, Any],
    courses: list[Course],
    vocabulary: TechnologyVocabulary,
    programme: dict[str, Any],
    *,
    period: str | None = None,
    top_n: int = DEFAULT_TOP_N,
    encoder: TextEncoder | None = None,
    semantic_threshold: float = SEMANTIC_THRESHOLD,
) -> dict[str, Any]:
    taxonomy = market["extraction_config"].get("taxonomy_version")
    if taxonomy != vocabulary.version:
        raise ValueError(
            f"The market report used taxonomy {taxonomy} but the outlines were read with "
            f"{vocabulary.version}. Use the same version so skill ids match."
        )
    period = period or _latest_complete_period(market)
    period_row = next((row for row in market["periods"] if row["period"] == period), None)
    if period_row is None or period_row["state"] != "complete":
        raise ValueError(f"{period} is not a complete month in the market report")
    terms = list(vocabulary.terms)
    if any(char in term.id for term in terms for char in ".[]"):
        raise ValueError("A skill id contains . [ or ], which report paths cannot address")
    by_id = {term.id: term for term in terms}

    per_course = {course.course_id: named_skills(course, terms) for course in courses}
    taught: dict[str, list[str]] = defaultdict(list)
    for course in courses:
        for skill_id in per_course[course.course_id]:
            taught[skill_id].append(course.course_id)
    titles = {course.course_id: course.title for course in courses}

    rows = []
    for skill in market["skills"]:
        row = next((item for item in skill["periods"] if item["period"] == period), None)
        if (row is None or row["share_pct"] is None
                or row["postings_mentioning_skill"] < MIN_MARKET_POSTINGS):
            continue
        rows.append((skill, row))
    rows.sort(key=lambda item: (-item[1]["share_pct"], item[0]["skill_id"]))
    top = rows[:top_n]
    if not top:
        raise ValueError("No skills meet the minimum number of postings for this view")

    uncovered = [by_id[skill["skill_id"]] for skill, _ in top
                 if skill["skill_id"] not in taught and skill["skill_id"] in by_id]
    related = related_topics(courses, uncovered, encoder, semantic_threshold) if encoder else {}

    skills = []
    for skill, row in top:
        skill_id = skill["skill_id"]
        status = "covered" if skill_id in taught else (
            "related" if skill_id in related else "gap")
        skills.append({
            "skill_id": skill_id, "name": skill["name"],
            "category": by_id[skill_id].category if skill_id in by_id else None,
            "share_pct": row["share_pct"], "postings": row["postings_mentioning_skill"],
            "total_postings": row["total_postings"],
            "change_percentage_points": row["change_percentage_points"],
            "comparison_state": row["comparison_state"],
            "status": status,
            "courses": [{"course_id": c, "title": titles[c]} for c in taught.get(skill_id, [])],
            "related": related.get(skill_id),
        })
    covered = [item for item in skills if item["status"] == "covered"]
    market_by_id = {skill["skill_id"]: skill for skill in market["skills"]}
    rare = []
    for skill_id, course_ids in taught.items():
        row = next((r for r in market_by_id.get(skill_id, {}).get("periods", [])
                    if r["period"] == period), None)
        share = row["share_pct"] if row else None
        if share is None or share < RARE_SHARE_PCT:
            rare.append({
                "skill_id": skill_id, "name": by_id[skill_id].name, "share_pct": share,
                "courses": [{"course_id": c, "title": titles[c]} for c in course_ids],
            })
    rare.sort(key=lambda item: (item["share_pct"] is not None, item["share_pct"] or 0,
                                item["name"]))
    total_share = sum(item["share_pct"] for item in skills)
    course_rows = [
        {
            "course_id": course.course_id, "title": course.title,
            "source_file": course.source_file,
            "skills_named": len(per_course[course.course_id]),
            "skills": [
                {"skill_id": skill_id, "name": by_id[skill_id].name, "surfaces": surfaces}
                for skill_id, surfaces in sorted(
                    per_course[course.course_id].items(), key=lambda item: by_id[item[0]].name)
            ],
        }
        for course in courses
    ]
    filters = market.get("filters", {})
    identity = {
        "version": VERSION, "courses": sorted(course.sha256 for course in courses),
        "batch_id": market["batch_id"], "filters": filters, "period": period, "top_n": top_n,
        "taxonomy": vocabulary.version, "semantic": semantic_threshold if encoder else None,
    }
    return {
        "version": VERSION,
        "gap_id": digest_json(identity),
        "source_kind": programme["source_kind"],
        "programme": {"institution": programme["institution"],
                      "programme": programme["programme"]},
        "market": {
            "batch_id": market["batch_id"], "corpus_id": market["corpus_id"],
            "taxonomy_version": vocabulary.version, "period": period,
            "role": filters.get("role"), "country": filters.get("country"),
            "total_postings": period_row["total_postings"],
            "minimum_skill_postings": MIN_MARKET_POSTINGS,
            "source_version": market["source_version"],
        },
        "curriculum": {
            "courses": course_rows,
            "skills_named": len(taught),
            "text_sha256": hashlib.sha256(
                "".join(sorted(course.sha256 for course in courses)).encode()).hexdigest(),
        },
        "coverage": {
            "top_n": len(skills), "covered": len(covered),
            "related": sum(item["status"] == "related" for item in skills),
            "gaps": sum(item["status"] == "gap" for item in skills),
            "covered_pct": round(100 * len(covered) / len(skills), 2),
            "share_weighted_pct": round(
                100 * sum(item["share_pct"] for item in covered) / total_share, 2),
            "semantic_threshold": semantic_threshold if encoder else None,
        },
        "skills": skills,
        "taught_rarely_named": rare,
        "rare_share_pct": RARE_SHARE_PCT,
        "limitations": list(LIMITATIONS),
    }


# ---- storing and the command line -------------------------------------------------------


def write_gap_report(gap: dict[str, Any], output_root: Path) -> Path:
    """Store the report with its validated explanation; `latest.json` points at the newest."""
    from skillgap.market.curriculum_explain import explain_gap

    complete = {**gap, "explanation": explain_gap(gap)}
    directory = output_root / str(gap["gap_id"])
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(
        json.dumps(complete, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output_root / "latest.json").write_text(json.dumps({"gap_id": gap["gap_id"]}) + "\n")
    return directory / "report.json"


async def _load_market_report(
    batch_id: str | None, role: str | None, country: str | None
) -> dict[str, Any]:
    from sqlalchemy import select

    from skillgap.database.models import MarketBatch
    from skillgap.database.session import SessionFactory
    from skillgap.market.statistics import trend_report

    async with SessionFactory() as session:
        if batch_id is None:
            batch = await session.scalar(
                select(MarketBatch).where(MarketBatch.status == "completed")
                .order_by(MarketBatch.created_at.desc()).limit(1))
            if batch is None:
                raise ValueError("No completed extraction batch is available")
            batch_id = batch.batch_id
        report = await trend_report(session, batch_id, role=role, country=country)
        await session.commit()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--courses", required=True, type=Path, help="folder of course outlines")
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--taxonomy-file", type=Path)
    parser.add_argument("--market-report", type=Path, help="a saved trend-report JSON")
    parser.add_argument("--batch-id", help="read the report from PostgreSQL instead")
    parser.add_argument("--role")
    parser.add_argument("--country")
    parser.add_argument("--period")
    parser.add_argument("--top-n", type=int, default=DEFAULT_TOP_N)
    parser.add_argument("--semantic", action="store_true", help="also list close topics")
    parser.add_argument("--semantic-threshold", type=float, default=SEMANTIC_THRESHOLD)
    args = parser.parse_args()
    courses, programme = load_courses(args.courses)
    market = (
        json.loads(args.market_report.read_text(encoding="utf-8")) if args.market_report
        else asyncio.run(_load_market_report(args.batch_id, args.role, args.country))
    )
    gap = build_gap_report(
        market, courses, load_vocabulary(args.taxonomy_file), programme, period=args.period,
        top_n=args.top_n, encoder=SentenceEncoder() if args.semantic else None,
        semantic_threshold=args.semantic_threshold,
    )
    path = write_gap_report(gap, args.output_root)
    print(json.dumps({"report": str(path), "coverage": gap["coverage"],
                      "source_kind": gap["source_kind"]}, indent=2))


if __name__ == "__main__":
    main()
