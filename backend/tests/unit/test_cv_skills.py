"""CV skills are proposed from synthetic CVs with the batch's exact vocabulary; nothing is kept."""

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from test_curriculum import _tiny_pdf

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.api.main import app
from skillgap.database.models import MarketBatch, SkillVocabulary, UserPreference
from skillgap.database.session import get_session
from skillgap.extraction.cv import detect_skills
from skillgap.market import vocabulary_store
from skillgap.market.vocabulary_store import (
    VocabularyUnavailable,
    batch_vocabulary,
    vocabulary_digest,
)
from skillgap.preprocessing.cv import repair_layout, section_at, split_sections
from skillgap.preprocessing.documents import UnreadableDocument, document_text
from skillgap.services import cv_skills

VOCABULARY = TechnologyVocabulary.model_validate({
    "version": "synthetic/v1",
    "terms": [
        {"id": "skill:python", "name": "Python", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:aws", "name": "AWS", "category": "Cloud", "kind": "tool",
         "aliases": ["Amazon Web Services"]},
        {"id": "skill:aws-lambda", "name": "AWS Lambda", "category": "Cloud", "kind": "tool",
         "aliases": []},
        {"id": "skill:kubernetes", "name": "Kubernetes", "category": "Cloud", "kind": "tool",
         "aliases": ["K8s"]},
        {"id": "skill:rust", "name": "Rust", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:helm", "name": "Helm", "category": "Cloud", "kind": "tool",
         "aliases": [], "match_case": True},
    ],
})

CV = """Jane Example
Nairobi

Profile
Final-year student who enjoys backend work.

TECHNICAL SKILLS
Python • AWS Lambda • Kuber-
netes, Helm

Experience
Intern, Example Ltd: wrote Python scripts on Amazon Web Services.

Interests
Learning Rust; I take the helm of the sailing club.
"""


# ---- layout repair and sections ------------------------------------------------------------


def test_layout_repair_rejoins_split_words_and_drops_glyphs_without_merging_lines():
    repaired = repair_layout("Kuber-\nnetes\nﬁle • Docker and front-\nEnd")
    assert "Kubernetes" in repaired and "file   Docker and" in repaired
    # An uppercase continuation is a new word, not a split one.
    assert "front-\nEnd" in repaired


def test_sections_follow_headings_including_inline_and_uppercase_ones():
    text = repair_layout(CV)
    sections = split_sections(text)
    assert [section.name for section in sections] == [
        "other", "summary", "skills", "experience", "interests"]
    assert section_at(sections, text.index("Jane")) == "other"
    assert section_at(sections, text.index("Rust")) == "interests"
    inline = split_sections("Skills: Python, SQL\nEducation\nBSc")
    assert [section.name for section in inline] == ["skills", "education"]
    # A sentence that starts with a heading word is not a heading.
    assert [s.name for s in split_sections("Experience with Docker is useful")] == ["other"]


# ---- detection ---------------------------------------------------------------------------


def test_skills_are_matched_exactly_with_sections_and_suggestions():
    result = detect_skills(CV, VOCABULARY, known_ids=["skill:python"])
    found = {row["skill_id"]: row for row in result["detections"]}
    assert set(found) == {
        "skill:python", "skill:aws-lambda", "skill:kubernetes", "skill:helm", "skill:aws",
        "skill:rust"}
    # The longest match wins: "AWS Lambda" does not also count as AWS.
    assert found["skill:aws"]["mentions"][0]["surface"] == "Amazon Web Services"
    assert found["skill:aws-lambda"]["sections"] == ["skills"]
    # A word split across lines by the PDF layout is still found.
    assert found["skill:kubernetes"]["mentions"][0]["surface"] == "Kubernetes"
    # Case rules carry over: "the helm" is not Helm, so Helm is found once.
    assert found["skill:helm"]["mention_count"] == 1
    assert found["skill:python"]["sections"] == ["experience", "skills"]
    assert found["skill:python"]["already_known"] is True
    # Interests only: shown, but not ticked by default.
    assert found["skill:rust"]["suggested"] is False
    assert all(row["suggested"] for key, row in found.items() if key != "skill:rust")
    assert result["sections_found"] == ["experience", "interests", "skills", "summary"]
    assert result["taxonomy_version"] == "synthetic/v1"


