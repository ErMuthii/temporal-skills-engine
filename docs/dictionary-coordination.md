# Coordination expansion in dictionary matching

Job postings often share one head noun across a list: "relational or document databases",
"unit and integration testing", "test- and behaviour-driven development". The dictionary
matcher used to match only contiguous aliases, so the first item of such a list was lost.
Coordination expansion (`coordination/v1`, `annotation/suggestions.py`) recovers it without
inferring anything.

## Rules

1. **Index.** Every alias of two or more words is split into a modifier (at most three words)
   and a head (its last one or two words). Heads or modifiers that begin or end with a function
   word ("of", "for", "and", ...) are skipped.
2. **Scope.** For each head found in a posting, the matcher reads at most 160 characters to its
   left, stopping at the last sentence break: `; : ! ? ( ) [ ] •`, a newline, or a full stop
   followed by whitespace. "Node.js" and ".NET" do not break a sentence.
3. **List shape.** The word or words immediately before the head form the final conjunct, and a
   coordinator (`and`, `or`, `and/or`, `&`, `/`) must precede it. Earlier conjuncts may be
   separated by commas. At most five conjuncts are read, each of up to three words. A comma
   alone never starts a list, so "relational, document databases" is not expanded.
4. **Safety rule.** A span is emitted only when the elided conjunct plus the shared head is
   itself a listed alias. That is why "Python and Java developers" yields nothing: "Python
   developers" is not a skill. Terms with `match_case`, and the one-letter names C, R and Go,
   must match the listed spelling exactly.
5. **Suspended hyphens.** "front- and back-end development" borrows the final conjunct's
   suffix, so it reads "front-end development".
6. **Span.** The emitted span covers the conjunct alone, without the hyphen ("relational",
   "unit", "test"). Every evidence row therefore stays one contiguous span with
   `text[start:end] == surface`. Contiguous matches keep precedence at identical offsets, and
   the usual longest-span-wins rule removes overlaps.

## Where it applies

| Path | Behaviour |
|---|---|
| Market batch extraction (`dictionary`, `hybrid`) | On by default. The batch config records `coordination_version`, and the code hash in the config changes the batch ID. |
| CV skill detection | Applied only when the selected batch's config records `coordination_version`, so a CV is read the same way as the postings it is compared with. |
| `extract(..., coordination=False)` | Restores the earlier contiguous-only output, for ablation. |

## Evaluation

`make extractor-eval SAMPLE_DIR=... DICTIONARY=1` now reports three results:

- `dictionary`: scores with coordination expansion;
- `dictionary_without_coordination`: scores without it;
- `coordination_spans`: precision of the spans that only coordination added, with a Wilson
  interval.

On the 24 technical postings among the first 30 reviewed development postings (25 October
2026), expansion added 3 spans. All three were correct readings ("unit" in "unit, regression
and user acceptance testing", "relational" in "relational or document databases", and "unit"
in "unit, integration, and performance testing"). However, the gold labels did not contain
them, because those postings were labelled before the conjunct labelling rule was agreed. The
measured precision of 0/3 therefore reflects the gold labels, not the matcher. Update those
reviews, then rerun the evaluation before reporting.

## Labelling convention

Label each conjunct with the shortest span that identifies it, mapped to the full skill:
"relational" → Relational databases, "document databases" → its own skill (or leave it
unmapped if the vocabulary lacks it).

## Known limits

- Only right-ellipsis is read. Left-factored lists such as "continuous integration and
  delivery" are not expanded.
- A list is expanded only when the completed phrase is in the vocabulary. "Front-end
  development" needs a vocabulary term before "front- and back-end" yields anything.
