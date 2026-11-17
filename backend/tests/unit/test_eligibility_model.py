"""The eligibility classifier trains on silver labels, is scored on human gold, and never leaks."""

import hashlib
import json

import pytest
from test_silver_labels import _corpus, _posting, _sample

pytest.importorskip("sklearn")

from skillgap.market.eligibility_model import (  # noqa: E402
    MIN_PER_CLASS,
    EligibilityModel,
    Example,
    ModelConfig,
    audit_corpus,
    balanced_threshold,
    classification_metrics,
    cross_validate,
    easy_negative_examples,
    load_gold,
    load_training_examples,
    run_experiment,
)
from skillgap.market.eligibility_negatives import EASY_NEGATIVE_TITLES  # noqa: E402
from skillgap.market.silver_labels import ExcludedPostings  # noqa: E402

TECH_TITLES = ["Senior Python Developer", "Backend Engineer", "DevOps Engineer",
               "Data Engineer", "Frontend Developer", "Machine Learning Engineer"]
FOOD_TITLES = ["Quality Assurance Inspector", "Food Quality Technician",
               "Laboratory Quality Analyst", "Production Hygiene Auditor"]
TECH_TEXT = ("You will build and ship software using Python, SQL and cloud services, writing "
             "code reviews and automated tests for our platform. ")
FOOD_TEXT = ("You will inspect food production lines for safety and hygiene, record batch "
             "results and follow good manufacturing practice on the factory floor. ")
NO_EXCLUSIONS = ExcludedPostings(keys=set(), text_hashes=set(), sample_ids=[])


def _post(index, technical):
    titles = TECH_TITLES if technical else FOOD_TITLES
    body = f"{titles[index % len(titles)]} role {index}. " + (TECH_TEXT if technical else FOOD_TEXT)
    return _posting(index, text=body * 2, title=f"{titles[index % len(titles)]} {index}")


