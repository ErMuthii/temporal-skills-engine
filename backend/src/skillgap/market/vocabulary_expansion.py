"""Open-vocabulary candidates for the next taxonomy: harvest, count, triage and record.

`harvest` runs the pinned local GLiNER model over a stratified training-side sample and keeps
every span it proposes, so later stages can compare them with any vocabulary. Evaluation
postings are excluded by key and text hash before any text is read. Nothing here changes the
active taxonomy; promotion still builds a new immutable version from recorded decisions.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select

from skillgap.annotation.suggestions import propose_spans
from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_discovery import LiteralMatcher
from skillgap.market.candidate_promotion import BASE_VOCABULARY, build_vocabulary, load_kinds
from skillgap.market.candidate_review import load_discovery
from skillgap.market.corpus import digest_json, iter_corpus_records, verified_corpus_manifest
from skillgap.market.silver_labels import load_excluded, select_postings

HARVEST_VERSION = "open-vocabulary-harvest/v1"
# Wider than the extraction labels so certifications, methodologies and concepts surface too.
HARVEST_LABELS = [
    "technical skill",
    "software tool",
    "programming language",
    "framework or library",
    "database",
    "cloud platform",
    "certification",
    "methodology",
    "technical concept",
]
HARVEST_THRESHOLD = 0.4
MAX_CHARS = 20_000
HARVEST_VERSION_FINE_TUNED = "open-vocabulary-harvest/v2-fine-tuned"
FINE_TUNED_LABEL = "technical skill"
FINE_TUNED_WINDOW = 120


def harvest(
    corpus_dir: Path,
    exclude_sample_dirs: list[Path],
    output_root: Path,
    *,
    count: int,
    seed: str,
    predictor: Any = None,
    model_path: Path | None = None,
    labels: list[str] | None = None,
) -> Path:
    """Resumable: each posting's spans are appended once, keyed by posting.

    With `model_path`, a locally fine-tuned GLiNER (for example the single-label extractor)
    replaces the pinned base model; it reads 120-word windows, as it was trained.
    """
    from skillgap.extraction.engine import MODEL_REVISION, _load_model

    harvest_labels = labels or ([FINE_TUNED_LABEL] if model_path else HARVEST_LABELS)
    manifest = verified_corpus_manifest(corpus_dir)
    excluded = load_excluded(exclude_sample_dirs, manifest["corpus_id"])
    selected, quotas, skipped = select_postings(
        corpus_dir, manifest, count, seed, MAX_CHARS, excluded
    )
    identity = {
        "version": HARVEST_VERSION,
        "corpus_id": manifest["corpus_id"],
        "postings_sha256": manifest["postings_sha256"],
        "count": count,
        "seed": seed,
        "labels": harvest_labels,
        "threshold": HARVEST_THRESHOLD,
        "model_revision": "injected" if predictor else MODEL_REVISION,
        "excluded_sample_ids": sorted(excluded.sample_ids),
    }
    if model_path is not None:
        weights = model_path / "pytorch_model.bin"
        identity.update({
            "version": HARVEST_VERSION_FINE_TUNED,
            "model_revision": "injected" if predictor else "fine-tuned",
            "model_name": model_path.name,
            "weights_sha256": sha256_file(weights) if weights.exists() else None,
        })
    output_dir = output_root / "harvest" / digest_json(identity)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    if manifest_path.exists():
        if json.loads(manifest_path.read_text(encoding="utf-8"))["identity"] != identity:
            raise ValueError("Existing harvest belongs to another configuration")
    else:
        manifest_path.write_text(json.dumps({
            "identity": identity, "quotas": quotas, "skipped": skipped,
            "selected": len(selected), "completed": False,
        }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    spans_path = output_dir / "spans.jsonl"
    done: set[str] = set()
    if spans_path.exists():
        with spans_path.open(encoding="utf-8") as handle:
            done = {json.loads(line)["posting_key"] for line in handle if line.strip()}
    if predictor is None and model_path is not None:
        predictor = windowed(fine_tuned_predictor(model_path, harvest_labels))
    elif predictor is None:
        model = _load_model()

        def predictor(chunk: str) -> list[dict[str, Any]]:
            result: list[dict[str, Any]] = model.predict_entities(
                chunk, harvest_labels, threshold=HARVEST_THRESHOLD
            )
            return result

    started = time.monotonic()
    pending = [posting for posting in selected if posting.posting_key not in done]
    with spans_path.open("a", encoding="utf-8") as handle:
        for index, posting in enumerate(pending, start=1):
            spans, _ = propose_spans(
                posting.description_text, predictor,
                threshold=HARVEST_THRESHOLD, include_vocabulary=False,
            )
            handle.write(json.dumps({
                "posting_key": posting.posting_key,
                "role_family": posting.role_family,
                "period": posting.posted_at.strftime("%Y-%m"),
                "spans": [
                    {"surface": span.surface, "label": span.entity_label,
                     "score": round(span.model_score or 0, 4)}
                    for span in spans
                ],
            }, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            if index % 25 == 0 or index == len(pending):
                rate = index / max(time.monotonic() - started, 1e-9)
                print(
                    f"harvest {len(done) + index}/{len(selected)} postings "
                    f"({rate * 60:.0f}/min, ~{(len(pending) - index) / rate / 60:.0f} min left)",
                    file=sys.stderr, flush=True,
                )
    with spans_path.open(encoding="utf-8") as handle:
        keys = [json.loads(line)["posting_key"] for line in handle if line.strip()]
    if sorted(keys) != sorted(posting.posting_key for posting in selected):
        raise ValueError("Harvest spans do not match the selected sample")
    stored = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_path.write_text(
        json.dumps({**stored, "completed": True}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output_dir


def fine_tuned_predictor(model_path: Path, labels: list[str]) -> Any:
    """Load a locally saved GLiNER checkpoint without contacting the Hub."""
    from skillgap.market.extractor_train import prefer_local_model_cache

    prefer_local_model_cache()
    try:
        gliner = importlib.import_module("gliner")
    except ImportError as error:
        raise ValueError("Install the suggestions extra to run a GLiNER model") from error
    model = gliner.GLiNER.from_pretrained(str(model_path), local_files_only=True)
    model.eval()

    def predict(chunk: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = model.predict_entities(
            chunk, labels, threshold=HARVEST_THRESHOLD
        )
        return result

    return predict


def windowed(predict: Any, words_per_window: int = FINE_TUNED_WINDOW) -> Any:
    """Run a predictor over shorter word windows and shift its offsets back into the chunk."""

    def run(chunk: str) -> list[dict[str, Any]]:
        words = list(re.finditer(r"\S+", chunk))
        rows: list[dict[str, Any]] = []
        for index in range(0, len(words), words_per_window):
            part = words[index:index + words_per_window]
            start, end = part[0].start(), part[-1].end()
            for entity in predict(chunk[start:end]):
                rows.append({**entity, "start": entity["start"] + start,
                             "end": entity["end"] + start})
        return rows

    return run


DISCOVERY_VERSION = "open-vocabulary-discovery/v1"
MIN_POSTINGS = 20
# Never skills on their own, whatever a model proposed; Groq triage judges everything else.
GENERIC = frozenset({
    "ability", "analysis", "analytics", "application", "applications", "architecture",
    "automation", "cloud", "code", "coding", "computer science", "data", "design",
    "development", "engineering", "experience", "information technology", "infrastructure",
    "integration", "it", "knowledge", "management", "operations", "performance", "platform",
    "platforms", "programming", "security", "services", "skills", "software", "solutions",
    "support", "system", "systems", "technologies", "technology", "testing", "tools",
})
ROLE_WORDS = frozenset({
    "administrator", "administrators", "analyst", "analysts", "architect", "architects",
    "consultant", "consultants", "designer", "designers", "developer", "developers",
    "director", "engineer", "engineers", "intern", "lead", "manager", "managers", "officer",
    "scientist", "scientists", "specialist", "specialists", "technician", "technicians",
})
STRIP = " \t\n.,;:()[]{}\"'*•"
# Requirement phrasing ("hands-on experience", "strong skills") rather than a named skill.
PHRASING = frozenset({
    "ability", "abilities", "bachelor", "bachelor's", "bachelor’s", "clearance", "deep",
    "degree", "degrees", "excellent", "experience", "expertise", "hands", "knowledge", "master",
    "master's", "master’s", "phd", "preferred", "proficiency", "proven", "qualification",
    "qualifications", "skill", "skills", "strong", "understanding", "working", "years",
})
# GLiNER labels that name a product rather than an idea; ordinary words need one of these.
PRODUCT_LABELS = frozenset({
    "software tool", "programming language", "framework or library", "database",
    "cloud platform",
})
ENGLISH_WORDS = Path("/usr/share/dict/words")


def common_words(path: Path = ENGLISH_WORDS) -> frozenset[str]:
    """Lowercase dictionary entries; proper nouns such as Kafka are capitalised and skipped."""
    if not path.exists():
        return frozenset()
    with path.open(encoding="utf-8") as handle:
        return frozenset(word.strip() for word in handle if word.strip().islower())


def clean_surface(surface: str) -> str | None:
    """A model or label surface worth counting, or None for shapes that are never terms."""
    text = " ".join(surface.split()).strip(STRIP)
    words = text.split()
    if not 2 <= len(text) <= 50 or not words or len(words) > 5:
        return None
    if not re.search(r"[A-Za-z]", text) or text.casefold() in GENERIC:
        return None
    if words[-1].casefold() in ROLE_WORDS and not re.search(r"\d", text):
        return None
    if any(word in PHRASING for word in re.split(r"[\s-]+", text.casefold())):
        return None
    return text


def group_key(surface: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", surface.casefold()).split())


def distinctive(surface: str) -> bool:
    """One-word names need a capital, digit or symbol somewhere to count as a name."""
    return len(re.split(r"[\s-]+", surface)) > 1 or bool(re.search(r"[A-Z0-9+#./]", surface))


def silver_split(posting_key: str) -> str:
    """Even keys feed discovery; odd keys stay unseen so coverage can be measured fairly."""
    return "discovery" if int(posting_key[-1], 16) % 2 == 0 else "measurement"


def _silver_rows(silver_root: Path) -> list[tuple[str, list[str]]]:
    rows: list[tuple[str, list[str]]] = []
    for path in sorted(silver_root.glob("*/labels.jsonl")):
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    if row.get("technical_role"):
                        rows.append((
                            row["posting_key"],
                            [mention["surface"] for mention in row.get("mentions", [])],
                        ))
    return rows


def vocabulary_labels(vocabulary: TechnologyVocabulary) -> dict[str, str]:
    return {
        group_key(label): term.id
        for term in vocabulary.terms
        for label in (term.name, *term.aliases)
    }


def collect_surfaces(
    harvest_rows: list[dict[str, Any]],
    silver_rows: list[tuple[str, list[str]]],
    onet_rows: list[dict[str, Any]],
    known: dict[str, str],
    words: frozenset[str] = frozenset(),
) -> dict[str, dict[str, Any]]:
    """Group untracked surfaces by spelling-insensitive key, folding plurals into singulars.

    A group survives when it looks like a name (`distinctive`), was seen in at least two
    sampled postings or came from an LLM label or O*NET, and, if it is an ordinary English word,
    GLiNER mostly called it a product rather than an idea.
    """
    groups: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "surfaces": Counter(), "sample_postings": 0, "labels": Counter(),
        "sources": Counter(),
    })

    def add(surface: str, source: str, label: str | None = None) -> str | None:
        text = clean_surface(surface)
        if text is None or group_key(text) in known:
            return None
        group = groups[group_key(text)]
        group["surfaces"][text] += 1
        group["sources"][source] += 1
        if label:
            group["labels"][label] += 1
        return group_key(text)

    for row in harvest_rows:
        seen = {add(span["surface"], "gliner", span["label"]) for span in row["spans"]}
        for key in seen - {None}:
            groups[str(key)]["sample_postings"] += 1
    for posting_key, surfaces in silver_rows:
        if silver_split(posting_key) == "discovery":
            for surface in surfaces:
                add(surface, "silver")
    for row in onet_rows:
        add(row["example"], "onet")
    for key in sorted(groups, key=len, reverse=True):
        singular = key[:-1]
        if key.endswith("s") and len(key) > 3 and singular in known:
            del groups[key]
        elif key.endswith("s") and len(key) > 3 and singular in groups:
            target = groups[singular]
            for field in ("surfaces", "labels", "sources"):
                target[field].update(groups[key][field])
            target["sample_postings"] += groups[key]["sample_postings"]
            del groups[key]
    def keep(key: str, group: dict[str, Any]) -> bool:
        if not any(distinctive(surface) for surface in group["surfaces"]):
            return False
        vouched = group["sources"]["silver"] > 0 or group["sources"]["onet"] > 0
        if group["sample_postings"] < 2 and not vouched:
            return False
        if key in words and not vouched:
            product = sum(group["labels"][label] for label in PRODUCT_LABELS)
            return bool(product * 2 > sum(group["labels"].values()))
        return True

    return {key: group for key, group in groups.items() if keep(key, group)}


def _variants(surfaces: Counter[str]) -> tuple[str, list[str]]:
    """The most common spelling names the candidate; other spellings become aliases."""
    by_fold: dict[str, Counter[str]] = defaultdict(Counter)
    for surface, total in surfaces.items():
        by_fold[surface.casefold()][surface] += total
    ranked = sorted(
        ((spellings.most_common(1)[0][0], sum(spellings.values()))
         for spellings in by_fold.values()),
        key=lambda item: (-item[1], item[0]),
    )
    names = [name for name, _ in ranked]
    return names[0], names[1:4]


def count_candidates(
    corpus_dir: Path,
    manifest: dict[str, Any],
    groups: dict[str, dict[str, Any]],
    excluded_keys: set[str],
    excluded_hashes: set[str],
) -> tuple[list[dict[str, Any]], int, int]:
    """Distinct postings per candidate over the whole corpus, case-blind and exact-case."""
    patterns: list[str] = []
    owners: list[str] = []
    for key, group in groups.items():
        for surface in group["surfaces"]:
            patterns.append(surface)
            owners.append(key)
    matcher = LiteralMatcher(patterns)
    postings: Counter[str] = Counter()
    exact: Counter[str] = Counter()
    evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    scanned = skipped = 0
    for posting in iter_corpus_records(corpus_dir, manifest):
        if posting.posting_key in excluded_keys or posting.text_sha256 in excluded_hashes:
            skipped += 1
            continue
        scanned += 1
        text = posting.description_text
        hits: dict[str, tuple[int, int, bool]] = {}
        for index, (start, end) in matcher.find(text).items():
            is_exact = text[start:end] == patterns[index]
            previous = hits.get(owners[index])
            if previous is None or (is_exact and not previous[2]):
                hits[owners[index]] = (start, end, is_exact)
        for key, (start, end, is_exact) in hits.items():
            postings[key] += 1
            exact[key] += is_exact
            if len(evidence[key]) < 2:
                left, right = max(0, start - 80), min(len(text), end + 80)
                evidence[key].append({
                    "posting_key": posting.posting_key,
                    "surface": text[start:end],
                    "excerpt": " ".join(text[left:right].split()),
                })
        if scanned % 10_000 == 0:
            print(f"counted {scanned} postings", file=sys.stderr, flush=True)
    rows = []
    for key, group in groups.items():
        example, variants = _variants(group["surfaces"])
        rows.append({
            "candidate_id": "open:" + hashlib.sha256(key.encode()).hexdigest()[:16],
            "example": example,
            "variants": variants,
            "unique_postings": postings[key],
            "exact_case_postings": exact[key],
            "sample_postings": group["sample_postings"],
            "sources": dict(sorted(group["sources"].items())),
            "model_labels": [label for label, _ in group["labels"].most_common(3)],
            "evidence": evidence.get(key, []),
        })
    rows.sort(key=lambda row: (-row["unique_postings"], row["example"].casefold()))
    return rows, scanned, skipped


async def current_vocabulary(onet_root: Path) -> tuple[TechnologyVocabulary, list[dict[str, Any]]]:
    """The base plus O*NET decisions already made, and the O*NET rows still undecided."""
    from skillgap.database.models import MarketCandidateDecision
    from skillgap.database.session import SessionFactory

    run_id, _, candidates = load_discovery(onet_root)
    async with SessionFactory() as session:
        decisions = list(await session.scalars(
            select(MarketCandidateDecision)
            .where(MarketCandidateDecision.discovery_id == run_id)
        ))
    base = TechnologyVocabulary.model_validate_json(BASE_VOCABULARY.read_text(encoding="utf-8"))
    vocabulary, _ = build_vocabulary(base, candidates, decisions, run_id, load_kinds())
    decided = {row.candidate_id for row in decisions}
    undecided = [
        row for row in candidates
        if row["candidate_id"] not in decided and row["unique_postings"] >= MIN_POSTINGS
    ]
    return vocabulary, undecided


def discover(
    corpus_dir: Path,
    exclude_sample_dirs: list[Path],
    harvest_dir: Path,
    silver_root: Path,
    onet_root: Path,
    output_root: Path,
    *,
    min_postings: int = MIN_POSTINGS,
    vocabulary: TechnologyVocabulary | None = None,
    exclude_candidate_ids: set[str] | None = None,
) -> Path:
    """Count untracked candidates over the whole corpus.

    By default the known vocabulary is the base plus O*NET decisions. A vocabulary cycle passes
    the current promoted vocabulary instead, and the candidate IDs earlier runs already hold, so
    the new run can be promoted together with them.
    """
    manifest = verified_corpus_manifest(corpus_dir)
    excluded = load_excluded(exclude_sample_dirs, manifest["corpus_id"])
    harvest_manifest = json.loads((harvest_dir / "manifest.json").read_text(encoding="utf-8"))
    if not harvest_manifest.get("completed"):
        raise ValueError("Finish the harvest before discovery")
    with (harvest_dir / "spans.jsonl").open(encoding="utf-8") as handle:
        harvest_rows = [json.loads(line) for line in handle if line.strip()]
    if vocabulary is None:
        vocabulary, onet_rows = asyncio.run(current_vocabulary(onet_root))
    else:
        onet_rows = []
    silver_rows = _silver_rows(silver_root)
    groups = collect_surfaces(
        harvest_rows, silver_rows, onet_rows, vocabulary_labels(vocabulary), common_words()
    )
    print(f"counting {len(groups)} candidate groups", file=sys.stderr, flush=True)
    rows, scanned, skipped = count_candidates(
        corpus_dir, manifest, groups, excluded.keys, excluded.text_hashes
    )
    excluded_ids = exclude_candidate_ids or set()
    ranked = [row for row in rows if row["unique_postings"] >= min_postings
              and row["candidate_id"] not in excluded_ids]
    identity = {
        "version": DISCOVERY_VERSION,
        "corpus_id": manifest["corpus_id"],
        "postings_sha256": manifest["postings_sha256"],
        "harvest_id": harvest_dir.name,
        "harvest_spans_sha256": sha256_file(harvest_dir / "spans.jsonl"),
        "silver_labels_sha256": sorted(
            sha256_file(path) for path in silver_root.glob("*/labels.jsonl")
        ),
        "onet_discovery_id": load_discovery(onet_root)[0],
        "known_vocabulary_version": vocabulary.version,
        "excluded_sample_ids": sorted(excluded.sample_ids),
        "english_words_sha256": sha256_file(ENGLISH_WORDS) if ENGLISH_WORDS.exists() else None,
        "min_postings": min_postings,
        "limit": None,
    }
    if exclude_candidate_ids is not None:
        identity["excluded_candidate_ids_sha256"] = digest_json(sorted(excluded_ids))
    output_dir = output_root / "discovery" / digest_json(identity)
    ranked_path = output_dir / "ranked.jsonl"
    content = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in ranked)
    if output_dir.exists():
        if hashlib.sha256(content.encode()).hexdigest() != sha256_file(ranked_path):
            raise ValueError("Existing discovery artifact differs")
        return output_dir
    output_dir.mkdir(parents=True)
    ranked_path.write_text(content, encoding="utf-8")
    (output_dir / "manifest.json").write_text(json.dumps({
        "identity": identity,
        "ranked_sha256": sha256_file(ranked_path),
        "scanned_postings": scanned,
        "excluded_evaluation_postings": skipped,
        "candidate_groups": len(groups),
        "candidates_at_threshold": len(ranked),
        "warning": "Literal proposals from model spans; not verified skills or trends.",
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output_dir


def coverage(silver_root: Path, vocabularies: list[Path], split: str) -> dict[str, Any]:
    """Share of LLM-marked technical mentions whose exact surface a vocabulary names."""
    mentions = [
        surface for posting_key, surfaces in _silver_rows(silver_root)
        if split == "all" or silver_split(posting_key) == split
        for surface in surfaces
    ]
    result: dict[str, Any] = {"split": split, "mentions": len(mentions), "vocabularies": {}}
    for path in vocabularies:
        vocabulary = TechnologyVocabulary.model_validate_json(path.read_text(encoding="utf-8"))
        labels = vocabulary_labels(vocabulary)
        found = sum(group_key(" ".join(surface.split())) in labels for surface in mentions)
        result["vocabularies"][vocabulary.version] = {
            "terms": len(vocabulary.terms),
            "covered_pct": round(100 * found / max(len(mentions), 1), 1),
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("harvest", help="Run local GLiNER over a stratified sample")
    run.add_argument("--corpus", required=True, type=Path)
    run.add_argument("--exclude-sample-dir", action="append", type=Path, default=[])
    run.add_argument("--output-root", required=True, type=Path)
    run.add_argument("--count", type=int, default=5000)
    run.add_argument("--seed", default="vocabulary-expansion-v1")
    found = commands.add_parser("discover", help="Count untracked surfaces across the corpus")
    found.add_argument("--corpus", required=True, type=Path)
    found.add_argument("--exclude-sample-dir", action="append", type=Path, default=[])
    found.add_argument("--harvest", required=True, type=Path)
    found.add_argument("--silver-root", required=True, type=Path)
    found.add_argument("--onet-discovery-root", required=True, type=Path)
    found.add_argument("--output-root", required=True, type=Path)
    found.add_argument("--min-postings", type=int, default=MIN_POSTINGS)
    measure = commands.add_parser("measure", help="Silver-label coverage of taxonomy files")
    measure.add_argument("--silver-root", required=True, type=Path)
    measure.add_argument("--taxonomy", action="append", type=Path, required=True)
    measure.add_argument("--split", choices=["measurement", "discovery", "all"],
                         default="measurement")
    args = parser.parse_args()
    if args.command == "discover":
        folder = discover(
            args.corpus, args.exclude_sample_dir, args.harvest, args.silver_root,
            args.onet_discovery_root, args.output_root, min_postings=args.min_postings,
        )
        print((folder / "manifest.json").read_text(encoding="utf-8"))
        print(f"Ranked candidates at {folder}")
    elif args.command == "measure":
        print(json.dumps(coverage(args.silver_root, args.taxonomy, args.split), indent=2))
    elif args.command == "harvest":
        folder = harvest(
            args.corpus, args.exclude_sample_dir, args.output_root,
            count=args.count, seed=args.seed,
        )
        print(f"Harvested spans at {folder}")


if __name__ == "__main__":
    main()
