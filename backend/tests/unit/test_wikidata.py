"""Wikidata linking and relations on synthetic SPARQL responses; the network is never used."""

import json
import re

import pytest

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.taxonomy import wikidata
from skillgap.taxonomy.cli import link, sample

E = wikidata.ENTITY
CONFIG = {
    "kind_roots": {
        "language": ["Q629206"],
        "framework": ["Q7397"],
        "tool": ["Q7397"],
        "certification": ["Q374814"],
    },
    "deny_roots": ["Q5", "Q4167410", "Q17537576", "Q16521"],
    "class_map": [{"qid": "Q3932296", "skill_id": "skill:relational", "label": "RDBMS"}],
}
VOCABULARY = TechnologyVocabulary.model_validate({
    "version": "synthetic/wikidata",
    "terms": [
        {"id": "skill:python", "name": "Python", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:postgresql", "name": "PostgreSQL", "category": "Databases", "kind": "tool",
         "aliases": ["Postgres"]},
        {"id": "skill:mysql", "name": "MySQL", "category": "Databases", "kind": "tool",
         "aliases": []},
        {"id": "skill:relational", "name": "Relational databases", "category": "Databases",
         "kind": "concept", "aliases": []},
        {"id": "skill:react", "name": "React", "category": "Web", "kind": "framework",
         "aliases": []},
        {"id": "skill:scrum", "name": "Scrum", "category": "Delivery", "kind": "methodology",
         "aliases": []},
        {"id": "skill:go", "name": "Go", "category": "Languages", "kind": "language",
         "aliases": []},
        {"id": "skill:nothing", "name": "Unheardof", "category": "Tools", "kind": "tool",
         "aliases": []},
    ],
})
# label -> [(qid, basis)]
LABELS = {
    "Python": [("Q28865", "label"), ("Q271218", "label")],
    "PostgreSQL": [("Q192490", "label")],
    "Postgres": [("Q192490", "alias")],
    "MySQL": [("Q850", "label")],
    "relational database": [("Q192588", "label")],
    "React": [("Q19399674", "label"), ("Q7300233", "label")],
    "Scrum": [("Q395820", "label"), ("Q30917550", "label"), ("Q1", "label")],
    "Go": [("Q37227", "label"), ("Q2", "label")],
}
ITEMS = {
    "Q28865": ("Python", "general-purpose programming language"),
    "Q271218": ("Python", "genus of reptiles"),
    "Q192490": ("PostgreSQL", "relational database management system"),
    "Q850": ("MySQL", "relational database management system"),
    "Q192588": ("relational database", "digital database based on the relational model"),
    "Q19399674": ("React", "JavaScript library for building user interfaces"),
    "Q7300233": ("React", "album by Erick Sermon"),
    "Q395820": ("Scrum", "Wikimedia disambiguation page"),
    "Q30917550": ("Scrum", "2015 film"),
    "Q1": ("Scrum", "agile framework for software development"),
    "Q37227": ("Go", "programming language from Google"),
    "Q2": ("Go", "programming language dialect"),
}
ROOTS = {
    "Q28865": ["Q629206"], "Q271218": ["Q16521"], "Q192490": ["Q7397"], "Q850": ["Q7397"],
    "Q19399674": ["Q7397"], "Q7300233": ["Q17537576"], "Q395820": ["Q4167410"],
    "Q30917550": ["Q17537576"], "Q37227": ["Q629206"], "Q2": ["Q629206"],
}
PATHS = {
    "Q192490": [("P31", "Q3932296", "relational database management system"),
                ("P279", "Q176165", "database management system")],
    "Q850": [("P31", "Q3932296", "relational database management system")],
    "Q19399674": [("P31", "Q783866", "JavaScript library")],
}
ALIASES = {"Q192490": ["Postgres", "pgsql"], "Q850": ["My SQL"]}


def fake_request(query: str) -> dict:
    items = set(re.findall(r"wd:(Q\d+)", query))
    rows = []
    if "VALUES ?label" in query:
        for label in re.findall(r'"((?:[^"\\]|\\.)*)"@en', query):
            for item, basis in LABELS.get(label, []):
                name, description = ITEMS[item]
                rows.append({"label": {"value": label}, "item": {"value": E + item},
                             "basis": {"value": basis}, "itemLabel": {"value": name},
                             "description": {"value": description}})
    elif "VALUES ?root" in query:
        for item in sorted(items & set(ROOTS)):
            for root in ROOTS[item]:
                if root in items:
                    rows.append({"item": {"value": E + item}, "root": {"value": E + root}})
    elif "?p1" in query:
        for item in sorted(items & set(PATHS)):
            row = {"item": {"value": E + item}}
            for hop, (prop, ancestor, label) in enumerate(PATHS[item], start=1):
                row[f"p{hop}"] = {"value": f"http://www.wikidata.org/prop/direct/{prop}"}
                row[f"a{hop}"] = {"value": E + ancestor}
                row[f"a{hop}Label"] = {"value": label}
            rows.append(row)
    else:
        for item in sorted(items & set(ALIASES)):
            rows += [{"item": {"value": E + item}, "alias": {"value": alias}}
                     for alias in ALIASES[item]]
    return {"results": {"bindings": rows}}


@pytest.fixture
def snapshot_dir(tmp_path):
    entries = wikidata.vocabulary_entries(VOCABULARY)
    return wikidata.fetch_snapshot(entries, tmp_path, config=CONFIG, request_fn=fake_request,
                                   sleep_fn=lambda _: None)