def test_mentions_are_capped_and_text_limits_are_enforced():
    result = detect_skills("Python " * 10, VOCABULARY, [])
    row = result["detections"][0]
    assert row["mention_count"] == 10 and len(row["mentions"]) == 3
    with pytest.raises(ValueError, match="limited"):
        detect_skills("x" * 50_001, VOCABULARY, [])
    with pytest.raises(ValueError, match="No text"):
        detect_skills(" \n ", VOCABULARY, [])


def test_cv_filters_market_noise_and_distinguishes_use_from_exposure():
    observed = [
        ("account", "account", "skill"), ("com", "COM", "tool"),
        ("skills", "technical skills", "skill"), ("make", "Make", "tool"),
        ("fortigate", "FortiGate", "tool"), ("supabase", "Supabase", "framework"),
    ]
    vocabulary = TechnologyVocabulary.model_validate({
        "version": "synthetic/market",
        "terms": [
            *VOCABULARY.model_dump()["terms"],
            *[
                {"id": f"llm-{key}", "name": name, "category": "LLM observed",
                 "kind": kind, "aliases": ["GNU Make"] if key == "make" else []}
                for key, name, kind in observed
            ],
            {"id": "skill:github", "name": "GitHub", "category": "Tools",
             "kind": "tool", "aliases": []},
        ],
    })
    cv = """Jane Example | jane@example.com | github.com/example
Education
Coursework: Rust
TECHNICAL SKILLS: Python, Supabase
EXPERIENCE & LEADERSHIP
Helped students make decisions on a project.
Supported an account migration and used Python.
Gained hands-on exposure to FortiGate.
Built a service with GNU Make.
"""
    result = detect_skills(cv, vocabulary, [])
    found = {row["skill_id"]: row for row in result["detections"]}
    assert set(found) == {
        "skill:python", "skill:rust", "llm-make", "llm-fortigate", "llm-supabase",
    }
    assert found["llm-make"]["mention_count"] == 1
    assert found["llm-fortigate"]["sections"] == ["experience"]
    assert not found["llm-fortigate"]["suggested"]
    assert not found["skill:rust"]["suggested"]
    assert found["llm-supabase"]["suggested"]
    assert found["skill:python"]["suggested"]
    assert all("example.com" not in m["excerpt"] for row in found.values() for m in row["mentions"])


# ---- documents ---------------------------------------------------------------------------


def test_documents_are_identified_by_content_not_name():
    assert "Python" in document_text(b"Skills: Python")
    assert "SQL and MySQL" in document_text(
        _tiny_pdf("Databases course covering SQL and MySQL in practical laboratory sessions"))
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("Skills")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "Kubernetes"
    buffer = io.BytesIO()
    document.save(buffer)
    assert "Kubernetes" in document_text(buffer.getvalue())


def test_unreadable_documents_are_refused_with_a_reason():
    with pytest.raises(UnreadableDocument, match="PDF, Word"):
        document_text(b"\x89PNG\r\n\x1a\n\x00\x00")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("notes.txt", "Python")
    with pytest.raises(UnreadableDocument, match="docx"):
        document_text(archive.getvalue())
    pdf = _tiny_pdf("Python and SQL used daily in a long enough sentence for the reader")
    with pytest.raises(UnreadableDocument, match="limited to 0 pages"):
        document_text(pdf, max_pages=0)
    with pytest.raises(UnreadableDocument, match="could not be read"):
        document_text(b"%PDF-1.4 truncated")


# ---- the batch's exact vocabulary ----------------------------------------------------------


