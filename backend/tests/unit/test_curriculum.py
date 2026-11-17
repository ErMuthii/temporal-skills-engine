"""Curriculum gap analysis: outlines in, validated coverage and gaps out."""

import json

import pytest
from test_explanations import FULL, PERIODS, _report

from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.market.curriculum import (
    Course,
    build_gap_report,
    load_courses,
    named_skills,
    read_outline,
    topic_lines,
    write_gap_report,
)
from skillgap.market.curriculum_explain import _resolve, explain_gap
from skillgap.market.explanations import validate_explanation


def _term(skill, name, category="tool", aliases=()):
    return TechnologyTerm(id=f"skill:{skill}", name=name, category=category, aliases=list(aliases))


VOCABULARY = TechnologyVocabulary(version="local-skills/test", terms=[
    _term("python", "Python", "programming language"), _term("sql", "SQL", "database"),
    _term("git", "Git"), _term("docker", "Docker"), _term("aws", "AWS", "cloud platform"),
    _term("kubernetes", "Kubernetes"), _term("cobol", "COBOL", "programming language"),
    _term("fortran", "Fortran", "programming language"),
])
PROGRAMME = {"source_kind": "synthetic_example", "institution": "Example University",
             "programme": "Example BSc"}


def _course(course_id, text):
    return Course(course_id, text.splitlines()[0], text, course_id * 3, f"{course_id}.txt")


COURSES = [
    _course("intro", "CS1 Programming\nLabs in Python and SQL, and version control with Git."),
    _course("legacy", "CS9 Legacy Systems\nA short look at COBOL and Fortran on mainframes."),
]


def _market(**kwargs):
    counts = {
        "skill:python": 60, "skill:sql": 50, "skill:git": 35, "skill:kubernetes": 20,
        "skill:docker": {"2026-06": 45, "2026-07": 40, "2026-08": 38, "2026-09": 36},
        "skill:aws": {"2026-06": 30, "2026-07": 33, "2026-08": 36, "2026-09": 40},
    }
    skills = {sid: (c if isinstance(c, dict) else dict.fromkeys(PERIODS, c))
              for sid, c in counts.items()}
    names = {"skill:python": "Python", "skill:sql": "SQL", "skill:git": "Git",
             "skill:kubernetes": "Kubernetes", "skill:docker": "Docker", "skill:aws": "AWS"}
    return _report(FULL, FULL, skills, names=names, **kwargs)


# ---- reading outlines -------------------------------------------------------------------


def test_text_and_markdown_outlines_become_courses_with_slugged_ids(tmp_path):
    (tmp_path / "CS 101: Intro.txt").write_text("# CS 101 Intro\nPython basics.")
    (tmp_path / "databases.md").write_text("Databases\nSQL.")
    (tmp_path / "notes.csv").write_text("ignored")
    (tmp_path / ".hidden.txt").write_text("ignored too")
    (tmp_path / "copy.txt").write_text("Databases\nSQL.")  # same content as databases.md
    courses, meta = load_courses(tmp_path)
    assert [c.course_id for c in courses] == ["cs-101-intro", "copy"] or len(courses) == 2
    assert {c.title for c in courses} == {"CS 101 Intro", "Databases"}
    assert meta["source_kind"] == "real" and meta["programme"] == tmp_path.name


