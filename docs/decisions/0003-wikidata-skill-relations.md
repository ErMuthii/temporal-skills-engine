# ADR 0003: Wikidata skill relations as a derived knowledge-graph projection

Status: accepted for the prototype (25 October 2026), pending the owner's review of the link
sample.

## Context

The vocabulary is a flat list of skills with aliases and kinds. It cannot say that PostgreSQL
is a relational database, or that a skill missing from a student's list belongs to a broader
skill the student already shows. ADR 0002 already treats co-occurrence counts as a graph
derived from relational rows. AGENTS.md requires any knowledge-graph projection to be derived
from relational tables first, with no new datastore without an ADR.

The owner asked whether knowledge bases or knowledge graphs could help. Three uses are worth
the effort:

- typing and merging new vocabulary candidates automatically;
- partial credit in the gap report;
- a reviewable graph of skills.

## Decision

1. **Source.** Use Wikidata, which is CC0, multilingual, and has explicit `instance of`,
   `subclass of` and `part of` properties. Do not use ESCO in this version.
   - Query the public SPARQL service once per vocabulary, through
     `skillgap.taxonomy.cli fetch`, sending only skill names and never posting text.
   - Save every query and response with SHA-256 checksums in
     `data/processed/wikidata/<snapshot>/`. Linking and relations are then rebuilt offline from
     the snapshot, so results do not change when Wikidata changes.
2. **Precision-first linking.** A skill links only when all of these hold:
   - an exact label or alias (or a case or plural variant) matches;
   - the item's type fits the skill's kind: languages under *computer language*, tools and
     frameworks under *software*, *computing platform*, *web service* or *online service*,
     certifications under *certification*;
   - for concepts, skills and methodologies, the item is not a person, business, creative work,
     taxon, name, fictional entity or disambiguation page, and its description contains a
     whole computing word. Words that also describe other things ("test", "code", "design",
     "system") do not count: they had linked Agile to a 1967 nuclear test and SLOs to a vehicle
     registration code.

   Several fitting candidates are resolved by preferring the main label and then the listed
   spelling. Anything still ambiguous stays unlinked. A reviewed overrides file can force or
   forbid a link.
3. **Relations.** Edges run from a narrower skill to a broader one only, within three hops of
   `instance of`, `subclass of` and `part of`. A broader target is reached either because it is
   itself the linked item, or because an ancestor class is listed in the reviewed `class_map`
   (for example *relational database management system* → Relational databases).
   - `part of` is followed only as the first step. Chains of it drift: Selenium is a test
     automation framework, which is part of test automation, which is part of test-driven
     development.
   - The class map is reached only through `instance of` and `subclass of`.
   - Self edges, two-way pairs and edges a person blocked (`blocked_edges`, each with a reason)
     are dropped. Every edge stores its path of QIDs.
4. **Storage.** Tables `skill_relation_builds`, `skill_entities` and `skill_relations` (migration
   0015) hold the link set, keyed by a relation version that hashes the taxonomy version, the
   snapshot and the reviewed files. PostgreSQL stays the only datastore, with no Neo4j.
5. **Use in the gap report (`skills-gap/v2`).** A missing broad skill that a known narrower
   skill points to is marked `via_related` and stays a gap. Direct coverage is unchanged.
   Related coverage (`with_related_pct`, `with_related_share_weighted_pct`) is reported beside
   it, never instead of it, and the report names Wikidata as the source.
6. **Use in vocabulary discovery.** Kind hints and same-entity checks feed the automated
   vocabulary cycle (see `docs/vocabulary-cycle.md`). Disagreements are left for human review,
   never auto-accepted.

## Alternatives considered

| Alternative | Why not now |
|---|---|
| ESCO skills and occupations | Rich essential/optional occupation links, but its skill labels are mostly competences ("use databases") rather than named tools; mapping effort is large for four weeks |
| Live SPARQL at request time | Slow, rate-limited and non-reproducible; the snapshot keeps results fixed |
| Embedding similarity between skill names | Finds relatedness, not hierarchy; the dropped "alternatives" feature showed how misleading it can be (ADR 0002) |
| Neo4j or another graph store | Not needed for a few hundred nodes; AGENTS.md requires an ADR and a demonstrated need |

## Consequences

- Niche or local tools (USSD, M-Pesa APIs) and short ambiguous names (Go, R, Swift) are often
  unlinked; they behave exactly as before.
- Wikidata's `instance of` and `subclass of` usage is inconsistent, so edges depend on the
  reviewed class map. The edge sample in `docs/evaluation/wikidata-links.md` must be checked
  before related coverage is described as reliable.
- A new taxonomy version needs a fresh fetch and link, because the relation version names the
  taxonomy version.
