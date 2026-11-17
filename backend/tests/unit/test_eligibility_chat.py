"""Synthetic coverage for matching pasted replies to the right source and preserving API labels."""

import json
from pathlib import Path

import pytest
from test_eligibility_training import fake_groq, training_sample

from skillgap.market.eligibility_chat import export_chat_batches, import_chat_responses
from skillgap.market.eligibility_training import label_sample, read_labels, train_classifier


def _response(chat: Path, stem: str, *, error: str | None = None) -> Path:
    mapping = json.loads((chat / f"{stem}.mapping.json").read_text())
    items = [
        {
            "id": short_id,
            "label": "tech" if int(key) % 2 == 0 else "nontech",
            "category": "digital engineering" if int(key) % 2 == 0 else "food safety",
            "reason": "Primary duties are described in the posting.",
        }
        for short_id, key in mapping["postings"].items()
    ]
    batch_id = stem
    if error == "duplicate":
        items.append(items[0])
    elif error == "missing":
        items.pop()
    elif error == "unknown":
        items[0]["id"] = "P999"
    elif error == "wrong_batch":
        batch_id = "batch-999"
    result = {"batch_id": batch_id, "items": list(reversed(items))}
    path = chat / f"{stem}.response.txt"
    path.write_text("Here are the labels.\n```json\n" + json.dumps(result) + "\n```\n")
    return path


def test_chat_export_resumes_and_mixed_model_import_preserves_groq_labels(tmp_path):
    folder = training_sample(tmp_path)

    def first_batch_only(payload, key):
        if json.loads(payload["messages"][1]["content"])[0]["posting_key"] == "12":
            from skillgap.annotation.groq_benchmark import GroqHTTPFailure

            raise GroqHTTPFailure(429, 3600)
        return fake_groq(payload, key)

    api = label_sample(folder, api_key="synthetic", request_fn=first_batch_only, interval=0)
    labels_dir = Path(api["labels_dir"])
    before = read_labels(folder, labels_dir)
    checkpoints = {p.name: p.read_bytes() for p in labels_dir.glob("batch-*.json")}
    exported = export_chat_batches(folder, per_batch=6)
    chat = Path(exported["folder"])
    assert exported["already_labelled"] == 12 and exported["exported_now"] == 12
    assert export_chat_batches(folder)["exported_now"] == 0
    for name in exported["batches"]:
        _response(chat, Path(name).stem)
    imported = import_chat_responses(folder, model_name="Synthetic chat model")
    assert imported["imported"] == 12 and imported["pending"] == 0
    assert imported["problems"] == []
    assert import_chat_responses(folder, model_name="Synthetic chat model")["imported"] == 0
    assert read_labels(folder, labels_dir).items() >= before.items()
    for name, data in checkpoints.items():
        assert (labels_dir / name).read_bytes() == data
    trained = train_classifier(folder, labels_dir, tmp_path / "models")
    assert trained["training_examples"] == 24
    assert trained["label_sources"] == [
        {"provider": "chat_manual", "model": "Synthetic chat model", "labels": 12},
        {"provider": "groq", "model": "openai/gpt-oss-120b", "labels": 12},
    ]

    def forbidden(*_):
        raise AssertionError("Completed chat labels must also be skipped by the API path")

    assert label_sample(folder, api_key="synthetic", request_fn=forbidden)["pending"] == 0


@pytest.mark.parametrize("error", ["duplicate", "missing", "unknown", "wrong_batch"])
def test_bad_reply_imports_no_part_of_its_batch(tmp_path, error):
    folder = training_sample(tmp_path)
    exported = export_chat_batches(folder, limit=4)
    chat = Path(exported["folder"])
    _response(chat, "batch-001", error=error)
    result = import_chat_responses(folder, model_name="Synthetic")
    assert result["problems"] and result["imported"] == 0
    assert result["pending"] == 24
    _response(chat, "batch-001")
    assert import_chat_responses(folder, model_name="Synthetic")["imported"] == 4


def test_import_checks_export_text_and_retry_exports_only_pending(tmp_path):
    folder = training_sample(tmp_path)
    exported = export_chat_batches(folder, per_batch=4, limit=8)
    chat = Path(exported["folder"])
    _response(chat, "batch-001")
    import_chat_responses(folder, model_name="Synthetic")
    retry = export_chat_batches(folder, per_batch=20, again=True)
    assert retry["exported_now"] == 20
    _response(chat, "batch-002")
    prompt = chat / "batch-002.md"
    prompt.write_text(prompt.read_text() + "Changed posting text")
    result = import_chat_responses(folder, model_name="Synthetic")
    assert result["problems"] and result["imported"] == 0
    assert result["labelled"] == 4