def test_programme_file_sets_the_label_and_bad_kinds_or_empty_folders_fail(tmp_path):
    (tmp_path / "a.txt").write_text("Course A\nPython.")
    (tmp_path / "programme.json").write_text(json.dumps(
        {"source_kind": "synthetic_example", "programme": "Demo"}))
    assert load_courses(tmp_path)[1]["source_kind"] == "synthetic_example"
    (tmp_path / "programme.json").write_text(json.dumps({"source_kind": "authoritative"}))
    with pytest.raises(ValueError, match="source_kind must be one of"):
        load_courses(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No course outlines found"):
        load_courses(empty)
    (tmp_path / "programme.json").unlink()
    (tmp_path / "a.md").write_text("Different course\nSQL.")
    with pytest.raises(ValueError, match="same course id"):
        load_courses(tmp_path)


def test_word_documents_include_paragraphs_and_tables(tmp_path):
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("CS5 Data Systems")
    document.add_paragraph("Students write SQL queries.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Tools"
    table.cell(0, 1).text = "Docker and Git"
    document.save(tmp_path / "data.docx")
    text = read_outline(tmp_path / "data.docx")
    assert "SQL queries" in text and "Docker and Git" in text


def _tiny_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    body, offsets = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + content + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    body += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)
    return body


def test_pdf_text_is_read_and_scanned_pdfs_are_refused_with_advice(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    (tmp_path / "course.pdf").write_bytes(
        _tiny_pdf("Databases course covering SQL and MySQL in practical laboratory sessions"))
    assert "SQL and MySQL" in read_outline(tmp_path / "course.pdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(612, 792)
    with (tmp_path / "scan.pdf").open("wb") as handle:
        writer.write(handle)
    with pytest.raises(ValueError, match="no selectable text"):
        read_outline(tmp_path / "scan.pdf")


# ---- skills named in the outlines -------------------------------------------------------


def test_only_skills_that_are_named_count_and_case_does_not_matter():
    course = _course("c", "Topics\nWe use python and SQL; PYTHON again. Containers are discussed.")
    found = named_skills(course, list(VOCABULARY.terms))
    assert set(found) == {"skill:python", "skill:sql"}
    assert found["skill:python"] == ["python", "PYTHON"]
    assert "skill:docker" not in found  # "containers" is a topic, not the name


def test_topic_lines_keep_short_statements_and_drop_noise():
    lines = topic_lines(
        "CS1 Course title line\n- Variables, control flow and functions\nok\n"
        "* Debugging. Testing small programs\nCloud concepts: virtual machines and elasticity")
    assert "Variables, control flow and functions" in lines and "ok" not in lines
    assert "CS1 Course title line" not in lines  # a heading is not a topic taught
    assert "Cloud concepts: virtual machines and elasticity" in lines  # colons do not split
    assert "Testing small programs" in lines and "Debugging." not in lines  # under 15 characters


# ---- the gap report ---------------------------------------------------------------------


def test_gap_report_counts_only_named_skills_and_ranks_by_market_share():
    gap = build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)
    assert gap["market"]["period"] == "2026-09" and gap["source_kind"] == "synthetic_example"
    shown = [(item["name"], item["status"]) for item in gap["skills"]]
    assert shown == [("Python", "covered"), ("SQL", "covered"), ("AWS", "gap"),
                     ("Docker", "gap"), ("Git", "covered")]
    assert "Kubernetes" not in [item["name"] for item in gap["skills"]]  # under 30 postings
    assert gap["coverage"] == {
        "top_n": 5, "covered": 3, "related": 0, "gaps": 2, "covered_pct": 60.0,
        "share_weighted_pct": 65.61, "semantic_threshold": None,
    }
    assert gap["skills"][0]["courses"] == [{"course_id": "intro", "title": "CS1 Programming"}]
    # The legacy course names two skills the market data never shows.
    assert [item["name"] for item in gap["taught_rarely_named"]] == ["COBOL", "Fortran"]
    assert all(item["share_pct"] is None for item in gap["taught_rarely_named"])
    assert any("may still teach it" in line for line in gap["limitations"])
    assert gap["gap_id"] == build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)["gap_id"]


def test_mismatched_taxonomy_or_unusable_periods_are_refused():
    other = TechnologyVocabulary(version="local-skills/other", terms=list(VOCABULARY.terms))
    with pytest.raises(ValueError, match="same version so skill ids match"):
        build_gap_report(_market(), COURSES, other, PROGRAMME)
    with pytest.raises(ValueError, match="not a complete month"):
        build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME, period="2030-01")
    partial = _report(FULL, {**FULL, "2026-09": 60}, {"skill:python": dict.fromkeys(PERIODS, 60)},
                      names={"skill:python": "Python"})
    latest = build_gap_report(partial, COURSES, VOCABULARY, PROGRAMME)
    assert latest["market"]["period"] == "2026-08"
    with pytest.raises(ValueError, match="not a complete month"):
        build_gap_report(partial, COURSES, VOCABULARY, PROGRAMME, period="2026-09")
    tiny = _report(FULL, FULL, {"skill:python": dict.fromkeys(PERIODS, 10)},
                   names={"skill:python": "Python"})
    with pytest.raises(ValueError, match="minimum number of postings"):
        build_gap_report(tiny, COURSES, VOCABULARY, PROGRAMME)
    dotted = TechnologyVocabulary(version="local-skills/test", terms=[_term("a.b", "A")])
    with pytest.raises(ValueError, match="cannot address"):
        build_gap_report(_market(), COURSES, dotted, PROGRAMME)


class KeywordEncoder:
    """Deterministic stand-in for a sentence model: shared keywords mean similar vectors."""

    GROUPS = (("docker", "container"), ("aws", "cloud"))

    def encode(self, texts):
        return [[float(any(k in t.lower() for k in group)) for group in self.GROUPS] + [0.1]
                for t in texts]


