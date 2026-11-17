"""Plain-language summary of a curriculum gap report, with every number checked against it.

Same contract as the trend explanations: each number or label is a fact with a source path into the
gap report, the validator re-reads and re-formats every fact, and a sentence may not contain a
digit that no fact accounts for. It proves the text agrees with the report; it does not prove the
report is right (that depends on the outlines, the dictionary and the market data).
"""

from typing import Any

from skillgap.market.explanations import (
    ROLE_LABELS,
    ExplanationError,
    FactBuilder,
    lookup_path,
    validate_explanation,
)


def _resolve(report: dict[str, Any], source: str) -> Any:
    """Paths into the report, plus a few derived values: `derived:<name>`."""
    if not source.startswith("derived:"):
        return lookup_path(report, source)
    name = source.removeprefix("derived:")
    market = report["market"]
    if name == "scope":
        role = ROLE_LABELS.get(market.get("role") or "", "")
        place = f" in {market['country']}" if market.get("country") else ""
        return f"{role + ' ' if role else 'tech '}job postings{place}"
    if name == "rare_count":
        return len(report["taught_rarely_named"])
    raise KeyError(source)


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def explain_gap(gap: dict[str, Any]) -> dict[str, Any]:
    b = FactBuilder(gap, _resolve)
    scope = b.fact("scope", "derived:scope", "label")
    period = b.fact("period", "market.period", "period")
    programme = b.fact("programme", "programme.programme", "label")
    top_n = b.fact("top_n", "coverage.top_n", "count")
    covered = b.fact("covered", "coverage.covered", "count")
    covered_pct = b.fact("covered_pct", "coverage.covered_pct", "pct")
    b.say(
        "Of the {top_n} skills most often named in {scope} in {period}, {covered} are named in "
        "the {programme} course outlines ({covered_pct}).",
        {"top_n": top_n, "scope": scope, "period": period, "covered": covered,
         "programme": programme, "covered_pct": covered_pct},
    )

    gaps = [item for item in gap["skills"] if item["status"] == "gap"]
    gap_count = b.fact("gaps", "coverage.gaps", "count")
    if gaps:
        top = gaps[:3]
        keys: dict[str, str | None] = {"gaps": gap_count}
        parts = []
        for index, item in enumerate(top):
            base = f"skills[{item['skill_id']}]"
            keys[f"n{index}"] = b.fact(f"gap_name_{index}", f"{base}.name", "label")
            keys[f"s{index}"] = b.fact(f"gap_share_{index}", f"{base}.share_pct", "pct")
            parts.append(f"{{n{index}}} ({{s{index}}})")
        b.say(
            "{gaps} of these skills are not named in any outline; the most common are "
            + _join(parts) + ".", keys,
        )
        rising = [
            item for item in gaps
            if item["comparison_state"] == "comparable"
            and (item["change_percentage_points"] or 0) >= 0.05
        ]
        if rising:
            best = max(rising, key=lambda item: item["change_percentage_points"])
            base = f"skills[{best['skill_id']}]"
            b.say(
                "{name} is not named in the outlines and its share rose {points} percentage "
                "points since the previous month, to {share}.",
                {"name": b.fact("rise_name", f"{base}.name", "label"),
                 "points": b.fact("rise_points", f"{base}.change_percentage_points", "pp"),
                 "share": b.fact("rise_share", f"{base}.share_pct", "pct")},
            )
    elif gap["coverage"]["top_n"]:
        b.say("Every one of these skills is named in at least one outline.", {})

    if gap["coverage"]["related"]:
        b.say(
            "{related} more are not named but are close to topics the outlines cover; they are "
            "listed for review and are not counted as covered.",
            {"related": b.fact("related", "coverage.related", "count")},
        )

    rare = gap["taught_rarely_named"]
    if rare:
        examples = [item for item in rare if item["share_pct"] is not None][:2]
        keys = {
            "n": b.fact("rare_count", "derived:rare_count", "count"),
            "pct": b.fact("rare_pct", "rare_share_pct", "pct"),
        }
        text = "{n} skills the outlines do name appear in fewer than {pct} of postings"
        if examples:
            parts = []
            for index, item in enumerate(examples):
                base = f"taught_rarely_named[{item['skill_id']}]"
                keys[f"a{index}"] = b.fact(f"rare_name_{index}", f"{base}.name", "label")
                keys[f"b{index}"] = b.fact(f"rare_share_{index}", f"{base}.share_pct", "pct")
                parts.append(f"{{a{index}}} ({{b{index}}})")
            text += ", for example " + _join(parts)
        b.say(text + ".", keys)

    explanation = {
        "sentences": b.sentences, "facts": b.facts, "caveats": list(gap["limitations"]),
        "source_kind": gap["source_kind"],
    }
    problems = validate_explanation(explanation, gap, _resolve)
    if problems:
        raise ExplanationError("; ".join(problems))
    explanation["validated"] = True
    return explanation
