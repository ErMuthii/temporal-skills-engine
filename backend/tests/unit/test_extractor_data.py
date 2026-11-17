"""Silver labels become aligned GLiNER windows without leaking evaluation postings."""

import json

import pytest
from test_silver_labels import _corpus, _posting, _sample

from skillgap.market.extractor_data import (
    LABEL,
    align_spans,
    build_extractor_data,
    examples_for,
    split_windows,
    tokenize,
)
from skillgap.market.silver_labels import MentionOut, locate_mentions


def _spans(text, surfaces):
    located, _ = locate_mentions(
        text, [MentionOut(surface=s, category="other_technical") for s in surfaces]
    )
    return located


def test_spans_align_to_gliner_tokens_and_misaligned_ones_are_dropped():
    text = "We use C++ and Node.js in front-end tools."
    tokens = tokenize(text)
    assert [word for word, _, _ in tokens][:8] == ["We", "use", "C", "+", "+", "and", "Node", "."]
    mentions = _spans(text, ["C++", "Node.js", "end"])  # "end" sits inside "front-end"
    spans, dropped = align_spans(tokens, mentions)
    words = [word for word, _, _ in tokens]
    assert [words[a:b + 1] for a, b in spans] == [["C", "+", "+"], ["Node", ".", "js"]]
    assert dropped["misaligned_with_tokens"] == 1


def test_overwide_spans_are_dropped():
    text = "one two three four five six seven eight nine ten eleven twelve thirteen"
    mentions = [{"start_char": 0, "end_char": len(text), "surface": text, "category": "x"}]
    spans, dropped = align_spans(tokenize(text), mentions)
    assert spans == [] and dropped["wider_than_model_limit"] == 1


def test_windows_cover_every_token_once_and_never_cut_a_span():
    filler = " ".join(f"w{i}" for i in range(119))
    text = f"{filler} Azure Data Factory then {filler}"
    tokens = tokenize(text)
    spans, _ = align_spans(tokens, _spans(text, ["Azure Data Factory"]))
    windows = split_windows(len(tokens), spans)
    assert windows[0][1] == 122  # pushed past the span that straddled word 120
    assert [t for low, high in windows for t in range(low, high)] == list(range(len(tokens)))
    examples, _ = examples_for(text, _spans(text, ["Azure Data Factory"]))
    first = examples[0]
    start, end, label = first["ner"][0]
    assert first["tokenized_text"][start:end + 1] == ["Azure", "Data", "Factory"]
    assert label == LABEL and sum(len(e["ner"]) for e in examples) == 1


def _silver_run(tmp_path, corpus, postings, *, technical=None, name="silver-run"):
    technical = technical or {}
    directory = tmp_path / name
    directory.mkdir()
    corpus_id = json.loads((corpus / "manifest.json").read_text())["corpus_id"]
    (directory / "plan.json").write_text(json.dumps({"corpus_id": corpus_id}))
    rows = []
    for posting in postings:
        rows.append({
            "posting_key": posting.posting_key, "text_sha256": posting.text_sha256,
            "technical_role": technical.get(posting.title, True),
            "mentions": _spans(posting.description_text, ["Python", "React Native", "Java"]),
        })
    (directory / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return directory


def test_build_excludes_evaluation_postings_and_non_technical_roles(tmp_path):
    postings = [_posting(i) for i in range(60)]
    postings[7] = _posting(7, title="Borderline role")
    postings[8] = _posting(8, title="Chef de partie")
    corpus = _corpus(tmp_path, postings)
    held_out = [postings[3], postings[4]]
    sample = _sample(tmp_path, "test-sample", corpus, held_out)
    silver = _silver_run(
        tmp_path, corpus, postings,
        technical={"Borderline role": None, "Chef de partie": False},
    )
    out = tmp_path / "data"
    result = build_extractor_data([silver], corpus, out, [sample])
    assert result["skipped_postings"] == {
        "dropped_evaluation_overlap": 2, "not_a_clear_technical_role": 2,
    }
    assert sum(result["postings"].values()) == 56
    assert result["postings"]["train"] > result["postings"]["validation"] > 0

    directory = out / result["dataset_id"]
    train = [json.loads(line) for line in (directory / "train.jsonl").read_text().splitlines()]
    assert all(set(row) == {"tokenized_text", "ner"} for row in train)
    index = [json.loads(line) for line in (directory / "index.jsonl").read_text().splitlines()]
    keys_by_split = {split: {r["posting_key"] for r in index if r["split"] == split}
                     for split in ("train", "validation")}
    assert not keys_by_split["train"] & keys_by_split["validation"]
    used = keys_by_split["train"] | keys_by_split["validation"]
    assert not used & {p.posting_key for p in held_out}
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["excluded_sample_ids"] == ["test-sample"]
    assert "never as accuracy" in " ".join(manifest["limitations"])

    again = build_extractor_data([silver], corpus, out, [sample])
    assert again["reused_existing"] is True and again["dataset_id"] == result["dataset_id"]


def test_late_added_evaluation_sample_removes_postings_already_labelled(tmp_path):
    postings = [_posting(i) for i in range(60)]
    corpus = _corpus(tmp_path, postings)
    first_sample = _sample(tmp_path, "first", corpus, [postings[0]])
    later_sample = _sample(tmp_path, "later", corpus, [postings[5]])
    silver = _silver_run(tmp_path, corpus, postings)  # labelled before "later" existed
    result = build_extractor_data([silver], corpus, tmp_path / "data", [first_sample, later_sample])
    assert result["skipped_postings"]["dropped_evaluation_overlap"] == 2


def test_build_rejects_changed_text_other_corpora_and_empty_splits(tmp_path):
    postings = [_posting(i) for i in range(60)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    silver = _silver_run(tmp_path, corpus, postings)

    rows = [json.loads(line) for line in (silver / "labels.jsonl").read_text().splitlines()]
    rows[10]["text_sha256"] = "0" * 64
    (silver / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError, match="does not match the frozen corpus text"):
        build_extractor_data([silver], corpus, tmp_path / "data", [sample])

    foreign = _silver_run(tmp_path, corpus, postings, name="foreign")
    (foreign / "plan.json").write_text(json.dumps({"corpus_id": "f" * 64}))
    with pytest.raises(ValueError, match="another corpus"):
        build_extractor_data([foreign], corpus, tmp_path / "data", [sample])

    tiny = _silver_run(tmp_path, corpus, postings[:2], name="tiny")
    with pytest.raises(ValueError, match="both splits"):
        build_extractor_data([tiny], corpus, tmp_path / "data", [sample])
