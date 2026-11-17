from collections import Counter

from skillgap.market.llm_merge import build_evidence, choose


def row(key, tech=True, provider="cloud-gpu", status="ok", day="2026-10-31"):
    return {
        "source": {"posting_key": key, "posted_at": day},
        "extraction": {"is_tech": tech},
        "status": status,
        "provider": provider,
    }


def test_merge_excludes_failed_and_outside_window_but_keeps_nontech_decisions():
    selected, counts = choose(
        [
            row("a"),
            row("b", False),
            row("c", status="failed"),
            row("d", day="2026-11-01"),
            row("e", day="2024-12-31"),
        ]
    )
    assert set(selected) == {"a", "b"}
    assert selected["b"]["extraction"]["is_tech"] is False
    assert counts["failed_or_incomplete_skipped"] == 1
    assert counts["outside_window_skipped"] == 2


def test_chat_replaces_gpu_but_failed_retry_never_overwrites_success():
    selected, _ = choose(
        [row("a"), row("a", False, provider="chatgpt"), row("a", provider="groq", status="failed")]
    )
    assert selected["a"]["provider"] == "chatgpt"
    assert selected["a"]["extraction"]["is_tech"] is False


def test_short_languages_require_standalone_source_mentions():
    terms, aliases, counts = {}, {}, Counter()
    spans = build_evidence(
        "Create reports in React using C and R.",
        {"languages": [{"text": "C"}, {"text": "R"}]},
        terms,
        aliases,
        counts,
    )
    assert [(a, b) for a, b, _ in spans] == [(30, 31), (36, 37)]


def test_known_aliases_reuse_skill_identity_and_unsupported_items_stay_unmapped():
    terms = {"py": {"id": "py", "name": "Python"}}
    counts = Counter()
    spans = build_evidence(
        "Use Python for services.",
        {"languages": [{"text": "Python"}, {"text": "Rust"}]},
        terms,
        {"python": "py"},
        counts,
    )
    assert spans == [(4, 10, "py")]
    assert len(terms) == 1
    assert counts["items_without_description_span"] == 1


def test_new_term_defaults_round_trip_through_batch_vocabulary():
    from skillgap.annotation.taxonomy import TechnologyVocabulary
    from skillgap.market.corpus import digest_json

    terms, aliases, counts = {}, {}, Counter()
    build_evidence("Use Python.", {"languages": [{"text": "Python"}]}, terms, aliases, counts)
    vocabulary = TechnologyVocabulary.model_validate(
        {"version": "merge-test", "terms": list(terms.values())}
    )
    document = vocabulary.model_dump(mode="json")
    assert "match_case" not in document["terms"][0]
    assert digest_json(document) == digest_json(
        TechnologyVocabulary.model_validate(document).model_dump(mode="json")
    )


def test_empty_chat_extractions_do_not_replace_substantive_gpu_results():
    gpu = row("a")
    gpu["extraction"]["skills"] = [{"text": "software testing"}]
    selected, counts = choose([gpu, row("a", provider="chatgpt")], exclude_empty_chat=True)
    assert selected["a"]["provider"] == "cloud-gpu"
    assert counts["empty_chat_extractions_deferred"] == 1


def test_long_supplier_locations_do_not_overflow_country_storage():
    from skillgap.market.llm_merge import country_value

    assert country_value("United States") == "United States"
    assert country_value("Location list: " + "x" * 101) is None


def test_surface_offsets_remain_correct_for_unicode_casefold_expansion():
    from skillgap.market.llm_merge import surface_spans

    text = "Straße İ Python and PYTHON."
    assert [text[a:b] for a, b in surface_spans(text, "Python")] == ["Python", "PYTHON"]


def test_reporting_vocabulary_keeps_known_skills_and_recurring_discoveries():
    from skillgap.market.llm_merge import reporting_terms

    terms = [{"id": "known"}, {"id": "llm-once"}, {"id": "llm-repeat"}]
    assert reporting_terms(terms, {"llm-once": 1, "llm-repeat": 3}) == [terms[0], terms[2]]
