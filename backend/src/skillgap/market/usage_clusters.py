"""How postings use a skill: group the sentences that name it by their wording.

For one skill in one pathway, the sentence around a sample of its mentions is cut out, the
skill's own names are masked so the grouping follows the context rather than the spelling,
and the sentences are embedded and clustered. Each group is labelled with its most
distinctive words (class-based TF-IDF) and the broad skills named in the same sentences.

The labels are frequent words, not categories checked by a person. With too few sentences or
no clear structure the result is a single group of typical sentences. Machine-learning
libraries are imported lazily so the API image needs none of them.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from skillgap.market.statistics import excerpt_bounds

USAGE_VERSION = "usage-clusters/v1"
MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
SEED = 20261025
K_RANGE = range(2, 7)
MIN_SILHOUETTE = 0.08
MIN_CLUSTER_SHARE = 0.08
MIN_CLUSTER = 12
MIN_SENTENCES = 60
PER_SKILL = 400
COMPANY_CAP = 3
MAX_SENTENCE_CHARS = 320
CO_SKILL_KINDS = frozenset({"skill", "concept", "methodology"})
CO_SKILL_MIN_SHARE = 10.0
EXAMPLES_PER_CLUSTER = 3
MASK = "[SKILL]"
_ABBREVIATION = r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\bvs)"
_START = re.compile(r"[\n;•]|" + _ABBREVIATION + r"[.!?](?=\s)")
_END = re.compile(r"[\n;•]|" + _ABBREVIATION + r"[.!?](?=\s|$)")
_LEADING = re.compile(r"[\s\-*•·–—>]+")
# Requirement wording that every posting uses; it says nothing about how a skill is used.
FILLER = frozenset({
    "experience", "knowledge", "strong", "years", "year", "skills", "skill", "ability",
    "team", "teams", "work", "working", "proficiency", "proficient", "familiarity",
    "familiar", "understanding", "good", "excellent", "solid", "plus", "preferred",
    "required", "requirements", "using", "use", "including", "etc", "e.g", "like",
    "hands", "deep", "least", "minimum", "demonstrated", "proven", "expertise",
})

Encoder = Callable[[list[str]], Any]


@dataclass
class SentenceItem:
    posting_key: str
    company: str
    sentence_start: int
    sentence_end: int
    mention_start: int
    mention_end: int
    surface: str
    masked: str
    co_skill_ids: frozenset[str]


def sentence_bounds(text: str, start: int, end: int, *, max_chars: int = MAX_SENTENCE_CHARS
                    ) -> tuple[int, int]:
    """The sentence or bullet line containing [start, end), trimmed of list markers.

    "Node.js", ".NET" and "e.g." do not end a sentence: a full stop counts only before
    whitespace. A line with no boundary within reach falls back to a word-trimmed window.
    """
    floor = max(0, start - max_chars)
    breaks = list(_START.finditer(text, floor, start))
    left = breaks[-1].end() if breaks else floor
    found = _END.search(text, end, min(len(text), end + max_chars))
    if found:
        right = found.start() + (1 if text[found.start()] in ".!?" else 0)
    else:
        right = min(len(text), end + max_chars)
    lead = _LEADING.match(text, left, start)
    if lead:
        left = lead.end()
    while right > end and text[right - 1].isspace():
        right -= 1
    unbounded = (not breaks and floor > 0) or (found is None and right < len(text))
    if right - left > max_chars or unbounded:
        return excerpt_bounds(text, start, end, radius=max_chars // 2)
    return left, right


def alias_pattern(names: Iterable[str]) -> re.Pattern[str]:
    alternatives = sorted({name for name in names if name.strip()}, key=len, reverse=True)
    escaped = "|".join(r"\s+".join(re.escape(word) for word in name.split())
                       for name in alternatives)
    return re.compile(rf"(?<![\w+#])(?:{escaped})(?![\w+#])", flags=re.IGNORECASE)


def mask(sentence: str, pattern: re.Pattern[str]) -> str:
    return " ".join(pattern.sub(MASK, sentence).split())


def sample_order(skill_id: str, posting_key: str) -> str:
    return hashlib.sha256(f"{USAGE_VERSION}:{skill_id}:{posting_key}".encode()).hexdigest()


def sample_items(
    candidates: Sequence[SentenceItem], skill_id: str, *, limit: int = PER_SKILL,
    company_cap: int = COMPANY_CAP,
) -> list[SentenceItem]:
    """A deterministic sample: hash order, at most a few sentences per employer, and no
    repeated wording (reposted boilerplate would otherwise form its own group)."""
    chosen: list[SentenceItem] = []
    companies: Counter[str] = Counter()
    seen: set[str] = set()
    for item in sorted(candidates, key=lambda row: sample_order(skill_id, row.posting_key)):
        key = item.masked.casefold()
        company = item.company.casefold().strip()
        if key in seen or len(key) < 12 or (company and companies[company] >= company_cap):
            continue
        seen.add(key)
        companies[company] += 1
        chosen.append(item)
        if len(chosen) == limit:
            break
    return chosen


def _modules() -> tuple[Any, Any, Any, Any]:
    numpy = importlib.import_module("numpy")
    cluster = importlib.import_module("sklearn.cluster")
    metrics = importlib.import_module("sklearn.metrics")
    text = importlib.import_module("sklearn.feature_extraction.text")
    return numpy, cluster, metrics, text


def choose_k(vectors: Any, *, seed: int = SEED, k_range: Iterable[int] = K_RANGE,
             min_silhouette: float = MIN_SILHOUETTE) -> tuple[int, list[int], float | None]:
    """KMeans for each k; keep the best cosine silhouette whose smallest group is not tiny.

    Returns one group when no k separates the sentences clearly enough.
    """
    numpy, cluster, metrics, _ = _modules()
    count = len(vectors)
    smallest = max(MIN_CLUSTER, math.ceil(MIN_CLUSTER_SHARE * count))
    best: tuple[float, int, list[int]] | None = None
    for k in k_range:
        if k >= count:
            break
        model = cluster.KMeans(n_clusters=k, n_init=10, random_state=seed)
        labels = model.fit_predict(vectors)
        if numpy.bincount(labels).min() < smallest:
            continue
        score = float(metrics.silhouette_score(vectors, labels, metric="cosine"))
        if best is None or score > best[0]:
            best = (score, k, [int(label) for label in labels])
    if best is None or best[0] < min_silhouette:
        return 1, [0] * count, None if best is None else round(best[0], 4)
    return best[1], best[2], round(best[0], 4)


def ctfidf_labels(documents: list[list[str]], stop_terms: frozenset[str], *, top: int = 2
                  ) -> list[list[str]]:
    """The words most distinctive of each group compared with the others (class TF-IDF)."""
    numpy, _, _, text = _modules()
    stop = sorted(set(text.ENGLISH_STOP_WORDS) | FILLER | stop_terms | {"skill"})
    vectorizer = text.CountVectorizer(
        ngram_range=(1, 2), stop_words=stop, lowercase=True,
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#-]+\b",
    )
    joined = [" ".join(group) for group in documents]
    try:
        counts = vectorizer.fit_transform(joined).toarray().astype(float)
    except ValueError:  # every word was a stop word
        return [[] for _ in documents]
    terms = vectorizer.get_feature_names_out()
    totals = counts.sum(axis=1, keepdims=True)
    totals[totals == 0] = 1
    tf = counts / totals
    average = counts.sum() / max(len(documents), 1)
    idf = numpy.log(1 + average / numpy.maximum(counts.sum(axis=0), 1))
    scores = tf * idf
    labels: list[list[str]] = []
    # A term labels only the group where it scores highest, so two groups never share a label.
    owner = scores.argmax(axis=0)
    for group, (row, raw) in enumerate(zip(scores, counts, strict=True)):
        chosen: list[str] = []
        # Ties go to the longer phrase, which says more than either of its words.
        for index in sorted(range(len(terms)),
                            key=lambda i: (-row[i], -len(str(terms[i]).split()), str(terms[i]))):
            term = str(terms[index])
            if raw[index] < 2 or row[index] <= 0:
                break
            if owner[index] != group:
                continue
            if any(term in other or other in term for other in chosen):
                continue
            chosen.append(term)
            if len(chosen) == top:
                break
        labels.append(chosen)
    return labels


def cluster_skill(
    items: list[SentenceItem],
    encode: Encoder,
    *,
    stop_terms: frozenset[str],
    kinds: dict[str, str | None],
    skill_id: str,
) -> dict[str, Any]:
    """Cluster one skill's sampled sentences and describe each group."""
    numpy, _, _, _ = _modules()
    if len(items) < MIN_SENTENCES:
        return {"state": "too_few", "sentences_used": len(items), "k": 0, "silhouette": None,
                "clusters": [_describe(items, list(range(len(items))), None, [], kinds,
                                       skill_id, index=0)] if items else []}
    vectors = numpy.asarray(encode([item.masked for item in items]), dtype=float)
    k, labels, silhouette = choose_k(vectors)
    groups = [[index for index, label in enumerate(labels) if label == group]
              for group in range(k)]
    words = ([] if k == 1 else ctfidf_labels(
        [[items[index].masked.replace(MASK, " ") for index in group] for group in groups],
        stop_terms,
    ))
    clusters = []
    for group_index, group in enumerate(groups):
        centroid = vectors[group].mean(axis=0)
        distances = 1 - vectors[group] @ centroid / (
            numpy.linalg.norm(vectors[group], axis=1) * max(numpy.linalg.norm(centroid), 1e-12)
        )
        ordered = [group[position] for position in numpy.argsort(distances)]
        clusters.append(_describe(items, ordered, distances.tolist(),
                                  words[group_index] if words else [], kinds, skill_id,
                                  index=group_index))
    clusters.sort(key=lambda row: -row["size"])
    total = sum(row["size"] for row in clusters)
    for position, row in enumerate(clusters):
        row["index"] = position
        row["share_pct"] = round(100 * row["size"] / total, 1)
    return {"state": "clustered" if k > 1 else "single", "sentences_used": len(items), "k": k,
            "silhouette": silhouette, "clusters": clusters}