def test_name_variants_cover_case_and_plural():
    assert wikidata.name_variants("Relational databases") == [
        "Relational databases", "relational databases", "Relational database",
        "relational database",
    ]


def test_linking_is_typed_and_precision_first(snapshot_dir):
    snapshot = wikidata.load_snapshot(snapshot_dir)
    links = wikidata.link_entries(wikidata.vocabulary_entries(VOCABULARY), snapshot, CONFIG, {})
    assert links["skill:python"]["qid"] == "Q28865"
    assert links["skill:postgresql"]["qid"] == "Q192490"
    assert links["skill:relational"]["qid"] == "Q192588"
    assert links["skill:react"]["qid"] == "Q19399674"
    assert links["skill:scrum"]["qid"] == "Q1"
    assert links["skill:go"]["status"] == "ambiguous" and links["skill:go"]["qid"] is None
    assert links["skill:nothing"]["status"] == "no_match"
    assert links["skill:python"]["kind_hint"] == "language"


def test_overrides_replace_the_automatic_link(snapshot_dir):
    snapshot = wikidata.load_snapshot(snapshot_dir)
    links = wikidata.link_entries(wikidata.vocabulary_entries(VOCABULARY), snapshot, CONFIG,
                                  {"skill:go": "Q37227", "skill:react": None})
    assert links["skill:go"]["qid"] == "Q37227" and links["skill:go"]["status"] == "override"
    assert links["skill:react"]["qid"] is None


def test_relations_run_narrower_to_broader_through_the_class_map(snapshot_dir):
    snapshot = wikidata.load_snapshot(snapshot_dir)
    links = wikidata.link_entries(wikidata.vocabulary_entries(VOCABULARY), snapshot, CONFIG, {})
    edges = {(row["source"], row["target"]): row
             for row in wikidata.derive_relations(links, snapshot, CONFIG)}
    assert set(edges) == {("skill:postgresql", "skill:relational"),
                          ("skill:mysql", "skill:relational")}
    edge = edges[("skill:postgresql", "skill:relational")]
    assert edge["hops"] == 1 and edge["basis"] == "class map"
    assert edge["via"][0]["qid"] == "Q3932296"


def test_a_tampered_snapshot_is_refused(snapshot_dir):
    response = next((snapshot_dir / "labels").glob("*.json"))
    response.write_text(response.read_text().replace("PostgreSQL", "PostgreSQLX"))
    with pytest.raises(ValueError, match="changed or missing"):
        wikidata.load_snapshot(snapshot_dir)


def test_fetch_resumes_without_repeating_saved_queries(tmp_path):
    entries = wikidata.vocabulary_entries(VOCABULARY)
    calls = []

    def counting(query: str) -> dict:
        calls.append(query)
        return fake_request(query)

    wikidata.fetch_snapshot(entries, tmp_path, config=CONFIG, request_fn=counting,
                            sleep_fn=lambda _: None)
    first = len(calls)
    wikidata.fetch_snapshot(entries, tmp_path, config=CONFIG, request_fn=counting,
                            sleep_fn=lambda _: None)
    assert first > 0 and len(calls) == first


def test_link_command_writes_a_versioned_link_set_and_review_sample(snapshot_dir, tmp_path):
    config_path = tmp_path / "classes.json"
    config_path.write_text(json.dumps(CONFIG))
    folder = link(VOCABULARY, snapshot_dir, tmp_path / "links", config_path=config_path,
                  overrides_path=tmp_path / "missing.json")
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["relation_version"].startswith(wikidata.WIKIDATA_VERSION)
    assert manifest["counts"]["relations"] == 2
    suggestions = (folder / "alias_suggestions.jsonl").read_text().splitlines()
    assert any('"pgsql"' in row for row in suggestions)
    assert not any('"Postgres"' in row for row in suggestions)
    review = json.loads(sample(folder).read_text())
    assert len(review["edges"]) == 2 and review["ambiguous"]


def test_part_of_is_followed_only_as_the_first_step():
    snapshot = wikidata.Snapshot(
        snapshot_id="s", retrieved_at="2026-10-25", label_matches={}, items={}, roots={},
        edges={}, labels={},
        paths={
            # Selenium: instance of test automation framework, part of test automation,
            # part of test-driven development. The drift must not reach TDD.
            "Q_selenium": [[("P31", "Q_taf"), ("P361", "Q_ta"), ("P361", "Q_tdd")]],
            # SSIS: part of SQL Server (kept), which is an instance of RDBMS (class map not
            # reached through part of).
            "Q_ssis": [[("P361", "Q_mssql"), ("P31", "Q_rdbms")]],
            "Q_mysql": [[("P31", "Q_rdbms")]],
        },
    )
    links = {key: {"qid": qid, "status": "linked"} for key, qid in (
        ("skill:selenium", "Q_selenium"), ("skill:tdd", "Q_tdd"), ("skill:ssis", "Q_ssis"),
        ("skill:mssql", "Q_mssql"), ("skill:mysql", "Q_mysql"))}
    config = {**CONFIG, "class_map": [{"qid": "Q_rdbms", "skill_id": "skill:relational"}]}
    edges = {(row["source"], row["target"])
             for row in wikidata.derive_relations(links, snapshot, config)}
    assert edges == {("skill:ssis", "skill:mssql"), ("skill:mysql", "skill:relational")}
    blocked = {**config, "blocked_edges": [{"source": "skill:ssis", "target": "skill:mssql"}]}
    assert {(row["source"], row["target"])
            for row in wikidata.derive_relations(links, snapshot, blocked)} == {
        ("skill:mysql", "skill:relational")}