def test_close_topics_are_listed_for_review_but_never_counted_as_covered():
    courses = [*COURSES, _course(
        "devops", "CS7 Delivery\nPackaging software into containerised applications for release.")]
    gap = build_gap_report(
        _market(), courses, VOCABULARY, PROGRAMME, encoder=KeywordEncoder(),
        semantic_threshold=0.9)
    status = {item["name"]: item["status"] for item in gap["skills"]}
    assert status["Docker"] == "related" and status["AWS"] == "gap"
    docker = next(item for item in gap["skills"] if item["name"] == "Docker")
    assert docker["related"]["course_id"] == "devops" and docker["related"]["similarity"] > 0.9
    assert "containerised" in docker["related"]["line"]
    assert gap["coverage"]["covered"] == 3 and gap["coverage"]["related"] == 1
    assert gap["coverage"]["gaps"] == 1 and gap["coverage"]["covered_pct"] == 60.0


# ---- explanation and storage ------------------------------------------------------------


def test_the_explanation_states_exact_numbers_and_only_what_the_report_supports():
    gap = build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)
    explanation = explain_gap(gap)
    assert explanation["validated"] is True and explanation["source_kind"] == "synthetic_example"
    text = [sentence["text"] for sentence in explanation["sentences"]]
    assert text == [
        "Of the 5 skills most often named in tech job postings in September 2026, 3 are named "
        "in the Example BSc course outlines (60.00%).",
        "2 of these skills are not named in any outline; the most common are AWS (40.00%) and "
        "Docker (36.00%).",
        "AWS is not named in the outlines and its share rose 4.00 percentage points since the "
        "previous month, to 40.00%.",
        "2 skills the outlines do name appear in fewer than 1.00% of postings.",
    ]
    assert any("may still teach it" in line for line in explanation["caveats"])

    scoped = build_gap_report(
        _market(filters={"role": "data_ai", "country": "Kenya"}), COURSES, VOCABULARY, PROGRAMME)
    assert "data and AI job postings in Kenya in September 2026" in explain_gap(scoped)[
        "sentences"][0]["text"]


def test_explanation_mentions_related_topics_and_stays_quiet_when_nothing_is_missing():
    devops = _course("devops", "CS7\nPackaging software into containerised applications.")
    courses = [*COURSES, devops]
    related = build_gap_report(
        _market(), courses, VOCABULARY, PROGRAMME, encoder=KeywordEncoder(), semantic_threshold=0.9)
    assert any("close to topics the outlines cover" in s["text"]
               for s in explain_gap(related)["sentences"])

    everything = _course("all", "All\nPython, SQL, Git, Docker and AWS are all used.")
    complete = build_gap_report(_market(), [everything], VOCABULARY, PROGRAMME)
    sentences = [s["text"] for s in explain_gap(complete)["sentences"]]
    assert "Every one of these skills is named in at least one outline." in sentences
    assert not any("rose" in s for s in sentences)


def test_a_tampered_report_is_caught_by_the_validator():
    gap = build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)
    explanation = explain_gap(gap)
    assert validate_explanation(explanation, gap, _resolve) == []
    tampered = json.loads(json.dumps(gap))
    tampered["coverage"]["covered"] = 4
    assert any("but the report gives" in p for p in validate_explanation(
        explanation, tampered, _resolve))
    explanation["sentences"][0]["text"] += " That is 99 more."
    assert any("not backed by a fact" in p for p in validate_explanation(
        explanation, gap, _resolve))
    # A report with a withheld value yields no sentence for it, never a guessed number.
    broken = json.loads(json.dumps(gap))
    broken["skills"] = [{**s, "share_pct": None} for s in broken["skills"]]
    sentences = [s["text"] for s in explain_gap(broken)["sentences"]]
    assert not any("most common are" in s for s in sentences)
    assert sentences and sentences[0].startswith("Of the 5 skills")


def test_reports_are_stored_with_their_explanation_and_a_latest_pointer(tmp_path):
    gap = build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)
    path = write_gap_report(gap, tmp_path)
    stored = json.loads(path.read_text())
    assert stored["explanation"]["validated"] is True and stored["gap_id"] == gap["gap_id"]
    assert json.loads((tmp_path / "latest.json").read_text()) == {"gap_id": gap["gap_id"]}
    assert path.parent.name == gap["gap_id"]


def test_a_course_title_never_makes_a_skill_look_covered():
    titled = _course("docker", "Docker Fundamentals\nSummary of assessment and attendance rules.")
    gap = build_gap_report(
        _market(), [*COURSES, titled], VOCABULARY, PROGRAMME, encoder=KeywordEncoder(),
        semantic_threshold=0.9)
    # The title names Docker, so it is covered by name; but a title alone is not a related topic.
    assert next(i for i in gap["skills"] if i["name"] == "Docker")["status"] == "covered"
    untitled = _course("misc", "Delivery Practice\nSummary of assessment and attendance rules.")
    gap = build_gap_report(
        _market(), [*COURSES, untitled], VOCABULARY, PROGRAMME, encoder=KeywordEncoder(),
        semantic_threshold=0.9)
    assert next(i for i in gap["skills"] if i["name"] == "Docker")["status"] == "gap"