def _describe(items: list[SentenceItem], ordered: list[int], distances: list[float] | None,
              label_terms: list[str], kinds: dict[str, str | None], skill_id: str, *,
              index: int) -> dict[str, Any]:
    size = len(ordered)
    co: Counter[str] = Counter()
    for position in ordered:
        co.update(items[position].co_skill_ids - {skill_id})
    co_skills = [
        {"skill_id": other, "share_pct": round(100 * count / size, 1)}
        for other, count in co.most_common()
        if kinds.get(other) in CO_SKILL_KINDS and 100 * count / size >= CO_SKILL_MIN_SHARE
    ][:3]
    examples: list[dict[str, Any]] = []
    postings: set[str] = set()
    companies: set[str] = set()
    for position in ordered:
        item = items[position]
        company = item.company.casefold().strip()
        if item.posting_key in postings or (company and company in companies):
            continue
        postings.add(item.posting_key)
        companies.add(company)
        examples.append({
            "posting_key": item.posting_key, "sentence_start": item.sentence_start,
            "sentence_end": item.sentence_end, "mention_start": item.mention_start,
            "mention_end": item.mention_end, "surface": item.surface,
        })
        if len(examples) == EXAMPLES_PER_CLUSTER:
            break
    return {"index": index, "size": size, "share_pct": 100.0, "label_terms": label_terms,
            "co_skills": co_skills, "examples": examples}


class UsageEncoder:
    """The pinned sentence model, loaded lazily (role-model extra only)."""

    def __init__(self, model_id: str = MODEL_ID, revision: str = MODEL_REVISION) -> None:
        try:
            module = importlib.import_module("sentence_transformers")
        except ImportError as error:
            raise RuntimeError("Install the optional role-model dependency first") from error
        self.model = module.SentenceTransformer(model_id, revision=revision)
        self.revision = revision

    def __call__(self, texts: list[str]) -> Any:
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False,
                                 batch_size=64)
