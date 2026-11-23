"""The gap report PDF carries the report's own figures, provenance and limits."""

import io
from typing import Any

import pytest
from pypdf import PdfReader
from test_cv_skills import FakeSession
from test_gap import _trend

from skillgap.api.main import app
from skillgap.api.routes import market
from skillgap.database.session import get_session
from skillgap.market.gap import assemble_gap
from skillgap.market.gap_pdf import clean, month_range, render_gap_pdf
from skillgap.market.skill_coverage import group_skill_coverage


def _report(**filters: Any) -> dict[str, Any]:
    body = assemble_gap(_trend(), ["skill:python", "skill:rust"], "all", top_n=3)
    return {
        "gap_id": "abc123def4567890",
        "version": "skills-gap/v1",
        "generated_at": "2026-10-23T12:00:00+00:00",
        "filters": {"role": "data_ai", "role_label": "data and AI", "country": None,
                    "kind": "all", "target_role": None, "target_role_label": None,
                    "role_version": None, **filters},
        **body,
        "alongside": {"items": [{
            "skill_id": "skill:docker", "name": "Docker", "kind": "tool", "with_skill": "Python",
            "both_postings": 60, "with_postings": 130, "conditional_pct": 46.2,
            "share_pct": 32.0, "lift": 1.44}], "scope": "all", "method": "max"},
        "posting_match": {
            "postings_with_tracked_skills": 180,
            "thresholds": [{"at_least_pct": 50, "postings": 36, "share_pct": 20.0},
                           {"at_least_pct": 70, "postings": 9, "share_pct": 5.0},
                           {"at_least_pct": 90, "postings": 2, "share_pct": 1.11}],
            "examples": [{"posting_key": "p1", "title": "[인재풀] Data Engineer Intern",
                          "company": "", "source_url": None,
                          "posted_at": "2026-09-02T00:00:00+00:00", "country": None,
                          "named_skills": 4, "covered_pct": 75.0, "covered": ["Python"],
                          "missing": ["Docker <script>"]}],
            "definition": "share of named skills", "example_rule": "Examples may be closed.",
        },
        "provenance": {"batch_id": "b" * 64, "corpus_id": "c" * 64,
                       "source_url": "https://example.org/dataset", "source_version": "v1",
                       "taxonomy_version": "local-skills/v5-test",
                       "extraction_method": "dictionary", "data_start": "2026-08-01",
                       "data_end_exclusive": "2026-10-01"},
        "caveats": ["A mention is not a requirement."],
        "limitations": ["Synthetic fixture."],
    }


def _text(document: bytes) -> str:
    return " ".join(page.extract_text() for page in PdfReader(io.BytesIO(document)).pages)


def _links(page: Any) -> set[str]:
    return {annotation.get_object()["/A"]["/URI"] for annotation in page.get("/Annots", [])
            if annotation.get_object().get("/A", {}).get("/URI")}


def test_the_pdf_explains_the_pathway_classifier_and_lists_roles_apart():
    nearest = {
        "targets": [
            {"kind": "pathway", "family": "data_ai", "target_role": None, "label": "data and AI",
             "postings": 900, "similarity": 0.5, "shared_skills": ["Python"], "shared_count": 1},
            {"kind": "role", "family": "data_ai", "target_role": "data_engineer",
             "label": "Data engineer", "postings": 500, "similarity": 0.4321,
             "shared_skills": ["Python"], "shared_count": 1},
        ],
        "classifier": {
            "state": "ready", "method": "A logistic regression trained on the skills named.",
            "pathways": [{"family": "data_ai", "label": "data and AI", "score_pct": 61.4,
                          "supporting": [{"skill_id": "skill:python", "name": "Python",
                                          "weight": 1.2}],
                          "opposing": [{"skill_id": "skill:java", "name": "Java",
                                        "weight": -0.4}]}],
        },
    }
    text = " ".join(_text(render_gap_pdf(_report(), nearest)).split())
    for expected in ["Closest pathways", "61 of 100", "Python; pulled away by Java",
                     "Closest roles", "Data engineer (Data & AI)"]:
        assert expected in text, expected
    assert "(pathway)" not in text


def test_the_pdf_holds_the_figures_sections_and_provenance():
    nearest = {"targets": [{"kind": "role", "family": "data_ai", "target_role": "data_engineer",
                            "label": "Data engineer", "postings": 500, "similarity": 0.4321,
                            "shared_skills": ["Python"], "shared_count": 1}]}
    document = render_gap_pdf(_report(), nearest)
    assert document.startswith(b"%PDF-")
    text = " ".join(_text(document).split())
    for expected in [
        "SKILLS GAP REPORT", "Data & AI", "1 of 3", "postings analysed",
        "Your biggest gaps", "SQL", "Often named alongside your skills", "46.2% (60 of 130)",
        "Postings you already mostly match", "Data Engineer Intern", "may be closed",
        "Closest pathways and roles", "Data engineer (Data & AI)", "0.43",
        "Your other marked skills", "skill:rust (not named here)",
        "Method and sources", "A mention is not a requirement.", "local-skills/v5-test",
        "Report abc123def4567890", "Page 1 of",
    ]:
        assert expected in text, expected
    # Markup in data is escaped, not interpreted, and undrawable tags are dropped.
    assert "Docker <script>" in text
    assert "[" not in text.split("Data Engineer Intern")[0][-5:]


