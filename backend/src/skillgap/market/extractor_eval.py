"""Score skill extractors against human gold labels with the project's metric helpers.

Only postings a human marked as technical roles are scored. Report numbers from the
untouched test sample only once, after all choices (model, threshold) are fixed on the
development sample: a threshold sweep run on the test sample would tune on it.
"""

import argparse
import hashlib
import importlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from skillgap.annotation.suggestions import ENTITY_LABELS
from skillgap.extraction.engine import extract
from skillgap.market.cloud_eval import _metrics, _ratio, _wilson
from skillgap.market.extractor_data import LABEL, WINDOW_WORDS, split_windows, tokenize
from skillgap.market.extractor_train import prefer_local_model_cache

Span = tuple[int, int]
LENIENT_IOU = 0.5


def load_gold(
    sample_dir: Path, review_file: Path, *, allow_partial: bool = False
) -> dict[str, dict[str, Any]]:
    """Technical postings with their text and human gold spans; stale labels are refused."""
    with (sample_dir / "sample.jsonl").open(encoding="utf-8") as handle:
        sample = {row["posting_key"]: row for row in map(json.loads, filter(str.strip, handle))}
    reviews: dict[str, dict[str, Any]] = {}
    if review_file.exists():
        with review_file.open(encoding="utf-8") as handle:
            for line in filter(str.strip, handle):
                row = json.loads(line)
                reviews[row["posting_key"]] = row
    if set(reviews) - set(sample):
        raise ValueError("Review file contains postings outside the sample")
    if not allow_partial and set(reviews) != set(sample):
        raise ValueError(
            f"Only {len(reviews)} of {len(sample)} postings are reviewed; "
            "finish the labels or pass --allow-partial for a clearly partial score"
        )
    gold: dict[str, dict[str, Any]] = {}
    for key, review in reviews.items():
        text = sample[key]["description_text"]
        if review["source_text_sha256"] != hashlib.sha256(text.encode()).hexdigest():
            raise ValueError("A review was made against different text; reload and relabel")
        if review["technical_role"] is True:
            gold[key] = {
                "text": text,
                "spans": {(m["start_char"], m["end_char"]) for m in review["gold_mentions"]},
            }
    return gold


def _iou(a: Span, b: Span) -> float:
    overlap = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    union = (a[1] - a[0]) + (b[1] - b[0]) - overlap
    return overlap / union if union else 0.0


def match_counts(predicted: set[Span], gold: set[Span], *, lenient: bool) -> tuple[int, int, int]:
    """True positives, false positives, false negatives for one posting."""
    if not lenient:
        tp = len(predicted & gold)
    else:  # one-to-one, best overlap first, so one prediction cannot satisfy two gold spans
        pairs = sorted(
            ((_iou(p, g), p, g) for p in predicted for g in gold if _iou(p, g) >= LENIENT_IOU),
            reverse=True,
        )
        used_p: set[Span] = set()
        used_g: set[Span] = set()
        for _, p, g in pairs:
            if p not in used_p and g not in used_g:
                used_p.add(p)
                used_g.add(g)
        tp = len(used_p)
    return tp, len(predicted) - tp, len(gold) - tp


def normalise_surface(surface: str) -> str:
    return " ".join(surface.lower().split())


def _skill_groups(text: str, spans: set[Span]) -> dict[str, set[Span]]:
    """Group a posting's mentions by surface, so each skill is one item however often it recurs."""
    groups: dict[str, set[Span]] = {}
    for span in spans:
        groups.setdefault(normalise_surface(text[span[0]:span[1]]), set()).add(span)
    return groups


def _match_groups(
    predicted: dict[str, set[Span]], gold: dict[str, set[Span]], *, lenient: bool
) -> int:
    """One-to-one skill matches: same surface, or (lenient) overlapping mentions with IoU >= 0.5."""
    pairs = []
    for p_surface, p_spans in predicted.items():
        for g_surface, g_spans in gold.items():
            if p_surface == g_surface:
                pairs.append((2.0, p_surface, g_surface))
            elif lenient:
                best = max(_iou(p, g) for p in p_spans for g in g_spans)
                if best >= LENIENT_IOU:
                    pairs.append((best, p_surface, g_surface))
    used_p: set[str] = set()
    used_g: set[str] = set()
    for _, p_surface, g_surface in sorted(pairs, reverse=True):
        if p_surface not in used_p and g_surface not in used_g:
            used_p.add(p_surface)
            used_g.add(g_surface)
    return len(used_p)


