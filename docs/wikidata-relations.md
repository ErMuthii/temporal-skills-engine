# Wikidata skill relations

Links each vocabulary skill to a Wikidata item and derives narrower → broader edges between
skills, as decided in [ADR 0003](decisions/0003-wikidata-skill-relations.md). The gap report
uses these edges to mark a missing broad skill as related to one the student already shows.

## Commands

```sh
TAXONOMY=data/processed/vocabulary_versions/<sha>/taxonomy.json

make wikidata-fetch TAXONOMY=$TAXONOMY                       # network; names only; resumable
make wikidata-link  TAXONOMY=$TAXONOMY SNAPSHOT=data/processed/wikidata/<snapshot>
make wikidata-sample LINKS=data/processed/wikidata/links/<link-set>   # review file
make wikidata-load   LINKS=data/processed/wikidata/links/<link-set>   # PostgreSQL
```

- **fetch** writes `labels/`, `roots/`, `paths/` and `aliases/` query and response pairs plus a
  checksummed `manifest.json`. A failed or interrupted run resumes from the saved responses,
  and a slow chunk is split in half and retried.
- **link** is offline and deterministic. It writes:
  - `links.json`: one record per skill, with status `linked`, `ambiguous`, `type_mismatch`,
    `no_match`, `override` or `override_unlinked`;
  - `relations.json`: edges with their QID paths;
  - `alias_suggestions.jsonl`: Wikidata aliases not yet in the vocabulary, never applied
    automatically;
  - `manifest.json`: the relation version, the sources and the counts.
- **sample** writes `review-sample.json`: 50 linked skills chosen by hash, every ambiguous skill
  and every edge, each with a blank verdict for a person to fill in.
- **load** stores the link set in `skill_relation_builds`, `skill_entities` and
  `skill_relations`. The gap report then uses the newest link set for the batch's taxonomy
  version.

## Reviewed files

- `backend/src/skillgap/taxonomy/wikidata_classes.json` holds:
  - the root classes allowed for each kind, and the denied classes;
  - the `class_map` from Wikidata classes to broad vocabulary skills, chosen from the classes
    most often found above linked skills in the snapshot;
  - `blocked_edges`, derived edges a person rejected, each with a reason.

  Each QID comes from the saved snapshot of the live service.
- `backend/src/skillgap/taxonomy/wikidata_overrides.json` holds manual links, or forced
  unlinks, each with a reason.

Changing either file gives a new relation version.

## Current link set

The v5 vocabulary's link set and the review notes are in
[evaluation/wikidata-links.md](evaluation/wikidata-links.md).

## In the product

- **Gap report:** a gap with `via_related` shows "Related: you marked X". The preview and the
  PDF add a second coverage figure that counts these related gaps, while the main coverage
  figure is unchanged.
- **Administrators:** `GET /api/v1/skill-graph/{taxonomy_version}` returns the nodes, links and
  edges for inspection.