def _world(tmp_path, tech=24, non_tech=12):
    """Synthetic corpus plus a silver run that labels the first `tech` postings technical."""
    postings = [_post(i, True) for i in range(tech)] + [
        _post(tech + i, False) for i in range(non_tech)
    ]
    corpus = _corpus(tmp_path, postings)
    run = tmp_path / "silver"
    run.mkdir()
    rows = [{"posting_key": p.posting_key, "text_sha256": p.text_sha256, "technical_role": i < tech}
            for i, p in enumerate(postings)]
    (run / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return postings, corpus, run


GOLD_ROWS = [  # (title, text, rule's family, stratum, human verdict)
    ("Staff Python Engineer", TECH_TEXT * 3, "software_engineering", "accepted", True),
    ("Platform Data Engineer", TECH_TEXT * 3, "data_ai", "accepted", True),
    ("Hygiene Inspector", FOOD_TEXT * 3, "None", "rejected_random", False),
    ("Food Safety Auditor", FOOD_TEXT * 3, "quality_assurance", "accepted", False),
]


def _gold(base, *, reviewed=None, tamper=False):
    reviewed = len(GOLD_ROWS) if reviewed is None else reviewed
    directory = base / "gold"
    directory.mkdir(parents=True)
    sample = [{
        "posting_key": hashlib.sha256(f"gold-{i}".encode()).hexdigest(), "title": title,
        "description_text": text, "predicted_role_family": family, "stratum": stratum,
    } for i, (title, text, family, stratum, _) in enumerate(GOLD_ROWS)]
    (directory / "sample.jsonl").write_text("".join(json.dumps(r) + "\n" for r in sample))
    digest = hashlib.sha256((directory / "sample.jsonl").read_bytes()).hexdigest()
    (directory / "manifest.json").write_text(json.dumps({"sample_sha256": digest}))
    reviews = [{"posting_key": sample[i]["posting_key"], "technical_role": str(GOLD_ROWS[i][4])}
               for i in range(reviewed)]
    (directory / "reviews.jsonl").write_text("".join(json.dumps(r) + "\n" for r in reviews))
    if tamper:
        (directory / "sample.jsonl").write_text("changed\n")
    return directory


def test_gold_loads_string_verdicts_and_refuses_partial_or_altered_sets(tmp_path):
    gold = load_gold(_gold(tmp_path / "ok"))
    assert [item.label for item in gold] == [True, True, False, False]
    assert [item.rule_says_technical for item in gold] == [True, True, False, True]
    assert gold[0].stratum == "accepted"
    with pytest.raises(ValueError, match="Only 3 of 4"):
        load_gold(_gold(tmp_path / "partial", reviewed=3))
    with pytest.raises(ValueError, match="changed since it was frozen"):
        load_gold(_gold(tmp_path / "altered", tamper=True))


def test_training_data_never_contains_evaluation_postings(tmp_path):
    postings, corpus, run = _world(tmp_path)
    excluded = ExcludedPostings(
        keys={postings[0].posting_key},  # an evaluation posting, matched by key
        text_hashes={hashlib.sha256(postings[1].description_text.encode()).hexdigest()},
        sample_ids=["gold"],
    )
    examples, skipped = load_training_examples([run], corpus, excluded)
    keys = {item.key for item in examples}
    assert postings[0].posting_key not in keys and postings[1].posting_key not in keys
    assert skipped["evaluation_overlap_dropped"] == 2
    assert len(examples) == len(postings) - 2


def test_borderline_labels_are_not_used_and_changed_text_is_refused(tmp_path):
    postings, corpus, run = _world(tmp_path)
    rows = [json.loads(line) for line in (run / "labels.jsonl").read_text().splitlines()]
    rows[0]["technical_role"] = None
    (run / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    examples, skipped = load_training_examples([run], corpus, NO_EXCLUSIONS)
    assert skipped["borderline_not_used"] == 1 and len(examples) == len(postings) - 1
    rows[5]["text_sha256"] = "0" * 64
    (run / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError, match="does not match the frozen corpus text"):
        load_training_examples([run], corpus, NO_EXCLUSIONS)


def _examples(tech=24, non_tech=12):
    return [Example(f"t{i}", f"{TECH_TITLES[i % 6]} {i}", TECH_TEXT, True) for i in range(tech)] + [
        Example(f"n{i}", f"{FOOD_TITLES[i % 4]} {i}", FOOD_TEXT, False) for i in range(non_tech)]


def test_fit_needs_enough_of_both_classes_and_learns_the_difference():
    with pytest.raises(ValueError, match="non-technical examples; have 24 and 3"):
        EligibilityModel(ModelConfig()).fit(_examples(non_tech=3))
    assert MIN_PER_CLASS == 8
    for config in (ModelConfig(), ModelConfig(description=True)):
        model = EligibilityModel(config).fit(_examples())
        tech, food = model.predict_proba([
            Example("a", "Senior Backend Python Engineer", TECH_TEXT, True),
            Example("b", "Food Hygiene Quality Inspector", FOOD_TEXT, False),
        ])
        assert tech > 0.5 > food


def test_easy_negatives_are_distinct_non_digital_titles_without_descriptions():
    easy = easy_negative_examples()
    assert len(easy) == len(EASY_NEGATIVE_TITLES) == len(set(EASY_NEGATIVE_TITLES)) >= 80
    assert all(not item.label and item.description == "" for item in easy)
    banned = ("software", "developer", "data ", "cloud", "cyber", "devops", "machine learning")
    assert not [t for t in EASY_NEGATIVE_TITLES if any(word in t.lower() for word in banned)]


def test_easy_negatives_teach_what_a_non_digital_role_looks_like():
    unseen = Example("x", "Retail Store Cashier Supervisor", "", False)
    plain = EligibilityModel(ModelConfig()).fit(_examples())
    taught = EligibilityModel(ModelConfig()).fit(_examples() + easy_negative_examples())
    assert taught.predict_proba([unseen])[0] < plain.predict_proba([unseen])[0]
    assert taught.predict_proba([unseen])[0] < 0.5


def test_metrics_thresholds_and_cross_validation():
    metrics = classification_metrics(
        [True, True, False, False], [True, False, False, True], [0.9, 0.4, 0.2, 0.6])
    assert (metrics["tp"], metrics["fp"], metrics["fn"], metrics["tn"]) == (1, 1, 1, 1)
    assert metrics["precision"] == 0.5 and metrics["recall"] == 0.5
    assert metrics["auc"] == 0.75 and metrics["non_technical_recall"] == 0.5
    assert classification_metrics([True, True], [True, True], [0.9, 0.8])["auc"] is None

    assert 0.3 < balanced_threshold([True, True, False, False], [0.9, 0.8, 0.3, 0.2]) < 0.8

    result = cross_validate(
        _examples(), ModelConfig(), None, extra_training=easy_negative_examples())
    assert result["n"] == 36  # only silver examples are scored, never the synthetic ones
    assert result["auc"] == 1.0 and 0 < result["threshold"] < 1


class FakeEncoder:
    def __init__(self):
        self.calls = []

    def encode(self, titles):
        self.calls.append(list(titles))
        return [[float(len(t) % 7), float("python" in t.lower()), 1.0] for t in titles]


def test_embedding_variants_need_an_encoder_and_are_not_pickled(tmp_path):
    config = ModelConfig(title_words=False, title_chars=False, embeddings=True)
    with pytest.raises(ValueError, match="needs a title encoder"):
        EligibilityModel(config)
    encoder = FakeEncoder()
    model = EligibilityModel(config, encoder).fit(_examples())
    assert model.predict_proba(_examples()[:2]) and encoder.calls
    with pytest.raises(ValueError, match="not pickled"):
        model.save(tmp_path / "m.joblib", {})


def test_a_saved_model_reloads_with_identical_scores_and_rejects_other_versions(tmp_path):
    import joblib

    model = EligibilityModel(ModelConfig(description=True)).fit(_examples())
    path = tmp_path / "model.joblib"
    model.save(path, {"trained_on": 36})
    sample = _examples()[:5] + _examples()[-5:]
    assert EligibilityModel.load(path).predict_proba(sample) == model.predict_proba(sample)
    data = joblib.load(path)
    data["version"] = "other"
    joblib.dump(data, path)
    with pytest.raises(ValueError, match="different version"):
        EligibilityModel.load(path)


def test_corpus_audit_questions_non_digital_roles_and_skips_training_postings(tmp_path):
    postings, corpus, run = _world(tmp_path)
    examples, _ = load_training_examples([run], corpus, NO_EXCLUSIONS)
    model = EligibilityModel(ModelConfig(description=True)).fit(examples)
    audited = [
        _posting(100, text=FOOD_TEXT * 4, title="Food Quality Inspector").model_copy(
            update={"role_family": "quality_assurance"}),
        _posting(101, text=TECH_TEXT * 4, title="Senior Python Developer").model_copy(
            update={"role_family": "software_engineering"}),
        postings[0],
    ]
    (tmp_path / "audit").mkdir()
    report = audit_corpus(
        model, _corpus(tmp_path / "audit", audited), {postings[0].posting_key})
    assert report["scored"] == 2  # the posting that trained the model is skipped
    assert report["questioned"] == 1
    assert report["by_rule_family"]["quality_assurance"]["questioned"] == 1
    assert report["by_rule_family"]["software_engineering"]["questioned"] == 0
    assert report["lowest_scoring"][0]["title"] == "Food Quality Inspector"
    assert "not corrections" in report["meaning"]


def test_experiment_reports_every_variant_with_and_without_easy_negatives(tmp_path):
    postings, corpus, run = _world(tmp_path)
    evaluation = _sample(tmp_path, "test-sample", corpus, [postings[0], postings[30]])
    report = run_experiment(
        [run], corpus, [evaluation], _gold(tmp_path / "g"), tmp_path / "out",
        variants=["title_tfidf"], save_variant="title_tfidf+easy_negatives",
    )
    assert set(report["results"]) == {
        "rule_baseline", "title_tfidf", "title_tfidf+easy_negatives"}
    assert report["training"]["examples"] == 34 and report["training"]["technical"] == 23
    assert report["training"]["excluded_evaluation_postings"] == 2 + len(GOLD_ROWS)
    assert report["training"]["excluded_sample_ids"] == ["test-sample"]
    results = report["results"]
    plain, taught = results["title_tfidf"], results["title_tfidf+easy_negatives"]
    assert plain["synthetic_easy_negatives"] == 0 and taught["synthetic_easy_negatives"] >= 80
    for result in (plain, taught):
        assert {"gold", "gold_at_silver_threshold", "silver_cross_validation"} <= set(result)
        assert result["gold"]["by_stratum"]["accepted"]["n"] == 3
    assert report["results"]["rule_baseline"]["accuracy"] == 0.75  # the rule admits the food row
    reloaded = EligibilityModel.load(tmp_path / "out" / "model-title_tfidf+easy_negatives.joblib")
    assert reloaded.predict_proba([Example("x", "Backend Engineer", TECH_TEXT, True)])[0] > 0.5
    assert json.loads((tmp_path / "out" / "report.json").read_text())["version"]
    assert any("silver" in line for line in report["limitations"])


def test_experiment_refuses_to_train_without_enough_non_technical_examples(tmp_path):
    postings, corpus, run = _world(tmp_path, non_tech=3)
    evaluation = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    with pytest.raises(ValueError, match="Need at least 8 of each class"):
        run_experiment(
            [run], corpus, [evaluation], _gold(tmp_path / "g"), tmp_path / "out",
            variants=["title_tfidf"], save_variant="title_tfidf",
        )
