from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from skillgap.annotation.dataset import CanonicalVacancy
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.skills import (
    InvalidSkillAnnotation,
    SkillReviewRepository,
    SkillSuggestionSet,
)
from skillgap.annotation.suggestions import generate_suggestions, propose_spans, vocabulary_spans
from skillgap.annotation.taxonomy import SKILL_IDS, TECHNOLOGY_TERMS


def _predict(text: str) -> list[dict]:
    return [
        {
            "start": match.start(),
            "end": match.end(),
            "text": match.group(),
            "label": "programming language",
            "score": 0.8,
        }
        for match in re.finditer("Python", text)
    ]


def test_requested_technologies_match_explicit_spans_with_aliases() -> None:
    text = (
        "Programming languages C, C++, R and Go; Vue, ReactJS, AngularJS, Git; "
        "Object-Relational Mapping (ORM) frameworks (e.g. Hibernate), "
        "Oracle DB, MySQL, MS SQL, Windows, Linux. React Native; Windows Server."
    )
    spans, _counts = propose_spans(text, lambda _text: [], threshold=0.4)
    mapping = {row.surface: row.skill_id for row in spans}
    assert mapping == {
        "C": "skill:c",
        "C++": "skill:cpp",
        "R": "skill:r",
        "Go": "skill:go",
        "Vue": "skill:vue",
        "ReactJS": "skill:react",
        "AngularJS": "skill:angularjs",
        "Git": "skill:git",
        "Object-Relational Mapping": "skill:orm",
        "ORM": "skill:orm",
        "Hibernate": "skill:hibernate",
        "Oracle DB": "skill:oracle_database",
        "MySQL": "skill:mysql",
        "MS SQL": "skill:mssql",
        "Windows": "skill:windows",
        "Linux": "skill:linux",
        "React Native": "skill:react_native",
        "Windows Server": "skill:windows_server",
    }
    assert all(row.model_score is None and row.origin == "taxonomy_match" for row in spans)
    assert all(text[row.start_char : row.end_char] == row.surface for row in spans)
    assert not propose_spans(
        "Grade C. Go to the office. Initial R.", lambda _text: [], threshold=0.4
    )[0]


def test_taxonomy_has_distinct_concepts_and_no_missing_existing_skill_ids() -> None:
    assert len(TECHNOLOGY_TERMS) == len(SKILL_IDS)
    assert {"skill:angular", "skill:angularjs", "skill:orm", "skill:hibernate"} <= SKILL_IDS
    spans, _ = propose_spans(
        "T-SQL, MS SQL, PySpark, Apache Spark", lambda _text: [], threshold=0.4
    )
    assert [row.skill_id for row in spans] == [
        "skill:tsql",
        "skill:mssql",
        "skill:pyspark",
        "skill:spark",
    ]


def test_vocabulary_prefilter_preserves_whitespace_and_unicode_case_matches() -> None:
    text = "React\n\tNative, PYTHON and \u0131OS"
    spans = list(vocabulary_spans(text))
    assert {(row.surface, row.skill_id) for row in spans} >= {
        ("React\n\tNative", "skill:react_native"),
        ("PYTHON", "skill:python"),
        ("\u0131OS", "skill:ios"),
    }
    assert all(text[row.start_char:row.end_char] == row.surface for row in spans)


def test_long_unicode_sources_keep_exact_offsets_and_invalid_predictions_are_rejected() -> None:
    text = "🙂 " + "words " * 170 + "Python " + "more " * 150 + "Python"
    spans, _counts = propose_spans(text, _predict, threshold=0.4)
    assert len(spans) == 2
    assert all(text[row.start_char : row.end_char] == "Python" for row in spans)
    assert all(row.skill_id == "skill:python" and row.requirement == "unclear" for row in spans)

    def bad(_text: str) -> list[dict]:
        return [{"start": 0, "end": 6, "text": "Python", "label": "skill", "score": 0.9}]

    rejected, counts = propose_spans("Office work", bad, threshold=0.4)
    assert not rejected
    assert counts["rejected_invalid_predictions"] == 1


def test_blind_pilot_is_hidden_and_suggestions_do_not_write_human_labels(tmp_path: Path) -> None:
    repo = SkillReviewRepository(tmp_path)
    text = "Python required."
    vacancies = [
        CanonicalVacancy(
            vacancy_key=str(index),
            source_message_key=str(index),
            source_content_hash="source",
            source_message_index=index,
            source_start_line=1,
            source_end_line=1,
            source_text_hash=hashlib.sha256(text.encode()).hexdigest(),
            partition="development",
            annotated_at="2026-10-02T00:00:00+00:00",
            observed_at=None,
            posting_date=None,
            posting_date_basis="unknown",
            title="Synthetic tech role",
            description_text=text,
            tech_relevance="yes",
            market_scope="unclear",
            market_scope_basis="unknown",
        )
        for index in range(1, 7)
    ]
    write_jsonl(repo.vacancies_path, vacancies)
    result = generate_suggestions(
        repo.vacancies_path, repo.suggestions_path, predictor=_predict, model_revision="test-sha"
    )
    assert result["blind_pilot_roles"] == 5
    assert not repo.labels_path.exists()
    assert repo.suggestions("1") == {"state": "blind_pilot"}
    assert repo.get_item("1")["suggestions_available"] is False
    proposal = repo.suggestions("6")
    assert proposal["state"] == "available"
    row = read_jsonl(repo.suggestions_path, SkillSuggestionSet)[-1]
    with pytest.raises(InvalidSkillAnnotation):
        repo.save(
            "1", "no_explicit_skills", [], review_method="assisted", suggestion_run_id=row.run_id
        )
    saved = repo.save(
        "6", "no_explicit_skills", [], review_method="assisted", suggestion_run_id=row.run_id
    )
    assert saved.review_method == "assisted"
    assert saved.suggestion_run_id == row.run_id
    with pytest.raises(ValueError, match="already exist"):
        generate_suggestions(
            repo.vacancies_path,
            repo.suggestions_path,
            predictor=_predict,
            model_revision="test-sha",
        )
