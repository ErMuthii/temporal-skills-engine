"""Plain-language explanations of a skill's trend, with every number traceable to the report.

Sentences are deterministic templates. Each number or label is a *fact* that records where in the
trend report it came from. `validate_explanation` re-reads every fact from the report, re-formats
it, and then checks that removing the facts from a sentence leaves no digit behind. The same check
can gate prose written by any other component, because it only needs the allowed facts.

This proves that the text agrees with the report. It does not prove the report itself is right:
that depends on the corpus, the role rules and the extraction method.
"""

import re
from collections.abc import Callable
from datetime import date
from typing import Any

ROLE_LABELS = {
    "software_engineering": "software engineering",
    "data_ai": "data and AI",
    "infrastructure": "infrastructure",
    "cybersecurity": "cybersecurity",
    "quality_assurance": "quality assurance",
    "mobile_development": "mobile development",
}
CAVEATS = [
    "A mention means the skill's name appears in a posting's description; it does not show that "
    "the employer requires it.",
    "Percentages count distinct postings, not vacancies, hires or all jobs worldwide.",
    "These results describe this dataset only and depend on how well the skill dictionary "
    "recognises names.",
]


class ExplanationError(Exception):
    """The generated explanation did not match the report; it must not be shown."""


def _period_label(value: Any) -> str:
    year, month = str(value).split("-")
    return f"{date(int(year), int(month), 1):%B %Y}"


FORMATTERS: dict[str, Callable[[Any], str]] = {
    "count": lambda value: f"{int(value):,}",
    "pct": lambda value: f"{float(value):.2f}%",
    "pp": lambda value: f"{abs(float(value)):.2f}",
    "rel": lambda value: f"{abs(float(value)):.1f}%",
    "rank": lambda value: f"{int(value):,}",
    "period": _period_label,
    "direction": lambda value: "up" if value > 0 else ("down" if value < 0 else "unchanged"),
    "change_noun": lambda value: "increase" if value > 0 else "decrease",
    "label": str,
}


def _select(items: list[dict[str, Any]], key: str) -> dict[str, Any]:
    for item in items:
        if key in (item.get("skill_id"), item.get("period")):
            return item
    raise KeyError(key)


def _lookup(report: dict[str, Any], path: str) -> Any:
    """Resolve e.g. `skills[skill:python].periods[2026-09].share_pct` against the report."""
    current: Any = report
    for segment in path.split("."):
        match = re.fullmatch(r"([a-z_]+)(?:\[(.+)\])?", segment)
        if match is None:
            raise KeyError(path)
        current = current[match.group(1)]
        if match.group(2) is not None:
            current = _select(current, match.group(2))
    return current


def _periods(report: dict[str, Any], skill_id: str) -> list[dict[str, Any]]:
    skill = _select(report["skills"], skill_id)
    result: list[dict[str, Any]] = skill["periods"]
    return result


def _derived(report: dict[str, Any], source: str) -> Any:
    """Values computed from the report; `derived:<name>|<skill id>|<period>`."""
    name, skill_id, period = (source.removeprefix("derived:").split("|") + ["", ""])[:3]
    rows = _periods(report, skill_id) if skill_id else []
    complete = [row for row in rows if row["share_pct"] is not None]
    if name == "rank":
        counts = [
            _select(skill["periods"], period)["postings_mentioning_skill"]
            for skill in report["skills"]
        ]
        mine = _select(rows, period)["postings_mentioning_skill"]
        return 1 + sum(count > mine for count in counts)
    if name == "ranked_count":
        return sum(
            _select(skill["periods"], period)["postings_mentioning_skill"] > 0
            for skill in report["skills"]
        )
    if name == "latest_complete":
        return complete[-1]["period"]
    if name == "first_complete":
        return complete[0]["period"]
    if name == "share_min":
        return min(row["share_pct"] for row in complete)
    if name == "share_max":
        return max(row["share_pct"] for row in complete)
    if name == "span_pp":
        return complete[-1]["share_pct"] - complete[0]["share_pct"]
    if name == "scope":
        filters = report["filters"]
        role = ROLE_LABELS.get(filters.get("role") or "", "")
        country = filters.get("country")
        place = (
            "" if not country
            else " with an unknown country" if country == "Unknown" else f" in {country}"
        )
        return f"{role + ' ' if role else 'tech '}postings{place}"
    raise KeyError(source)


def _value(report: dict[str, Any], source: str) -> Any:
    return _derived(report, source) if source.startswith("derived:") else _lookup(report, source)