class FakeSession:
    def __init__(self, rows: dict[tuple[type, str], Any]) -> None:
        self.rows = rows

    async def get(self, model: type, key: str) -> Any:
        return self.rows.get((model, key))

    async def scalars(self, statement: Any) -> list[str]:
        # The preference endpoint validates the selected IDs against the skill table.
        params = statement.compile().params
        wanted = set(next(iter(params.values())))
        return [term.id for term in VOCABULARY.terms if term.id in wanted]

    async def commit(self) -> None:
        pass


def _batch(digest: str) -> MarketBatch:
    return MarketBatch(batch_id="b1", config={
        "taxonomy_version": VOCABULARY.version, "taxonomy_sha256": digest})


def _stored(document: dict[str, Any] | None = None) -> SkillVocabulary:
    return SkillVocabulary(
        taxonomy_version=VOCABULARY.version, taxonomy_sha256=vocabulary_digest(VOCABULARY),
        document=document or VOCABULARY.model_dump(mode="json"))


async def test_the_stored_vocabulary_must_match_the_batch_hash():
    digest = vocabulary_digest(VOCABULARY)
    ok = FakeSession({(MarketBatch, "b1"): _batch(digest),
                      (SkillVocabulary, VOCABULARY.version): _stored()})
    assert await batch_vocabulary(ok, "b1") == VOCABULARY
    missing = FakeSession({(MarketBatch, "b1"): _batch(digest)})
    with pytest.raises(VocabularyUnavailable, match="make vocab-register"):
        await batch_vocabulary(missing, "b1")
    other = FakeSession({(MarketBatch, "b1"): _batch("0" * 64),
                         (SkillVocabulary, VOCABULARY.version): _stored()})
    with pytest.raises(VocabularyUnavailable, match="does not match"):
        await batch_vocabulary(other, "b1")
    edited = VOCABULARY.model_dump(mode="json")
    edited["terms"][-1]["match_case"] = False
    tampered = FakeSession({(MarketBatch, "b1"): _batch(digest),
                            (SkillVocabulary, VOCABULARY.version): _stored(edited)})
    with pytest.raises(VocabularyUnavailable, match="does not match"):
        await batch_vocabulary(tampered, "b1")
    with pytest.raises(ValueError, match="not found"):
        await batch_vocabulary(FakeSession({}), "b1")


# ---- the endpoint --------------------------------------------------------------------------


@pytest.fixture
def cv_client(client, monkeypatch):
    session = FakeSession({(UserPreference, "synthetic-user"): UserPreference(
        clerk_user_id="synthetic-user", known_skill_ids=["skill:python"])})

    async def vocabulary(_session: Any, batch_id: str) -> TechnologyVocabulary:
        if batch_id == "unregistered":
            raise VocabularyUnavailable("Register it with make vocab-register")
        return VOCABULARY

    async def fake_session() -> Any:
        yield session

    monkeypatch.setattr(cv_skills, "batch_vocabulary", vocabulary)
    app.dependency_overrides[get_session] = fake_session
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_a_cv_upload_returns_proposals_and_is_never_cached(cv_client):
    response = cv_client.post("/api/v1/market/batches/b1/cv-skills", content=CV.encode())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["batch_id"] == "b1"
    assert body["selection_limit"] == 99
    python = next(row for row in body["detections"] if row["skill_id"] == "skill:python")
    assert python["already_known"] is True


def test_cv_proposals_use_the_same_ids_as_saved_profile_skills(cv_client):
    url = "/api/v1/market/batches/b1/cv-skills"
    uploaded = cv_client.post(url, content=CV.encode())
    assert uploaded.status_code == 200
    saved_ids = ["skill:python", *[
        row["skill_id"] for row in uploaded.json()["detections"]
        if row["suggested"] and not row["already_known"]
    ]]
    assert "skill:kubernetes" in saved_ids
    assert "skill:rust" not in saved_ids
    saved = cv_client.put("/api/v1/account/preferences", json={"known_skill_ids": saved_ids})
    assert saved.status_code == 200
    assert saved.json()["known_skill_ids"] == saved_ids
    again = cv_client.post(url, content=CV.encode()).json()
    assert all(row["already_known"] for row in again["detections"] if row["suggested"])


