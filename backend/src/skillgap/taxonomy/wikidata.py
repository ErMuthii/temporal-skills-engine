"""Link vocabulary skills to Wikidata items and derive broader-skill relations (ADR 0003).

Everything here is offline and deterministic except `fetch_snapshot`, which sends only skill
or candidate names (never posting text) to the public Wikidata query service and saves every
query and response with checksums, so a link set can be rebuilt from the snapshot alone.

Linking is precision-first: an exact label or alias match whose Wikidata type fits the skill's
kind. Ambiguous names stay unlinked. Relations run from a narrower skill to a broader one and
only reach broad skills through a reviewed class map, so the graph cannot invent a skill.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skillgap.annotation.taxonomy import TechnologyVocabulary

WIKIDATA_VERSION = "wikidata-links/v3"
ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = (
    "TemporalSkillsEngine/0.1 (final-year research prototype; "
    "github.com/ErMuthii/temporal-skills-engine)"
)
ENTITY = "http://www.wikidata.org/entity/"
CONFIG_PATH = Path(__file__).with_name("wikidata_classes.json")
OVERRIDES_PATH = Path(__file__).with_name("wikidata_overrides.json")
LABEL_CHUNK = 50
ITEM_CHUNK = 40
PATH_CHUNK = 15
MAX_HOPS = 3
PART_OF = "P361"
PRODUCT_KINDS = frozenset({"language", "framework", "tool", "certification"})
# A broad skill's Wikidata description must sound like computing before it is linked.
# Whole words only, and none that also describe weapons tests, vehicle codes or spacecraft
# designs ("test", "code", "design", "system" alone matched those).
COMPUTING_WORDS = re.compile(
    r"\b(?:comput\w*|software|programming|data|databases?|network\w*|security|cyber\w*|"
    r"cloud|internet|web development|machine learning|algorithms?|server|analytics|"
    r"artificial intelligence|automation|infrastructure|devops|agile|source code|"
    r"information technology|IT|operating systems?|protocols?|encryption|vulnerabilit\w*|"
    r"architectural pattern|object-oriented)\b",
    flags=re.IGNORECASE,
)

RequestFn = Callable[[str], dict[str, Any]]


def qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def _sparql_string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"@en'


def _values(qids: Iterable[str]) -> str:
    return " ".join(f"wd:{item}" for item in qids)


def name_variants(name: str) -> list[str]:
    """Wikidata labels are case-sensitive and usually singular and lower-case for concepts."""
    variants = [name, name.lower(), name[:1].lower() + name[1:]]
    for variant in list(variants):
        if len(variant) > 4 and variant.endswith("s") and not variant.endswith("ss"):
            variants.append(variant[:-1])
    return list(dict.fromkeys(variant for variant in variants if variant.strip()))


def label_query(labels: list[str]) -> str:
    values = " ".join(_sparql_string(label) for label in labels)
    return (
        "SELECT ?label ?item ?basis ?itemLabel ?description WHERE {\n"
        f"  VALUES ?label {{ {values} }}\n"
        '  { ?item rdfs:label ?label . BIND("label" AS ?basis) }\n'
        '  UNION { ?item skos:altLabel ?label . BIND("alias" AS ?basis) }\n'
        f'  FILTER(STRSTARTS(STR(?item), "{ENTITY}Q"))\n'
        '  OPTIONAL { ?item rdfs:label ?itemLabel FILTER(LANG(?itemLabel) = "en") }\n'
        '  OPTIONAL { ?item schema:description ?description '
        'FILTER(LANG(?description) = "en") }\n'
        "}"
    )


def root_query(items: list[str], roots: list[str]) -> str:
    return (
        "SELECT DISTINCT ?item ?root WHERE {\n"
        f"  VALUES ?item {{ {_values(items)} }}\n"
        f"  VALUES ?root {{ {_values(roots)} }}\n"
        "  ?item (wdt:P31|wdt:P279)/wdt:P279* ?root .\n"
        "}"
    )


def path_query(items: list[str]) -> str:
    """Ancestors within three hops: instance-of first, then subclass-of or part-of."""
    return (
        "SELECT ?item ?p1 ?a1 ?a1Label ?p2 ?a2 ?a2Label ?p3 ?a3 ?a3Label WHERE {\n"
        f"  VALUES ?item {{ {_values(items)} }}\n"
        "  VALUES ?p1 { wdt:P31 wdt:P279 wdt:P361 }\n"
        "  ?item ?p1 ?a1 .\n"
        "  OPTIONAL {\n"
        "    VALUES ?p2 { wdt:P279 wdt:P361 }\n"
        "    ?a1 ?p2 ?a2 .\n"
        "    OPTIONAL { VALUES ?p3 { wdt:P279 wdt:P361 } ?a2 ?p3 ?a3 . }\n"
        "  }\n"
        '  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }\n'
        "}"
    )


def alias_query(items: list[str]) -> str:
    return (
        "SELECT ?item ?alias WHERE {\n"
        f"  VALUES ?item {{ {_values(items)} }}\n"
        '  ?item skos:altLabel ?alias FILTER(LANG(?alias) = "en")\n'
        "}"
    )


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    config: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return config


def load_overrides(path: Path = OVERRIDES_PATH) -> dict[str, str | None]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {key: value["qid"] for key, value in raw.get("overrides", {}).items()}


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def http_request(query: str, *, retries: int = 4) -> dict[str, Any]:
    """POST one query politely; retry rate limits and transient failures with backoff."""
    import httpx

    for attempt in range(retries + 1):
        try:
            response = httpx.post(
                ENDPOINT,
                data={"query": query},
                headers={"Accept": "application/sparql-results+json", "User-Agent": USER_AGENT},
                timeout=120,
            )
        except httpx.TransportError:
            if attempt == retries:
                raise
            time.sleep(10 * (attempt + 1))
            continue
        if response.status_code == 200:
            result: dict[str, Any] = response.json()
            return result
        if response.status_code in {429, 500, 502, 503, 504} and attempt < retries:
            wait = float(response.headers.get("Retry-After", 5 * (attempt + 1)))
            time.sleep(min(wait, 120))
            continue
        response.raise_for_status()
    raise RuntimeError("Wikidata query failed")


@dataclass(frozen=True)
class Entry:
    """Something to link: a vocabulary skill (with its kind) or a discovery candidate."""

    key: str
    names: tuple[str, ...]
    kind: str | None = None


def vocabulary_entries(vocabulary: TechnologyVocabulary) -> list[Entry]:
    return [
        Entry(term.id, tuple(dict.fromkeys([term.name, *term.aliases])), term.kind)
        for term in vocabulary.terms
    ]


def _chunks(items: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _run(
    folder: Path, stage: str, label: str, query: str, request_fn: RequestFn,
    sleep_fn: Callable[[float], None], files: dict[str, str],
) -> dict[str, Any]:
    """Run one query unless its response is already saved (resumable)."""
    folder.joinpath(stage).mkdir(parents=True, exist_ok=True)
    query_path = folder / stage / f"{label}.rq"
    response_path = folder / stage / f"{label}.json"
    if response_path.exists() and query_path.exists() and query_path.read_text() == query:
        payload: dict[str, Any] = json.loads(response_path.read_text(encoding="utf-8"))
    else:
        payload = request_fn(query)
        query_path.write_text(query, encoding="utf-8")
        response_path.write_text(
            json.dumps(payload, sort_keys=True, ensure_ascii=False), encoding="utf-8"
        )
        sleep_fn(1.0)
    for path in (query_path, response_path):
        files[str(path.relative_to(folder))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return payload


def _run_items(
    folder: Path, stage: str, label: str, items: list[str], build: Callable[[list[str]], str],
    request_fn: RequestFn, sleep_fn: Callable[[float], None], files: dict[str, str],
) -> list[dict[str, Any]]:
    """Run one item chunk; if the service keeps failing, split it in half and retry."""
    try:
        return [_run(folder, stage, label, build(items), request_fn, sleep_fn, files)]
    except Exception:
        if len(items) == 1:
            raise
        middle = len(items) // 2
        return (_run_items(folder, stage, f"{label}a", items[:middle], build, request_fn,
                           sleep_fn, files)
                + _run_items(folder, stage, f"{label}b", items[middle:], build, request_fn,
                             sleep_fn, files))


def _bindings(payload: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {key: value["value"] for key, value in row.items()}
        for row in payload.get("results", {}).get("bindings", [])
    ]


def fetch_snapshot(
    entries: list[Entry],
    output_root: Path,
    *,
    config: dict[str, Any] | None = None,
    request_fn: RequestFn = http_request,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Path:
    """Fetch label matches, type roots, ancestor paths and aliases for the given names."""
    config = config or load_config()
    labels = sorted({variant for entry in entries for name in entry.names
                     for variant in name_variants(name)})
    roots = sorted({root for group in config["kind_roots"].values() for root in group}
                   | set(config["deny_roots"]))
    identity = {"version": WIKIDATA_VERSION, "labels": labels, "roots": roots}
    snapshot_id = _digest(identity)
    folder = output_root / snapshot_id
    folder.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    candidates: set[str] = set()
    for number, chunk in enumerate(_chunks(labels, LABEL_CHUNK)):
        payload = _run(folder, "labels", f"{number:04d}", label_query(chunk), request_fn,
                       sleep_fn, files)
        candidates.update(qid(row["item"]) for row in _bindings(payload))
    ordered = sorted(candidates)
    memberships: dict[str, set[str]] = defaultdict(set)
    for number, chunk in enumerate(_chunks(ordered, ITEM_CHUNK)):
        for payload in _run_items(folder, "roots", f"{number:04d}", chunk,
                                  lambda part: root_query(part, roots), request_fn, sleep_fn,
                                  files):
            for row in _bindings(payload):
                memberships[qid(row["item"])].add(qid(row["root"]))
    # Ancestor paths and aliases only for items that some kind could accept.
    plausible = sorted(
        item for item in ordered
        if memberships[item] & {root for group in config["kind_roots"].values() for root in group}
        or not memberships[item] & set(config["deny_roots"])
    )
    for number, chunk in enumerate(_chunks(plausible, PATH_CHUNK)):
        _run_items(folder, "paths", f"{number:04d}", chunk, path_query, request_fn, sleep_fn,
                   files)
    for number, chunk in enumerate(_chunks(plausible, ITEM_CHUNK)):
        _run_items(folder, "aliases", f"{number:04d}", chunk, alias_query, request_fn, sleep_fn,
                   files)
    manifest = {
        "version": WIKIDATA_VERSION,
        "snapshot_id": snapshot_id,
        "endpoint": ENDPOINT,
        "user_agent": USER_AGENT,
        "retrieved_at": datetime.now(UTC).isoformat(),
        "labels": len(labels),
        "label_set_sha256": _digest(labels),
        "roots": roots,
        "candidate_items": len(ordered),
        "plausible_items": len(plausible),
        "files": dict(sorted(files.items())),
        "licence": "Wikidata content is CC0 1.0",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder


@dataclass
class Snapshot:
    snapshot_id: str
    retrieved_at: str
    label_matches: dict[str, list[dict[str, str]]]
    items: dict[str, dict[str, str]]
    roots: dict[str, set[str]]
    edges: dict[str, set[tuple[str, str, str]]]
    paths: dict[str, list[list[tuple[str, str]]]]
    labels: dict[str, str]
    aliases: dict[str, set[str]] = field(default_factory=dict)


def load_snapshot(folder: Path) -> Snapshot:
    """Read a saved snapshot after checking every file against its manifest checksum."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        path = folder / name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Wikidata snapshot file changed or missing: {name}")

    def stage(name: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for file in sorted(manifest["files"]):
            if file.startswith(f"{name}/") and file.endswith(".json"):
                rows += _bindings(json.loads((folder / file).read_text(encoding="utf-8")))
        return rows

    label_matches: dict[str, list[dict[str, str]]] = defaultdict(list)
    items: dict[str, dict[str, str]] = {}
    for row in stage("labels"):
        item = qid(row["item"])
        label_matches[row["label"]].append({"qid": item, "basis": row["basis"]})
        items.setdefault(item, {"label": row.get("itemLabel", ""),
                                "description": row.get("description", "")})
    roots: dict[str, set[str]] = defaultdict(set)
    for row in stage("roots"):
        roots[qid(row["item"])].add(qid(row["root"]))
    edges: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    paths: dict[str, list[list[tuple[str, str]]]] = defaultdict(list)
    labels: dict[str, str] = {}
    for row in stage("paths"):
        item = qid(row["item"])
        steps: list[tuple[str, str]] = []
        for hop in (1, 2, 3):
            ancestor = row.get(f"a{hop}")
            if not ancestor:
                break
            prop = qid(row[f"p{hop}"])
            steps.append((prop, qid(ancestor)))
            labels[qid(ancestor)] = row.get(f"a{hop}Label", "")
        if steps and steps not in paths[item]:
            paths[item].append(steps)
        if steps:
            edges[item].add((steps[0][0], steps[0][1], labels[steps[0][1]]))
    aliases: dict[str, set[str]] = defaultdict(set)
    for row in stage("aliases"):
        aliases[qid(row["item"])].add(row["alias"])
    return Snapshot(
        snapshot_id=manifest["snapshot_id"],
        retrieved_at=manifest["retrieved_at"],
        label_matches=dict(label_matches),
        items=items,
        roots=dict(roots),
        edges=dict(edges),
        paths=dict(paths),
        labels=labels,
        aliases=dict(aliases),
    )


def denied(item: str, snapshot: Snapshot, config: dict[str, Any]) -> bool:
    """A person, business, work, taxon or name, and not also software, a computer language,
    a platform or a certification. Wikidata files all software under creative work, so a
    denied class alone does not settle it."""
    roots = snapshot.roots.get(item, set())
    allowed = {root for group in config["kind_roots"].values() for root in group}
    return bool(roots & set(config["deny_roots"])) and not roots & allowed


def type_fits(item: str, kind: str | None, snapshot: Snapshot, config: dict[str, Any]) -> bool:
    """Does the item's Wikidata type suit this kind of skill?"""
    roots = snapshot.roots.get(item, set())
    if kind in PRODUCT_KINDS:
        return bool(roots & set(config["kind_roots"][kind]))
    if denied(item, snapshot, config):
        return False
    if kind is None and any(
        roots & set(group) for group in config["kind_roots"].values()
    ):
        return True
    description = snapshot.items.get(item, {}).get("description", "")
    return bool(COMPUTING_WORDS.search(description))


def kind_hint(item: str, snapshot: Snapshot, config: dict[str, Any]) -> str | None:
    """The kind a Wikidata type suggests, for checking a model's classification."""
    roots = snapshot.roots.get(item, set())
    description = snapshot.items.get(item, {}).get("description", "").casefold()
    for kind in ("certification", "language"):
        if roots & set(config["kind_roots"][kind]):
            return kind
    if roots & set(config["kind_roots"]["framework"]) and re.search(
        r"framework|library", description
    ):
        return "framework"
    if roots & set(config["kind_roots"]["tool"]):
        return "tool"
    return None


def link_entries(
    entries: list[Entry],
    snapshot: Snapshot,
    config: dict[str, Any] | None = None,
    overrides: dict[str, str | None] | None = None,
) -> dict[str, dict[str, Any]]:
    """One link record per entry: linked, ambiguous, type_mismatch, no_match or overridden."""
    config = config or load_config()
    overrides = overrides or {}
    links: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry.key in overrides:
            chosen = overrides[entry.key]
            links[entry.key] = _link(entry, chosen, snapshot, config,
                                     status="override" if chosen else "override_unlinked",
                                     basis="manual override", candidates=[])
            continue
        found: dict[str, dict[str, Any]] = {}
        for name in entry.names:
            for variant in name_variants(name):
                for match in snapshot.label_matches.get(variant, []):
                    exact_name = variant == name
                    record = found.setdefault(match["qid"], {
                        "qid": match["qid"], "label_match": False, "exact_spelling": False,
                        "matched": variant,
                    })
                    record["label_match"] |= match["basis"] == "label"
                    record["exact_spelling"] |= exact_name
        candidates = sorted(found.values(), key=lambda row: row["qid"])
        fitting = [row for row in candidates
                   if type_fits(row["qid"], entry.kind, snapshot, config)]
        for row in candidates:
            row["type_fits"] = row in fitting
        if not candidates:
            links[entry.key] = _link(entry, None, snapshot, config, status="no_match",
                                     basis=None, candidates=[])
            continue
        if not fitting:
            links[entry.key] = _link(entry, None, snapshot, config, status="type_mismatch",
                                     basis=None, candidates=candidates)
            continue
        # Prefer a main label over an alias, then the listed spelling over a case variant.
        for preference in (
            lambda row: row["label_match"] and row["exact_spelling"],
            lambda row: row["label_match"],
            lambda row: True,
        ):
            narrowed = [row for row in fitting if preference(row)]
            if len(narrowed) == 1:
                best = narrowed[0]
                basis = ("label" if best["label_match"] else "alias") + (
                    "" if best["exact_spelling"] else " (case or plural variant)"
                )
                links[entry.key] = _link(entry, best["qid"], snapshot, config, status="linked",
                                         basis=basis, candidates=candidates)
                break
            if narrowed:
                fitting = narrowed
        else:
            links[entry.key] = _link(entry, None, snapshot, config, status="ambiguous",
                                     basis=None, candidates=candidates)
    return links


def _link(
    entry: Entry, item: str | None, snapshot: Snapshot, config: dict[str, Any], *,
    status: str, basis: str | None, candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    info = snapshot.items.get(item, {}) if item else {}
    return {
        "key": entry.key,
        "status": status,
        "qid": item,
        "wikidata_label": info.get("label"),
        "description": info.get("description"),
        "basis": basis,
        "kind_hint": kind_hint(item, snapshot, config) if item else None,
        "type_qids": sorted(snapshot.roots.get(item, set())) if item else [],
        "candidates": candidates,
    }


def derive_relations(
    links: dict[str, dict[str, Any]],
    snapshot: Snapshot,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Narrower-to-broader edges between linked skills, at most three hops.

    A target is reached either because it is itself the ancestor item, or because an ancestor
    class is mapped to it in the reviewed class map. `part of` is followed only as the first
    step, since chains of it drift ("test automation framework" is part of test automation,
    which is part of test-driven development), and the class map is reached only through
    `instance of` and `subclass of`. Self and reverse duplicates are dropped.
    """
    config = config or load_config()
    by_qid: dict[str, str] = {}
    for key, link in links.items():
        if link["qid"] and link["status"] in {"linked", "override"}:
            by_qid.setdefault(link["qid"], key)
    class_map: dict[str, str] = {row["qid"]: row["skill_id"] for row in config["class_map"]}
    relations: dict[tuple[str, str], dict[str, Any]] = {}
    for item, source in by_qid.items():
        for steps in snapshot.paths.get(item, []):
            for hop, (prop, ancestor) in enumerate(steps[:MAX_HOPS], start=1):
                if prop == PART_OF and hop > 1:
                    break
                membership = all(step != PART_OF for step, _ in steps[:hop])
                for target, basis in ((by_qid.get(ancestor), "linked item"),
                                      (class_map.get(ancestor) if membership else None,
                                       "class map")):
                    if target is None or target == source:
                        continue
                    via = [{"property": prop, "qid": node,
                            "label": snapshot.labels.get(node, "")}
                           for prop, node in steps[:hop]]
                    current = relations.get((source, target))
                    if current is None or hop < current["hops"]:
                        relations[(source, target)] = {
                            "source": source, "target": target, "relation": "broader",
                            "hops": hop, "basis": basis, "via": via,
                        }
    blocked = {(row["source"], row["target"]) for row in config.get("blocked_edges", [])}
    # A pair related both ways is a cycle in the source data; keep neither.
    edges = [row for (source, target), row in relations.items()
             if (target, source) not in relations and (source, target) not in blocked]
    return sorted(edges, key=lambda row: (row["source"], row["target"]))


def alias_suggestions(
    links: dict[str, dict[str, Any]],
    snapshot: Snapshot,
    vocabulary: TechnologyVocabulary,
    ordinary_words: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Wikidata aliases a person might add; never applied automatically."""
    known = {" ".join(alias.casefold().split())
             for term in vocabulary.terms for alias in [term.name, *term.aliases]}
    rows: list[dict[str, Any]] = []
    for key, link in sorted(links.items()):
        if link["status"] not in {"linked", "override"} or not link["qid"]:
            continue
        for alias in sorted(snapshot.aliases.get(link["qid"], set())):
            folded = " ".join(alias.casefold().split())
            if len(folded) < 2 or folded in known or folded in ordinary_words:
                continue
            rows.append({"skill_id": key, "qid": link["qid"], "alias": alias})
    return rows