class _Builder:
    def __init__(
        self,
        report: dict[str, Any],
        resolver: Callable[[dict[str, Any], str], Any] | None = None,
    ) -> None:
        self.report = report
        self.resolver = resolver
        self.facts: dict[str, dict[str, str]] = {}
        self.sentences: list[dict[str, Any]] = []

    def fact(self, key: str, source: str, fmt: str) -> str | None:
        value = (self.resolver or _value)(self.report, source)
        if value is None:
            return None
        self.facts[key] = {"source": source, "format": fmt, "rendered": FORMATTERS[fmt](value)}
        return key

    def say(self, template: str, keys: dict[str, str | None]) -> None:
        if any(key is None for key in keys.values()):
            return  # a needed value is withheld, so the sentence is not written
        used = [key for key in keys.values() if key is not None]
        self.sentences.append({
            "text": template.format(**{name: self.facts[key]["rendered"]
                                       for name, key in keys.items() if key is not None}),
            "facts": used,
        })


def _scope_phrase(builder: _Builder) -> str | None:
    return builder.fact("scope", "derived:scope", "label")


def explain_skill(
    report: dict[str, Any], skill_id: str, period: str | None = None
) -> dict[str, Any]:
    """Build an explanation for one skill; raises ValueError for an unknown skill or period."""
    try:
        skill = _select(report["skills"], skill_id)
    except KeyError as error:
        raise ValueError("Skill is not in this report") from error
    complete = [row["period"] for row in skill["periods"] if row["share_pct"] is not None]
    if period is None:
        period = complete[-1] if complete else report["periods"][-1]["period"]
    if period not in {row["period"] for row in report["periods"]}:
        raise ValueError("Period is not in this report")
    b = _Builder(report)
    name = b.fact("skill", f"skills[{skill_id}].name", "label")
    scope = _scope_phrase(b)
    when = b.fact("period_current", f"periods[{period}].period", "period")
    base = f"skills[{skill_id}].periods[{period}]"

    count = b.fact("count", f"{base}.postings_mentioning_skill", "count")
    total = b.fact("total", f"{base}.total_postings", "count")
    share = b.fact("share", f"{base}.share_pct", "pct")
    period_row = _select(report["periods"], period)

    if share is None:
        processed = b.fact("processed", f"periods[{period}].processed_postings", "count")
        b.say(
            "Percentages for {when} are withheld because extraction has covered only "
            "{processed} of {total} postings in this view.",
            {"when": when, "processed": processed, "total": total},
        )
    else:
        b.say(
            "In {when}, {name} was mentioned in {count} of {total} {scope} ({share}).",
            {"when": when, "name": name, "count": count, "total": total, "scope": scope,
             "share": share},
        )

    order = [row["period"] for row in report["periods"]]
    index = order.index(period)
    if share is not None and index > 0:
        before = order[index - 1]
        before_label = b.fact("before", f"periods[{before}].period", "period")
        state = _select(skill["periods"], period)["comparison_state"]
        if state == "comparable":
            move = b.fact("direction", f"{base}.change_percentage_points", "direction")
            points = b.fact("points", f"{base}.change_percentage_points", "pp")
            before_share = b.fact(
                "before_share", f"skills[{skill_id}].periods[{before}].share_pct", "pct"
            )
            relative = _select(skill["periods"], period)["relative_change_pct"]
            rel_text = b.fact("relative", f"{base}.relative_change_pct", "rel")
            moved = _select(skill["periods"], period)["change_percentage_points"]
            if moved == 0 or FORMATTERS["pp"](moved) == "0.00":
                b.say("That is unchanged from {before} ({before_share}) to two decimal places.",
                      {"before": before_label, "before_share": before_share})
            else:
                tail = ""
                keys: dict[str, str | None] = {
                    "move": move, "points": points, "before": before_label,
                    "before_share": before_share,
                }
                if relative is not None and FORMATTERS["rel"](relative) != "0.0%":
                    tail = ", a relative {rel_move} of {relative}"
                    keys["relative"] = rel_text
                    keys["rel_move"] = b.fact(
                        "rel_noun", f"{base}.relative_change_pct", "change_noun"
                    )
                b.say("That is {move} {points} percentage points from {before} "
                      "({before_share})" + tail + ".", keys)
        else:
            before_row = _select(report["periods"], before)
            minimum = b.fact("minimum", "minimum_comparison_sample", "count")
            if before_row["processed_postings"] < before_row["total_postings"]:
                b.say("No change from {before} is reported because extraction for {before} "
                      "was incomplete.", {"before": before_label})
            elif period_row["total_postings"] < report["minimum_comparison_sample"]:
                b.say("No change from {before} is reported because {when} has only {total} "
                      "postings in this view, below the {minimum} needed.",
                      {"before": before_label, "when": when, "total": total, "minimum": minimum})
            elif before_row["total_postings"] < report["minimum_comparison_sample"]:
                prior_total = b.fact("prior_total", f"periods[{before}].total_postings", "count")
                b.say("No change from {before} is reported because {before} has only "
                      "{prior_total} postings in this view, below the {minimum} needed.",
                      {"before": before_label, "prior_total": prior_total, "minimum": minimum})
    elif share is not None:
        b.say("{when} is the first month in the data window, so there is no earlier month "
              "to compare with.", {"when": when})

    if len(complete) >= 2:
        first = b.fact("first", f"derived:first_complete|{skill_id}|", "period")
        last = b.fact("last", f"derived:latest_complete|{skill_id}|", "period")
        low = b.fact("low", f"derived:share_min|{skill_id}|", "pct")
        high = b.fact("high", f"derived:share_max|{skill_id}|", "pct")
        span = b.fact("span", f"derived:span_pp|{skill_id}|", "pp")
        span_direction = b.fact("span_direction", f"derived:span_pp|{skill_id}|", "direction")
        b.say("From {first} to {last}, its monthly share ranged from {low} to {high}, moving "
              "{span_direction} {span} percentage points overall.",
              {"first": first, "last": last, "low": low, "high": high,
               "span_direction": span_direction, "span": span})
        if _value(report, f"derived:span_pp|{skill_id}|") == 0:
            b.sentences.pop()

    if share is not None:
        rank = b.fact("rank", f"derived:rank|{skill_id}|{period}", "rank")
        ranked = b.fact("ranked", f"derived:ranked_count|{skill_id}|{period}", "count")
        b.say("By number of postings, {name} ranks {rank} of the {ranked} tracked skills "
              "mentioned in {when}.", {"name": name, "rank": rank, "ranked": ranked,
                                       "when": when})

    if report["processed_postings"] < report["total_postings"]:
        # Only worth saying when it changes how to read the numbers.
        processed_all = b.fact("processed_all", "processed_postings", "count")
        total_all = b.fact("total_all", "total_postings", "count")
        b.say("Extraction is still running for this view: {processed_all} of {total_all} "
              "postings have been processed.",
              {"processed_all": processed_all, "total_all": total_all})

    explanation = {
        "skill_id": skill_id,
        "name": skill["name"],
        "period": period,
        "sentences": b.sentences,
        "facts": b.facts,
        "caveats": CAVEATS,
        "definition": report["percentage_definition"],
        "source_version": report["source_version"],
        "taxonomy_version": report["extraction_config"].get("taxonomy_version"),
    }
    problems = validate_explanation(explanation, report)
    if problems:
        raise ExplanationError("; ".join(problems))
    explanation["validated"] = True
    return explanation


