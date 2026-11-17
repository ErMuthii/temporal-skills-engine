"""Local, resumable terminal workflow for blind human annotation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Literal

from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.ingestion.manifest import utc_now
from skillgap.preprocessing.models import StagedEmailAlertInput

InputFn = Callable[[str], str]


def _choice(prompt: str, allowed: set[str], input_fn: InputFn) -> str:
    while True:
        answer = input_fn(prompt).strip().lower()
        if answer in allowed:
            return answer
        print(f"Enter one of: {', '.join(sorted(allowed))}")


def _number(prompt: str, minimum: int, maximum: int, input_fn: InputFn) -> int:
    while True:
        answer = input_fn(prompt).strip()
        if answer.isdigit() and minimum <= int(answer) <= maximum:
            return int(answer)
        print(f"Enter a whole number from {minimum} to {maximum}.")


def _posting_date(input_fn: InputFn) -> date | None:
    while True:
        answer = input_fn("Explicit posting date in alert (YYYY-MM-DD; blank if unknown): ").strip()
        if not answer:
            return None
        try:
            return date.fromisoformat(answer)
        except ValueError:
            print("Enter a valid YYYY-MM-DD date or leave blank.")


def _collect_label(
    item: SampleItem,
    alert: StagedEmailAlertInput,
    *,
    input_fn: InputFn,
) -> AlertAnnotation | Literal[False]:
    """Return a saved decision, including deferral, or False for quit."""

    lines = alert.text.splitlines()
    print(f"\nSource message #{alert.source_message_index} | sent {alert.sent_at or 'unknown'}")
    print(f"Subject: {alert.subject}")
    print("Read the source independently; line numbers are 1-based and inclusive.\n")
    for line_number, line in enumerate(lines, start=1):
        print(f"{line_number:>4} | {line}")
    print()

    decision = _choice(
        "Decision [j=job alert, n=not a job, u=unclear, s=skip, q=quit]: ",
        {"j", "n", "u", "s", "q"},
        input_fn,
    )
    if decision == "s":
        return AlertAnnotation(
            message_key=item.message_key,
            source_content_hash=item.source_content_hash,
            annotated_at=utc_now().isoformat(),
            decision="deferred",
            vacancies=[],
        )
    if decision == "q":
        return False
    if decision != "j":
        return AlertAnnotation(
            message_key=item.message_key,
            source_content_hash=item.source_content_hash,
            annotated_at=utc_now().isoformat(),
            decision="not_job" if decision == "n" else "unclear",
            vacancies=[],
        )

    if not lines:
        raise ValueError("Cannot mark an empty alert as a job alert")
    count = _number("How many actual vacancies are in this alert? ", 1, len(lines), input_fn)
    vacancies: list[VacancyLabel] = []
    previous_end = 0
    for ordinal in range(1, count + 1):
        print(f"Vacancy {ordinal}/{count}")
        last_available = len(lines) - (count - ordinal)
        start = _number(
            "First source line for this role: ", previous_end + 1, last_available, input_fn
        )
        end = _number("Last source line for this role: ", start, last_available, input_fn)
        title = ""
        while not title:
            title = input_fn("Role title as supported by the alert: ").strip()
            if not title:
                print("A role title is required; use 'Unknown role' if the alert does not name it.")
        tech = _choice("Tech-role relevance [y=yes, n=no, u=unclear]: ", {"y", "n", "u"}, input_fn)
        scope = _choice(
            "Market scope [k=Kenya, r=remote open to Kenya, o=outside Kenya, u=unclear]: ",
            {"k", "r", "o", "u"},
            input_fn,
        )
        relevance: Literal["yes", "no", "unclear"]
        relevance = "yes" if tech == "y" else "no" if tech == "n" else "unclear"
        market_scope: Literal["kenya", "remote_eligible", "outside_kenya", "unclear"]
        market_scope = (
            "kenya"
            if scope == "k"
            else "remote_eligible"
            if scope == "r"
            else "outside_kenya"
            if scope == "o"
            else "unclear"
        )
        basis: Literal["explicit_in_role", "explicit_in_alert", "source_curation", "unknown"]
        if market_scope == "unclear":
            basis = "unknown"
        else:
            basis_choice = _choice(
                "Scope evidence [r=stated in role, a=stated in alert, c=source curation]: ",
                {"r", "a", "c"} if market_scope == "kenya" else {"r", "a"},
                input_fn,
            )
            basis = (
                "explicit_in_role"
                if basis_choice == "r"
                else "explicit_in_alert"
                if basis_choice == "a"
                else "source_curation"
            )
        posted_at = _posting_date(input_fn)
        vacancies.append(
            VacancyLabel(
                start_line=start,
                end_line=end,
                title=title,
                tech_relevance=relevance,
                market_scope=market_scope,
                market_scope_basis=basis,
                posting_date=posted_at,
                posting_date_basis="explicit_in_alert" if posted_at else "unknown",
            )
        )
        previous_end = end

    return AlertAnnotation(
        message_key=item.message_key,
        source_content_hash=item.source_content_hash,
        annotated_at=utc_now().isoformat(),
        decision="job_alert",
        vacancies=vacancies,
    )


def review_next(
    alerts_path: Path,
    sample_path: Path,
    labels_path: Path,
    *,
    max_items: int = 1,
    message_key: str | None = None,
    stratum: Literal["fallback", "explicit_multi", "explicit_single"] | None = None,
    replace: bool = False,
    input_fn: InputFn = input,
) -> dict[str, int]:
    """Review sampled alerts and atomically save after each completed judgement."""

    if max_items < 1:
        raise ValueError("max_items must be at least 1")
    if labels_path.resolve() in {alerts_path.resolve(), sample_path.resolve()}:
        raise ValueError("labels output must differ from source files")

    sample = read_jsonl(sample_path, SampleItem)
    if len({item.message_key for item in sample}) != len(sample):
        raise ValueError("Sample contains duplicate message keys")
    labels = read_jsonl(labels_path, AlertAnnotation) if labels_path.exists() else []
    by_label = {label.message_key: label for label in labels}
    if len(by_label) != len(labels):
        raise ValueError("Labels file contains duplicate message keys")

    eligible = [item for item in sample if stratum is None or item.stratum == stratum]
    if message_key:
        selected = [item for item in sample if item.message_key == message_key]
        if not selected:
            raise ValueError("Requested message key is absent from the sample")
        if stratum is not None and selected[0].stratum != stratum:
            raise ValueError("Requested message key is outside the selected stratum")
        if message_key in by_label and not replace:
            raise ValueError("This alert is already labelled; use --replace to revise it")
    else:
        selected = [item for item in eligible if item.message_key not in by_label][:max_items]

    wanted = {item.message_key for item in selected}
    alerts = {
        alert.message_key: alert
        for alert in read_jsonl(alerts_path, StagedEmailAlertInput)
        if alert.message_key in wanted
    }
    completed = 0
    deferred = 0
    for item in selected:
        alert = alerts.get(item.message_key)
        if alert is None or alert.content_hash != item.source_content_hash:
            raise ValueError("Sample source is missing or changed; regenerate the sample")
        result = _collect_label(item, alert, input_fn=input_fn)
        if result is False:
            break
        by_label[item.message_key] = result
        write_jsonl(labels_path, list(by_label.values()))
        if result.decision == "deferred":
            deferred += 1
            print("Alert deferred. Revisit it later with --message-key and --replace.")
        else:
            completed += 1
            print("Label saved.")

    completed_keys = {key for key, label in by_label.items() if label.decision != "deferred"}
    return {
        "sampled": len(sample),
        "completed_this_run": completed,
        "deferred_this_run": deferred,
        "total_labelled": len(completed_keys),
        "total_deferred": sum(label.decision == "deferred" for label in by_label.values()),
        "remaining": len(sample) - len(completed_keys & {item.message_key for item in sample}),
        "remaining_in_filter": sum(item.message_key not in by_label for item in eligible),
    }