def skill_match_counts(
    text: str, predicted: set[Span], gold: set[Span], *, lenient: bool,
    out_of_scope: frozenset[str] = frozenset(),
) -> tuple[int, int, int]:
    """Like match_counts, but one item per distinct skill surface in the posting.

    Human gold labels each skill once, while an extractor marks every mention, and the human may
    have labelled a different occurrence. A predicted skill is right when it has the same surface
    as a gold skill (case and spacing ignored); lenient also accepts overlapping mentions
    (IoU >= 0.5), which covers boundary differences. Surfaces in `out_of_scope` are dropped from
    both sides, so they are neither rewarded nor penalised.
    """
    predicted_groups = {
        k: v for k, v in _skill_groups(text, predicted).items() if k not in out_of_scope
    }
    gold_groups = {k: v for k, v in _skill_groups(text, gold).items() if k not in out_of_scope}
    tp = _match_groups(predicted_groups, gold_groups, lenient=lenient)
    return tp, len(predicted_groups) - tp, len(gold_groups) - tp


def out_of_scope_found(
    text: str, predicted: set[Span], gold: set[Span], *, lenient: bool,
    out_of_scope: frozenset[str],
) -> tuple[int, int]:
    """How many of the human-labelled out-of-scope skills the extractor also found."""
    gold_groups = {k: v for k, v in _skill_groups(text, gold).items() if k in out_of_scope}
    found = _match_groups(_skill_groups(text, predicted), gold_groups, lenient=lenient)
    return found, len(gold_groups)


def load_scope_audit(path: Path) -> frozenset[str]:
    """Surfaces judged to be generic concepts rather than named tools or specific methods."""
    audit = json.loads(path.read_text(encoding="utf-8"))
    return frozenset(normalise_surface(surface) for surface in audit["generic_concept"])


