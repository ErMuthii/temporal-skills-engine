"""Usage clusters: sentence cutting, masking, sampling and grouping, with a fake encoder."""

from typing import Any

import pytest

pytest.importorskip("sklearn")

from skillgap.api.routes import market  # noqa: E402
from skillgap.market.usage_clusters import (  # noqa: E402
    MASK,
    SentenceItem,
    alias_pattern,
    choose_k,
    cluster_skill,
    ctfidf_labels,
    mask,
    sample_items,
    sentence_bounds,
)


def _bounds(text: str, word: str) -> str:
    start = text.index(word)
    left, right = sentence_bounds(text, start, start + len(word))
    return text[left:right]


def test_sentences_end_at_bullets_and_full_stops_but_not_inside_names():
    posting = (
        "About us. We build tools.\n"
        "- Provision cloud infrastructure with Terraform and Ansible\n"
        "- Write services in Node.js and .NET, e.g. APIs. Then ship them."
    )
    assert _bounds(posting, "Terraform") == (
        "Provision cloud infrastructure with Terraform and Ansible"
    )
    assert _bounds(posting, "Node.js") == "Write services in Node.js and .NET, e.g. APIs."


def test_a_line_without_boundaries_falls_back_to_a_bounded_window():
    text = "word " * 200 + "Kubernetes " + "word " * 200
    left, right = sentence_bounds(text, 1000, 1010, max_chars=120)
    assert right - left <= 130 and left <= 1000 and right >= 1010


def test_every_name_of_the_skill_is_masked():
    pattern = alias_pattern(["Kubernetes", "K8s"])
    assert mask("Run K8s clusters; Kubernetes operators", pattern) == (
        f"Run {MASK} clusters; {MASK} operators"
    )


def _item(key: str, company: str, text: str, co: frozenset[str] = frozenset()) -> SentenceItem:
    return SentenceItem(key, company, 0, len(text), 0, 1, text[0], text, co)


def test_the_sample_is_deterministic_capped_per_employer_and_deduplicated():
    items = [_item(f"p{i}", "Acme" if i < 6 else f"Co{i}", f"sentence number {i} about it")
             for i in range(12)]
    items.append(_item("dup", "Other", "sentence number 7 about it"))
    first = sample_items(items, "skill:x", limit=10)
    again = sample_items(list(reversed(items)), "skill:x", limit=10)
    assert [row.posting_key for row in first] == [row.posting_key for row in again]
    assert sum(row.company == "Acme" for row in first) <= 3
    assert len({row.masked for row in first}) == len(first)


def test_two_separated_groups_are_found_and_noise_stays_one_group():
    import numpy

    rng = numpy.random.default_rng(1)
    blob = numpy.vstack([rng.normal([5, 0, 0], 0.1, (40, 3)), rng.normal([0, 5, 0], 0.1, (40, 3))])
    k, labels, silhouette = choose_k(blob)
    assert k == 2 and silhouette > 0.5 and len(set(labels)) == 2
    noise = rng.normal(0, 1, (80, 3))
    k, labels, _ = choose_k(noise, min_silhouette=0.6)
    assert k == 1 and set(labels) == {0}


def test_labels_leave_out_the_skills_own_words_and_filler():
    labels = ctfidf_labels(
        [["provision cloud infrastructure terraform"] * 3,
         ["ci cd pipelines terraform experience"] * 3],
        frozenset({"terraform"}),
    )
    assert "terraform" not in " ".join(labels[0] + labels[1])
    assert "experience" not in " ".join(labels[1])
    assert any("pipelines" in term for term in labels[1])


def test_two_groups_never_share_a_label():
    labels = ctfidf_labels(
        [["data python reporting"] * 4 + ["data python"] * 2,
         ["data python etl pipelines"] * 3],
        frozenset(),
    )
    assert not set(labels[0]) & set(labels[1])


def fake_encoder(texts: list[str]) -> Any:
    import numpy

    rng = numpy.random.default_rng(7)
    base = numpy.asarray([[1.0, 0.0, 0.0] if "provision" in text else [0.0, 0.0, 1.0]
                          for text in texts])
    return base + rng.normal(0, 0.02, base.shape)


def test_a_skill_is_grouped_labelled_and_described_by_co_mentioned_broad_skills():
    items = [
        _item(f"a{i}", f"A{i}", f"provision cloud infrastructure with {MASK} module {i}",
              frozenset({"skill:iac", "skill:aws"}))
        for i in range(40)
    ] + [
        _item(f"b{i}", f"B{i}", f"build delivery pipelines using {MASK} release {i}",
              frozenset({"skill:cicd"}))
        for i in range(40)
    ]
    result = cluster_skill(items, fake_encoder, stop_terms=frozenset({"terraform"}),
                           kinds={"skill:iac": "concept", "skill:aws": "tool",
                                  "skill:cicd": "methodology"}, skill_id="skill:terraform")
    assert result["state"] == "clustered" and result["k"] == 2
    labels = {" ".join(cluster["label_terms"]) for cluster in result["clusters"]}
    assert any("provision" in label or "infrastructure" in label for label in labels)
    co = {row["skill_id"] for cluster in result["clusters"] for row in cluster["co_skills"]}
    assert co == {"skill:iac", "skill:cicd"}
    assert all(len(cluster["examples"]) == 3 for cluster in result["clusters"])
    assert sum(cluster["share_pct"] for cluster in result["clusters"]) == 100.0


def test_too_few_sentences_are_not_clustered():
    items = [_item(f"p{i}", f"C{i}", f"short use {i} of {MASK}") for i in range(10)]
    result = cluster_skill(items, fake_encoder, stop_terms=frozenset(), kinds={},
                           skill_id="skill:x")
    assert result["state"] == "too_few" and result["k"] == 0


@pytest.fixture
def usage_client(client, monkeypatch):
    from test_cv_skills import FakeSession

    from skillgap.api.main import app
    from skillgap.database.session import get_session

    async def fake_usage(_session: Any, batch_id: str, skill_id: str, *, role: Any) -> Any:
        if batch_id == "missing":
            raise ValueError("Extraction batch not found")
        return {"state": "not_built", "skill_id": skill_id, "role": role}

    async def fake_session() -> Any:
        yield FakeSession({})

    monkeypatch.setattr(market, "skill_usage", fake_usage)
    app.dependency_overrides[get_session] = fake_session
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_the_usage_endpoint_returns_the_stored_state(usage_client):
    response = usage_client.get("/api/v1/market/batches/b1/skills/skill:python/usage?role=data_ai")
    assert response.status_code == 200
    assert response.json() == {"state": "not_built", "skill_id": "skill:python",
                               "role": "data_ai"}
    assert usage_client.get(
        "/api/v1/market/batches/missing/skills/skill:python/usage"
    ).status_code == 404
    assert usage_client.get(
        "/api/v1/market/batches/b1/skills/skill:python/usage?role=astronaut"
    ).status_code == 422