def _remove(text: str, rendered: str) -> str:
    pattern = rf"(?<![\w.,]){re.escape(rendered)}(?![\w]|[.,]\d)"
    return re.sub(pattern, "", text)


def validate_explanation(
    explanation: dict[str, Any],
    report: dict[str, Any],
    resolver: Callable[[dict[str, Any], str], Any] | None = None,
) -> list[str]:
    """Problems found; an empty list means every number and label matches the report."""
    problems: list[str] = []
    facts = explanation["facts"]
    for key, fact in facts.items():
        try:
            expected = FORMATTERS[fact["format"]]((resolver or _value)(report, fact["source"]))
        except (KeyError, ValueError, IndexError, TypeError):
            problems.append(f"fact '{key}' cannot be found in the report")
            continue
        if expected != fact["rendered"]:
            problems.append(
                f"fact '{key}' is '{fact['rendered']}' but the report gives '{expected}'"
            )
    for sentence in explanation["sentences"]:
        text = sentence["text"]
        for key in sentence["facts"]:
            if key not in facts:
                problems.append(f"sentence cites unknown fact '{key}'")
                continue
            if facts[key]["rendered"] not in text:
                problems.append(f"sentence does not contain its fact '{key}'")
        leftover = text
        known = [key for key in sentence["facts"] if key in facts]
        for key in sorted(known, key=lambda k: -len(facts[k]["rendered"])):
            leftover = _remove(leftover, facts[key]["rendered"])
        if re.search(r"\d", leftover):
            problems.append(f"sentence has a number not backed by a fact: {text!r}")
    return problems


# Public names for other explanation builders (for example the curriculum gap report).
FactBuilder = _Builder
lookup_path = _lookup