def score(
    gold: dict[str, dict[str, Any]], predictions: dict[str, set[Span]],
    out_of_scope: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Span-level scores plus skill-level ones (one item per distinct skill per posting).

    With an `out_of_scope` set, also report skill-level scores that leave those surfaces out, and
    how many of them the extractor found, separately.
    """
    totals: Counter[str] = Counter()
    per_posting: list[Counter[str]] = []
    for key, item in gold.items():
        counts: Counter[str] = Counter()
        predicted = predictions.get(key, set())
        text, spans = item["text"], item["spans"]
        for name, lenient in (("exact", False), ("lenient", True)):
            tp, fp, fn = match_counts(predicted, spans, lenient=lenient)
            counts.update({f"{name}_tp": tp, f"{name}_fp": fp, f"{name}_fn": fn})
            tp, fp, fn = skill_match_counts(text, predicted, spans, lenient=lenient)
            counts.update({f"skill_{name}_tp": tp, f"skill_{name}_fp": fp, f"skill_{name}_fn": fn})
            if out_of_scope:
                tp, fp, fn = skill_match_counts(
                    text, predicted, spans, lenient=lenient, out_of_scope=out_of_scope
                )
                counts.update({f"scope_{name}_tp": tp, f"scope_{name}_fp": fp,
                               f"scope_{name}_fn": fn})
                found, total = out_of_scope_found(
                    text, predicted, spans, lenient=lenient, out_of_scope=out_of_scope
                )
                counts.update({f"concept_{name}_found": found, f"concept_{name}_total": total})
        totals.update(counts)
        per_posting.append(counts)
    result: dict[str, Any] = {
        "postings_scored": len(gold),
        "gold_spans": sum(len(item["spans"]) for item in gold.values()),
        "gold_skills": sum(
            len(_skill_groups(item["text"], item["spans"])) for item in gold.values()
        ),
        "exact_span": _metrics(totals, per_posting, "exact"),
        "lenient_span_iou_0.5": _metrics(totals, per_posting, "lenient"),
        "skill_exact": _metrics(totals, per_posting, "skill_exact"),
        "skill_lenient_iou_0.5": _metrics(totals, per_posting, "skill_lenient"),
    }
    if out_of_scope:
        result["gold_out_of_scope_skills"] = totals["concept_exact_total"]
        result["skill_in_scope_exact"] = _metrics(totals, per_posting, "scope_exact")
        result["skill_in_scope_lenient_iou_0.5"] = _metrics(totals, per_posting, "scope_lenient")
        result["out_of_scope_found"] = {
            mode: {
                "found": totals[f"concept_{mode}_found"], "total": totals[f"concept_{mode}_total"],
                "recall": _ratio(totals[f"concept_{mode}_found"], totals[f"concept_{mode}_total"]),
            }
            for mode in ("exact", "lenient")
        }
    return result


def dictionary_predictions(
    gold: dict[str, dict[str, Any]], *, coordination: bool = True
) -> dict[str, set[Span]]:
    return {
        key: {
            (m.start_char, m.end_char)
            for m in extract(item["text"], "dictionary", coordination=coordination).mentions
        }
        for key, item in gold.items()
    }


def coordination_only(
    gold: dict[str, dict[str, Any]],
    with_coordination: dict[str, set[Span]],
    without_coordination: dict[str, set[Span]],
) -> dict[str, Any]:
    """Precision of the spans that only coordination expansion produced (the ablation)."""
    counts: Counter[str] = Counter()
    for key, item in gold.items():
        added = with_coordination.get(key, set()) - without_coordination.get(key, set())
        spans = item["spans"]
        counts["count"] += len(added)
        counts["exact_tp"] += len(added & spans)
        counts["lenient_tp"] += match_counts(added, spans, lenient=True)[0]
    total = counts["count"]
    return {
        "count": total,
        "exact_tp": counts["exact_tp"],
        "lenient_tp": counts["lenient_tp"],
        "exact_precision": _ratio(counts["exact_tp"], total),
        "lenient_precision": _ratio(counts["lenient_tp"], total),
        "lenient_precision_wilson_95": _wilson(counts["lenient_tp"], total),
    }


def gliner_predictions(
    gold: dict[str, dict[str, Any]], model_path: str, labels: list[str], threshold: float,
    *, revision: str | None = None, model: Any = None,
) -> dict[str, set[Span]]:
    if model is None:
        prefer_local_model_cache()
        module = importlib.import_module("gliner")
        options: dict[str, Any] = {"revision": revision} if revision else {}
        model = module.GLiNER.from_pretrained(model_path, **options)
        model.eval()
    predictions: dict[str, set[Span]] = {}
    for key, item in gold.items():
        text = item["text"]
        tokens = tokenize(text)
        spans: set[Span] = set()
        for low, high in split_windows(len(tokens), [], WINDOW_WORDS):
            offset = tokens[low][1]
            chunk = text[offset:tokens[high - 1][2]]
            for entity in model.predict_entities(chunk, labels, threshold=threshold):
                spans.add((offset + entity["start"], offset + entity["end"]))
        predictions[key] = spans
    return predictions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-dir", required=True, type=Path)
    parser.add_argument("--review-file", type=Path)
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--dictionary", action="store_true", help="score the dictionary baseline")
    parser.add_argument("--gliner", action="append", default=[], metavar="NAME=PATH_OR_ID",
                        help="score a GLiNER model; repeatable")
    parser.add_argument("--revision", help="pinned revision for a hub model id")
    parser.add_argument("--thresholds", type=float, nargs="+", default=[0.5])
    parser.add_argument("--labels", choices=["single", "project"], default="single",
                        help="single: 'technical skill'; project: the project's five labels")
    parser.add_argument("--scope-audit", type=Path,
                        help="JSON listing generic-concept surfaces to score separately; defaults "
                             "to scope-audit.json in the sample folder when present")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    review = args.review_file or args.sample_dir / "human-reviews.jsonl"
    gold = load_gold(args.sample_dir, review, allow_partial=args.allow_partial)
    audit_path = args.scope_audit or args.sample_dir / "scope-audit.json"
    out_of_scope = load_scope_audit(audit_path) if audit_path.exists() else frozenset()
    results: dict[str, Any] = {"sample_dir": str(args.sample_dir), "partial": args.allow_partial,
                               "scope_audit": str(audit_path) if out_of_scope else None}
    if args.dictionary:
        with_coordination = dictionary_predictions(gold)
        without_coordination = dictionary_predictions(gold, coordination=False)
        results["dictionary"] = score(gold, with_coordination, out_of_scope)
        results["dictionary_without_coordination"] = score(
            gold, without_coordination, out_of_scope
        )
        results["coordination_spans"] = coordination_only(
            gold, with_coordination, without_coordination
        )
    labels = [LABEL] if args.labels == "single" else ENTITY_LABELS
    for spec in args.gliner:
        name, _, location = spec.partition("=")
        for threshold in args.thresholds:
            predictions = gliner_predictions(
                gold, location, labels, threshold,
                revision=args.revision if not Path(location).exists() else None,
            )
            results[f"{name}@{threshold}"] = score(gold, predictions, out_of_scope)
    text = json.dumps(results, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