def test_a_role_report_names_the_role_and_its_unreviewed_labels():
    document = render_gap_pdf(_report(target_role="data_engineer",
                                      target_role_label="Data engineer",
                                      role_version="title-roles/v1-test"))
    text = " ".join(_text(document).split())
    assert "Data engineer" in text and "Data & AI pathway" in text
    assert "title-roles/v1-test (automatic, not yet reviewed)" in text


def test_reports_without_measured_coverage_are_refused():
    report = _report()
    report["coverage"] = None
    with pytest.raises(ValueError, match="no measured coverage"):
        render_gap_pdf(report)


def test_text_is_cleaned_for_the_standard_fonts():
    assert clean("[인재풀] Software Engineer – Intern") == "Software Engineer – Intern"
    assert clean("[EDS] C# & <b>") == "[EDS] C# &amp; &lt;b&gt;"
    assert month_range({"start": "2026-06", "end": "2026-09"}) == "June–September 2026"
    assert month_range({"start": "2025-11", "end": "2026-02"}) == "November 2025–February 2026"


def test_the_download_is_a_private_attachment(client, monkeypatch):
    async def fake_build(_session: Any, _batch: str, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["include_skill_groups"]
        if kwargs["role"] == "cybersecurity":
            raise ValueError("Extraction batch not found")
        report = _report(target_role=kwargs["target_role"])
        report["skill_coverage"] = group_skill_coverage(
            ((item["skill_id"], item["known"]) for item in report["top_skills"]),
            {"skill:python": "Languages", "skill:sql": "Databases",
             "skill:docker": "Cloud and systems"},
        )
        return report

    async def fake_nearest(*_: Any) -> dict[str, Any]:
        return {"targets": []}

    async def fake_learning(_session, _batch, skill, **kwargs):
        assert kwargs["role"] == "data_ai"
        return {"state": "available", "matching_postings": 120, "items": [{
            "title": {"skill:sql": "Query data with SQL",
                      "skill:docker": "Package containers with Docker"}[skill],
            "practice": "Package a sample service.",
            "postings": 7,
            "examples": [{
                "title": "Synthetic developer", "excerpt": "Build containers using Docker.",
                "source_url": "https://example.org/job?a=1&b=2",
            }],
        }]}

    async def fake_session() -> Any:
        yield FakeSession({})

    monkeypatch.setattr(market, "build_gap", fake_build)
    monkeypatch.setattr(market, "nearest_targets", fake_nearest)
    monkeypatch.setattr(market, "learning_task_report", fake_learning)
    monkeypatch.setattr(market.settings, "clerk_authorized_parties",
                        ["https://skills.example", "https://preview.example"])
    app.dependency_overrides[get_session] = fake_session
    try:
        response = client.get("/api/v1/market/batches/b1/gap.pdf?role=data_ai",
                              headers={"Referer": "https://preview.example/gap"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["content-disposition"] == (
            'attachment; filename="skills-gap-data-ai-abc123def4567890.pdf"')
        assert response.content.startswith(b"%PDF-")
        pages = PdfReader(io.BytesIO(response.content)).pages
        summary = " ".join(pages[0].extract_text().split())
        assert "Skill overlap by group" in summary
        assert "Programming 1 of 1" in summary
        assert "Data 0 of 1" in summary
        assert "Networks & security No comparable skills" in summary
        assert "Start here" in summary
        assert "Query data with SQL" in summary
        assert "7 of 120 postings" in summary
        assert "Package containers with Docker" not in summary
        assert {"https://example.org/job?a=1&b=2",
                "https://preview.example/gap?role=data_ai&kind=all&country=&target_role="} <= (
            _links(pages[0]))
        details = " ".join(page.extract_text() for page in pages[1:])
        assert "What to learn next" in details
        assert "Package containers with Docker" in details
        assert "Method and sources" in details
        role = client.get("/api/v1/market/batches/b1/gap.pdf?role=data_ai"
                          "&target_role=data_engineer",
                          headers={"Referer": "https://preview.example.attacker.example/gap"})
        assert "skills-gap-data-engineer-" in role.headers["content-disposition"]
        summary_page = PdfReader(io.BytesIO(role.content)).pages[0]
        assert ("https://skills.example/gap?role=data_ai&kind=all&country="
                "&target_role=data_engineer") in _links(summary_page)
        assert client.get("/api/v1/market/batches/b1/gap.pdf").status_code == 422
        assert client.get(
            "/api/v1/market/batches/b1/gap.pdf?role=cybersecurity").status_code == 404
    finally:
        app.dependency_overrides.pop(get_session, None)
