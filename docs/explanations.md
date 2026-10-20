# Plain-language explanations

Each selected skill in the student explorer shows a short written summary, for example
"In September 2026, Python was mentioned in 10,295 of 25,438 tech postings (40.47%)." The
sentences are **deterministic templates, not generated text**, and use no LLM tokens.

## How a number reaches the screen

1. The trend report (already computed and cached) is the only input.
2. Every number or label in a sentence is a named **fact** that records its source path in the
   report (for example `skills[skill:python].periods[2026-09].share_pct`) and its format.
3. Before the API returns anything, the validator re-reads every fact from the report, re-formats
   it and compares it with what the sentence says. It then removes each cited fact from its
   sentence and fails if **any digit is left over**. Direction words (up, down, unchanged) are
   facts too, so a wrong direction is caught even though it contains no digit.
4. If validation fails, the endpoint returns an error and no text. Wrong numbers are never shown.

## What it says, and when it stays quiet

- **Prevalence:** postings mentioning the skill, total postings, and the share, for the chosen
  month and the active role and country filters.
- **Change from the previous month:** percentage points and relative change, only when the report
  marks the comparison as valid. Otherwise it states the reason (extraction incomplete, or fewer
  than 30 postings) instead of guessing.
- **Window range, rank and basis:** the lowest and highest share over complete months, the rank
  by postings, and how many postings the view covers.
- A month with incomplete extraction gets a "withheld" sentence, never a made-up percentage.

Caveats (a mention is not a requirement; percentages count postings, not jobs; results depend on
the dictionary) are fixed text shown beside the sentences.

## What this does and does not guarantee

It guarantees the text agrees with the report it was built from. It does not prove the report is
right: that depends on the corpus, the title rules and the extraction method, which are evaluated
separately. The validator is independent of how the sentences are produced, so the same check can
gate rewritten prose if an LLM is ever used for wording.

## Where it lives

- `backend/src/skillgap/market/explanations.py` (templates, facts, validator)
- `GET /api/v1/market/batches/{batch}/skills/{skill}/explanation?period=&role=&country=`
- `CareerApp.tsx`: the "In plain language" block in the landscape panel and the trends page.
  If the summary cannot load, the page shows a short notice and everything else still works.