def test_cv_upload_errors_are_specific(cv_client, monkeypatch):
    path = "/api/v1/market/batches/{}/cv-skills"
    assert cv_client.post(path.format("b1"), content=b"").status_code == 422
    assert cv_client.post(path.format("b1"), content=b"\x00\x01binary").status_code == 415
    assert cv_client.post(path.format("unregistered"), content=CV.encode()).status_code == 409
    monkeypatch.setattr(cv_skills, "MAX_CV_BYTES", 10)
    monkeypatch.setattr("skillgap.api.routes.market.MAX_CV_BYTES", 10)
    assert cv_client.post(path.format("b1"), content=CV.encode()).status_code == 413


async def test_registering_twice_with_different_contents_is_refused():
    class Recorder(FakeSession):
        def add(self, row: Any) -> None:
            self.rows[(type(row), row.taxonomy_version)] = row

        async def flush(self) -> None:
            return None

    session = Recorder({})
    await vocabulary_store.register_vocabulary(session, VOCABULARY)
    await vocabulary_store.register_vocabulary(session, VOCABULARY)
    changed = VOCABULARY.model_copy(update={"terms": VOCABULARY.terms[:2]})
    with pytest.raises(ValueError, match="different contents"):
        await vocabulary_store.register_vocabulary(session, changed)


# ---- the CV model --------------------------------------------------------------------------


def _spans(text: str, *surfaces: str, score: float = 0.9) -> list[dict[str, Any]]:
    """Fake model spans: the first occurrence of each surface in the prepared text."""
    rows = []
    for surface in surfaces:
        start = text.index(surface)
        rows.append({"start": start, "end": start + len(surface), "score": score})
    return rows


MODEL_CV = """Skills
Python, Kubernetes clusters, Dagster, Great Expectations, Helm charts, helm

Experience
Ran Dagster jobs; strong communication.
"""


def test_model_spans_confirm_add_and_list_untracked_names():
    from skillgap.extraction.cv import prepare_cv_text

    text = prepare_cv_text(MODEL_CV)
    spans = _spans(text, "Python", "Kubernetes clusters", "Dagster", "Great Expectations",
                   "communication")
    spans.append({**_spans(text, "Dagster", score=0.6)[0]})  # a weaker duplicate
    result = detect_skills(MODEL_CV, VOCABULARY, [], model_spans=spans)
    found = {row["skill_id"]: row["found_by"] for row in result["detections"]}
    # Python: both agree. Kubernetes: the dictionary found it inside the longer span.
    assert found["skill:python"] == ["dictionary", "model"]
    assert found["skill:kubernetes"] == ["dictionary", "model"]
    # Helm is case-sensitive: "Helm charts" matches, the lowercase "helm" does not.
    assert found["skill:helm"] == ["dictionary"]
    untracked = [row["name"] for row in result["untracked"]]
    assert untracked == ["Dagster", "Great Expectations"]  # one Dagster; generic words dropped
    assert result["untracked"][0]["score"] == 0.9
    assert "never added to your profile" in result["method"]


def test_model_spans_map_plural_and_versioned_forms_to_the_vocabulary():
    cv = "Skills\nPythons? no. Python3 scripting and Kubernetes 1.29 in production.\n"
    from skillgap.extraction.cv import prepare_cv_text

    text = prepare_cv_text(cv)
    vocabulary = TechnologyVocabulary.model_validate({
        "version": "synthetic/v2",
        "terms": [{"id": "skill:terraform", "name": "Terraform", "category": "Cloud",
                   "kind": "tool", "aliases": []}],
    })
    spans = _spans(text, "Kubernetes 1.29")
    plural_cv = "Skills\nWrote Terraforms for staging.\n"
    plural_text = prepare_cv_text(plural_cv)
    result = detect_skills(plural_cv, vocabulary, [],
                           model_spans=_spans(plural_text, "Terraforms"))
    terraform = result["detections"][0]
    assert terraform["skill_id"] == "skill:terraform" and terraform["found_by"] == ["model"]
    versioned = detect_skills(cv, VOCABULARY, [], model_spans=spans)
    assert {row["skill_id"]: row["found_by"] for row in versioned["detections"]}[
        "skill:kubernetes"] == ["dictionary", "model"]


