import hashlib

import pytest

from skillgap.extraction.engine import ModelUnavailable, extract


def test_three_methods_remain_distinct_and_preserve_unicode_offsets() -> None:
    text = "👩🏽‍💻 Python and Kubernetes"
    start = text.index("Python")

    def predictor(_):
        return [
            {
                "start": start,
                "end": start + 6,
                "text": "Python",
                "score": 0.9,
                "label": "programming language",
            }
        ]

    dictionary = extract(text, "dictionary")
    model = extract(text, "gliner", predictor=predictor)
    hybrid = extract(text, "hybrid", predictor=predictor)
    assert len(model.mentions) == 1
    assert len(dictionary.mentions) == len(hybrid.mentions) == 2
    assert model.mentions[0].start_char == start
    assert model.source_text_hash == hashlib.sha256(text.encode()).hexdigest()
    assert all(row.origin == "taxonomy_match" for row in dictionary.mentions)
    assert dictionary.model_id is None
    assert all(row.requirement == "unclear" for row in hybrid.mentions)


def test_zero_mentions_is_valid_but_bad_offsets_are_rejected() -> None:
    result = extract(
        "A synthetic role with no technologies.",
        "gliner",
        predictor=lambda _: [
            {"start": -1, "end": 4, "text": "fake", "score": 0.8, "label": "tool"}
        ],
    )
    assert result.mentions == []
    assert result.counts["rejected_invalid_predictions"] == 1


@pytest.mark.parametrize("text,threshold", [("", 0.4), ("x" * 50001, 0.4), ("Python", 1)])
def test_input_limits(text: str, threshold: float) -> None:
    with pytest.raises(ValueError):
        extract(text, "dictionary", threshold)


def test_dictionary_does_not_load_a_model_and_missing_cache_fails(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("skillgap.extraction.engine.model_snapshot", lambda: tmp_path)
    assert extract("Python", "dictionary").mentions
    with pytest.raises(ModelUnavailable):
        extract("Python", "gliner")
