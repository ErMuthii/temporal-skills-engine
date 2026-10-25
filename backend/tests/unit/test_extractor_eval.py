"""Extractor scoring uses exact and one-to-one lenient matching against human gold only."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from skillgap.market.extractor_data import build_extractor_data
from skillgap.market.extractor_eval import (
    gliner_predictions,
    load_gold,
    load_scope_audit,
    match_counts,
    out_of_scope_found,
    score,
    skill_match_counts,
)
from skillgap.market.extractor_train import load_dataset, train


def test_exact_and_lenient_matching_are_one_to_one():
    gold = {(0, 6), (10, 20)}
    assert match_counts({(0, 6), (10, 20), (30, 35)}, gold, lenient=False) == (2, 1, 0)
    # (0, 5) overlaps (0, 6) with IoU 5/6, so lenient credits it exactly once.
    assert match_counts({(0, 5), (0, 4)}, {(0, 6)}, lenient=True) == (1, 1, 0)
    assert match_counts({(0, 5)}, {(0, 6)}, lenient=False) == (0, 1, 1)
    assert match_counts(set(), {(0, 6)}, lenient=True) == (0, 0, 1)
    assert match_counts({(0, 2)}, {(0, 10)}, lenient=True) == (0, 1, 1)  # IoU 0.2 < 0.5


def _gold_dir(tmp_path, reviews, *, texts=None):
    directory = tmp_path / "sample"
    directory.mkdir()
    texts = texts or {"a": "We use Python daily.", "b": "Chef needed for kitchen.",
                      "c": "Java and SQL required."}
    rows = [{"posting_key": key, "description_text": text} for key, text in texts.items()]
    (directory / "sample.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    lines = [{
        "posting_key": key, "source_text_sha256": hashlib.sha256(texts[key].encode()).hexdigest(),
        "technical_role": role, "gold_mentions": mentions,
    } for key, role, mentions in reviews]
    (directory / "human-reviews.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines))
    return directory


def test_skill_level_counts_treat_repeated_mentions_as_one_skill():
    text = "AWS and Python. Python and AWS again. Rust"
    aws_1, python_1, python_2, aws_2 = (0, 3), (8, 14), (16, 22), (27, 30)
    gold = {aws_1, python_1}  # the human labelled each skill once
    predicted = {aws_1, python_1, python_2, aws_2, (40, 44)}
    assert match_counts(predicted, gold, lenient=False) == (2, 3, 0)  # repeats count as errors
    assert skill_match_counts(text, predicted, gold, lenient=False) == (2, 1, 0)
    # a later mention of the same skill still finds the skill the human labelled earlier
    assert skill_match_counts(text, {python_2}, {python_1}, lenient=False) == (1, 0, 0)
    # a different surface never matches; case and spacing are ignored when grouping
    assert skill_match_counts(text, {(40, 44)}, {aws_1}, lenient=False) == (0, 1, 1)
    assert skill_match_counts("a  b A B", {(0, 4)}, {(5, 8)}, lenient=False) == (1, 0, 0)
    # lenient also accepts a different surface whose mention overlaps (IoU >= 0.5)
    assert skill_match_counts(text, {(0, 2)}, {aws_1}, lenient=True) == (1, 0, 0)
    assert skill_match_counts(text, {(0, 2)}, {aws_1}, lenient=False) == (0, 1, 1)
    assert skill_match_counts(text, {(0, 1)}, {aws_1}, lenient=True) == (0, 1, 1)
    assert skill_match_counts(text, set(), set(), lenient=True) == (0, 0, 0)


def test_out_of_scope_skills_are_left_out_and_reported_separately(tmp_path):
    text = "Python, design patterns and Kafka. Distributed systems. Rust"
    python, patterns, kafka, systems, rust = (0, 6), (8, 23), (28, 33), (35, 54), (56, 60)
    gold = {python, patterns, kafka, systems}
    predicted = {python, patterns, systems, rust}  # misses Kafka, finds both concepts, adds Rust
    out = frozenset({"design patterns", "distributed systems"})
    assert skill_match_counts(text, predicted, gold, lenient=False) == (3, 1, 1)
    assert skill_match_counts(text, predicted, gold, lenient=False, out_of_scope=out) == (1, 1, 1)
    # a predicted concept the human did not label is not a false positive either
    assert skill_match_counts(text, {python, patterns}, {python}, lenient=False,
                              out_of_scope=out) == (1, 0, 0)
    assert out_of_scope_found(text, predicted, gold, lenient=False, out_of_scope=out) == (2, 2)
    assert out_of_scope_found(text, {python}, gold, lenient=False, out_of_scope=out) == (0, 2)

    path = tmp_path / "scope-audit.json"
    path.write_text(json.dumps({"generic_concept": ["Design  Patterns", "state machines"]}))
    assert load_scope_audit(path) == frozenset({"design patterns", "state machines"})

    result = score({"a": {"text": text, "spans": gold}}, {"a": predicted}, out)
    assert result["gold_out_of_scope_skills"] == 2
    assert result["skill_in_scope_exact"]["tp"] == 1
    assert result["out_of_scope_found"]["exact"] == {"found": 2, "total": 2, "recall": 1.0}
    assert "skill_in_scope_exact" not in score({"a": {"text": text, "spans": gold}},
                                               {"a": predicted})


def test_load_gold_scores_only_technical_postings_and_refuses_stale_or_partial(tmp_path):
    directory = _gold_dir(tmp_path, [
        ("a", True, [{"start_char": 7, "end_char": 13, "skill_id": None}]),
        ("b", False, []),
        ("c", True, [{"start_char": 0, "end_char": 4, "skill_id": None}]),
    ])
    gold = load_gold(directory, directory / "human-reviews.jsonl")
    assert set(gold) == {"a", "c"} and gold["a"]["spans"] == {(7, 13)}

    result = score(gold, {"a": {(7, 13)}, "c": {(0, 4), (9, 12)}})
    assert result["postings_scored"] == 2 and result["gold_spans"] == 2
    assert result["exact_span"]["tp"] == 2 and result["exact_span"]["fp"] == 1
    assert result["exact_span"]["recall"] == 1.0
    assert result["exact_span"]["precision"] == pytest.approx(0.6667, abs=1e-4)
    assert result["gold_skills"] == 2 and result["skill_exact"]["tp"] == 2

    with pytest.raises(ValueError, match="1 of 3"):
        sparse = tmp_path / "sparse"
        sparse.mkdir()
        (sparse / "sample.jsonl").write_text((directory / "sample.jsonl").read_text())
        first = (directory / "human-reviews.jsonl").read_text().splitlines()[0]
        (sparse / "human-reviews.jsonl").write_text(first + "\n")
        load_gold(sparse, sparse / "human-reviews.jsonl")
    assert set(load_gold(sparse, sparse / "human-reviews.jsonl", allow_partial=True)) == {"a"}

    stale = tmp_path / "stale"
    stale.mkdir()
    (stale / "sample.jsonl").write_text(
        json.dumps({"posting_key": "a", "description_text": "Different text now."}) + "\n"
    )
    (stale / "human-reviews.jsonl").write_text(
        (directory / "human-reviews.jsonl").read_text().splitlines()[0] + "\n"
    )
    with pytest.raises(ValueError, match="different text"):
        load_gold(stale, stale / "human-reviews.jsonl", allow_partial=True)


class FakeModel:
    def __init__(self):
        self.chunks = []

    def predict_entities(self, chunk, labels, threshold):
        self.chunks.append((chunk, labels, threshold))
        index = chunk.find("Python")
        return [{"start": index, "end": index + 6, "text": "Python", "label": labels[0]}] \
            if index >= 0 else []


def test_gliner_predictions_map_window_offsets_back_to_the_full_text():
    filler = " ".join(f"w{i}" for i in range(200))
    text = f"{filler} We use Python daily."
    gold = {"k": {"text": text, "spans": {(text.index("Python"), text.index("Python") + 6)}}}
    model = FakeModel()
    predictions = gliner_predictions(gold, "ignored", ["technical skill"], 0.4, model=model)
    assert len(model.chunks) >= 2 and all(c[2] == 0.4 for c in model.chunks)
    assert predictions["k"] == gold["k"]["spans"]


def test_train_verifies_checksums_passes_settings_and_refuses_overwrite(tmp_path):
    from test_extractor_data import _silver_run
    from test_silver_labels import _corpus, _posting, _sample

    postings = [_posting(i) for i in range(60)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    silver = _silver_run(tmp_path, corpus, postings)
    built = build_extractor_data([silver], corpus, tmp_path / "data", [sample])
    directory = tmp_path / "data" / built["dataset_id"]
    rows, validation, _ = load_dataset(directory)
    assert rows and validation

    calls = {}

    class Trainer:
        @classmethod
        def from_pretrained(cls, name, **options):
            calls["load"] = (name, options)
            return cls()

        def train_model(self, train_rows, validation_rows, **options):
            calls["train"] = (len(train_rows), len(validation_rows), options)
            log = [{"step": 1, "epoch": 0.5, "loss": 2.0, "learning_rate": 1e-6, "grad_norm": 3.0},
                   {"step": 1, "epoch": 0.5, "eval_loss": 1.5}, {"train_runtime": 9.0}]
            return SimpleNamespace(state=SimpleNamespace(log_history=log))

        def save_pretrained(self, path):
            (tmp_path / "saved.txt").write_text(path)

    fake_module = SimpleNamespace(GLiNER=Trainer)
    record = train(directory, tmp_path / "model", epochs=2, batch_size=4,
                   gliner_module=fake_module, use_cpu=True)
    assert calls["load"][1] == {"revision": record["base_revision"]}
    assert calls["train"][2]["max_steps"] == record["max_steps"] > 0
    assert calls["train"][2]["use_cpu"] is True and calls["train"][2]["bf16"] is False
    assert json.loads((tmp_path / "model" / "training.json").read_text())["dataset_id"] == \
        built["dataset_id"]
    assert json.loads((tmp_path / "model" / "history.json").read_text()) == [
        {"step": 1, "epoch": 0.5, "loss": 2.0, "learning_rate": 1e-6},
        {"step": 1, "epoch": 0.5, "eval_loss": 1.5},
    ]
    with pytest.raises(ValueError, match="already holds a trained model"):
        train(directory, tmp_path / "model", gliner_module=fake_module)

    (directory / "train.jsonl").write_text("tampered\n")
    with pytest.raises(ValueError, match="no longer matches"):
        load_dataset(directory)


def test_coordination_only_scores_the_spans_coordination_added():
    from skillgap.market.extractor_eval import coordination_only

    gold = {"p1": {"text": "relational or document databases", "spans": {(0, 10), (14, 32)}}}
    result = coordination_only(gold, {"p1": {(0, 10), (23, 32)}}, {"p1": {(23, 32)}})
    assert result["count"] == 1 and result["exact_tp"] == 1
    assert result["lenient_precision"] == 1.0