def test_without_the_model_the_result_says_so_and_lists_nothing_untracked():
    result = detect_skills(CV, VOCABULARY, [])
    assert result["untracked"] == []
    assert all(row["found_by"] == ["dictionary"] for row in result["detections"])
    assert "skill model" not in result["method"]


@pytest.mark.parametrize("state", ["disabled", "loading", "failed", "timeout"])
def test_a_cv_upload_falls_back_to_the_dictionary_when_the_model_is_unavailable(
    cv_client, monkeypatch, state
):
    from skillgap.services.cv_model import cv_model

    async def unavailable(_text: str, _timeout: float) -> tuple[None, str]:
        return None, state

    monkeypatch.setattr(cv_model, "spans", unavailable)
    body = cv_client.post("/api/v1/market/batches/b1/cv-skills", content=CV.encode()).json()
    assert body["model"]["state"] == state and body["model"]["spans"] is None
    assert any(row["skill_id"] == "skill:python" for row in body["detections"])


def test_a_cv_upload_uses_the_model_when_it_is_ready(cv_client, monkeypatch):
    from skillgap.services.cv_model import cv_model

    async def ready(text: str, _timeout: float) -> tuple[list[dict[str, Any]], str]:
        return _spans(text, "Python"), "ready"

    monkeypatch.setattr(cv_model, "spans", ready)
    body = cv_client.post("/api/v1/market/batches/b1/cv-skills", content=CV.encode()).json()
    assert body["model"]["state"] == "ready" and body["model"]["spans"] == 1
    python = next(row for row in body["detections"] if row["skill_id"] == "skill:python")
    assert python["found_by"] == ["dictionary", "model"]


async def test_the_model_service_reports_missing_states_without_running():
    from skillgap.services.cv_model import CvModel

    disabled = CvModel(None, 0.5)
    assert disabled.status()["state"] == "disabled"
    assert await disabled.spans("Python", 1.0) == (None, "disabled")
    loading = CvModel(Path("missing-model"), 0.5)
    assert await loading.spans("Python", 1.0) == (None, "loading")
    loading._load()  # a missing folder fails cleanly instead of raising
    assert loading.state == "failed"


def test_the_cv_evaluation_scores_dictionary_and_model_separately(tmp_path):
    from skillgap.market.cv_eval import evaluate, load_labels

    (tmp_path / "cv-01.txt").write_text(MODEL_CV)
    (tmp_path / "labels.jsonl").write_text(json.dumps({
        "file": "cv-01.txt", "skills": ["skill:python", "skill:kubernetes", "skill:helm",
                                         "skill:rust"],
        "untracked": ["Dagster", "Airflow"],
    }) + "\n")
    labels = load_labels(tmp_path)
    from skillgap.extraction.cv import prepare_cv_text

    result = evaluate(
        [(labels[0], MODEL_CV)], VOCABULARY,
        lambda text: _spans(prepare_cv_text(MODEL_CV), "Dagster", "Great Expectations"),
        coordination=False,
    )
    assert result["dictionary"]["tp"] == 3 and result["dictionary"]["fn"] == 1  # Rust absent
    assert result["with_model"]["tp"] == 3
    # Dagster listed and labelled; Great Expectations listed but not labelled; Airflow missed.
    assert (result["untracked_names"]["tp"], result["untracked_names"]["fp"],
            result["untracked_names"]["fn"]) == (1, 1, 1)
    assert result["per_cv"][0]["dictionary"]["missed"] == ["skill:rust"]


def test_cv_labels_must_point_at_files(tmp_path):
    from skillgap.market.cv_eval import load_labels

    (tmp_path / "labels.jsonl").write_text('{"file": "missing.pdf", "skills": []}\n')
    with pytest.raises(ValueError, match="missing.pdf is missing"):
        load_labels(tmp_path)
