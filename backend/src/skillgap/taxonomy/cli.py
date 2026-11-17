"""Wikidata skill links: fetch a snapshot, link offline, load into PostgreSQL, sample for review.

  fetch   query the public Wikidata service for the vocabulary's names (network)
  link    link skills and derive broader relations from a saved snapshot (offline)
  load    store a link set in PostgreSQL
  sample  write a deterministic sample of links and every edge for a manual check
"""

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.taxonomy import wikidata
from skillgap.taxonomy.wikidata_store import load_relations, read_link_set

WORDS_FILE = Path("/usr/share/dict/words")


def _vocabulary(path: Path) -> TechnologyVocabulary:
    return TechnologyVocabulary.model_validate_json(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "none"


def _ordinary_words() -> frozenset[str]:
    if not WORDS_FILE.exists():
        return frozenset()
    return frozenset(word.strip().casefold() for word in WORDS_FILE.read_text().splitlines())


def link(
    vocabulary: TechnologyVocabulary, snapshot_dir: Path, output_root: Path,
    *, config_path: Path = wikidata.CONFIG_PATH, overrides_path: Path = wikidata.OVERRIDES_PATH,
) -> Path:
    snapshot = wikidata.load_snapshot(snapshot_dir)
    config = wikidata.load_config(config_path)
    entries = wikidata.vocabulary_entries(vocabulary)
    overrides = wikidata.load_overrides(overrides_path)
    links = wikidata.link_entries(entries, snapshot, config, overrides)
    relations = wikidata.derive_relations(links, snapshot, config)
    suggestions = wikidata.alias_suggestions(links, snapshot, vocabulary, _ordinary_words())
    statuses: dict[str, int] = {}
    for row in links.values():
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    identity = {
        "linker": wikidata.WIKIDATA_VERSION,
        "taxonomy_version": vocabulary.version,
        "snapshot_id": snapshot.snapshot_id,
        "classes_sha256": _sha(config_path),
        "overrides_sha256": _sha(overrides_path),
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    folder = output_root / digest
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "links.json").write_text(json.dumps(links, indent=1, sort_keys=True) + "\n")
    (folder / "relations.json").write_text(json.dumps(relations, indent=1) + "\n")
    (folder / "alias_suggestions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in suggestions)
    )
    manifest = {
        **identity,
        "relation_version": f"{wikidata.WIKIDATA_VERSION}-{digest[:12]}",
        "linker_version": wikidata.WIKIDATA_VERSION,
        "retrieved_at": snapshot.retrieved_at,
        "counts": {"skills": len(links), **statuses, "relations": len(relations),
                   "alias_suggestions": len(suggestions)},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return folder


def sample(link_dir: Path, size: int = 50) -> Path:
    """Linked skills chosen by hash, every ambiguous one and every edge, with blank verdicts."""
    data = read_link_set(link_dir)
    links: dict[str, Any] = data["links"]
    linked = sorted(
        (key for key, row in links.items() if row["status"] == "linked"),
        key=lambda key: hashlib.sha256(key.encode()).hexdigest(),
    )[:size]
    rows = {
        "instructions": "Mark each link correct true/false (is this the same thing as the skill?) "
                        "and each edge valid true/false (is the source a kind or part of the "
                        "target?).",
        "links": [{**links[key], "correct": None} for key in sorted(linked)],
        "ambiguous": [links[key] for key, row in sorted(links.items())
                      if row["status"] == "ambiguous"],
        "edges": [{**row, "valid": None} for row in data["relations"]],
    }
    path = link_dir / "review-sample.json"
    path.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    return path


async def _load(link_dir: Path) -> dict[str, Any]:
    from skillgap.database.session import SessionFactory, engine

    try:
        async with SessionFactory() as session:
            return await load_relations(session, link_dir)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch_cmd = commands.add_parser("fetch")
    fetch_cmd.add_argument("--taxonomy", type=Path, required=True)
    fetch_cmd.add_argument("--output-root", type=Path, required=True)
    link_cmd = commands.add_parser("link")
    link_cmd.add_argument("--taxonomy", type=Path, required=True)
    link_cmd.add_argument("--snapshot", type=Path, required=True)
    link_cmd.add_argument("--output-root", type=Path, required=True)
    load_cmd = commands.add_parser("load")
    load_cmd.add_argument("--links", type=Path, required=True)
    sample_cmd = commands.add_parser("sample")
    sample_cmd.add_argument("--links", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            vocabulary = _vocabulary(args.taxonomy)
            folder = wikidata.fetch_snapshot(wikidata.vocabulary_entries(vocabulary),
                                             args.output_root)
            result: dict[str, Any] = {"snapshot": str(folder)}
        elif args.command == "link":
            folder = link(_vocabulary(args.taxonomy), args.snapshot, args.output_root)
            result = {"links": str(folder),
                      **json.loads((folder / "manifest.json").read_text())["counts"]}
        elif args.command == "load":
            result = asyncio.run(_load(args.links))
        else:
            result = {"sample": str(sample(args.links))}
    except (OSError, ValueError, KeyError) as error:
        print(f"Wikidata workflow failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
