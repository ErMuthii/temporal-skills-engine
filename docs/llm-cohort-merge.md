# Merge accepted LLM extraction into the application cohort

The merge creates a new corpus and completed extraction batch from the 171,047-posting
baseline. Original corpora, extraction batches, worker outputs and user skill profiles
remain available. The app selects the newest completed batch.

Policy approved by the project owner:

- Include dates from 1 January 2025 through 31 October 2026.
- Match existing postings by lifecycle identity; keep one posting in the merged cohort.
- Prefer accepted ChatGPT/Groq extraction over GPU extraction on overlap, then the latest
  successful response. Preserve the source snapshot and all original result files.
- Exclude LLM non-tech decisions from the new cohort and save their exclusion history.
- Exclude failed, incomplete, null-classification and archived contaminated responses.
  By owner decision, also defer ChatGPT/Groq tech records with all five item lists
  empty; retain baseline extractions where available and save a review log.
- Retain baseline dictionary extraction where no accepted LLM result exists.

The adapter retains the complete structured JSON in each LLM extraction record. Skill
names that have literal spans in the original description become searchable evidence.
Known aliases retain existing skill IDs so user profiles remain compatible. New observed
names receive stable IDs in a versioned vocabulary. Names without a description span
remain in the structured JSON but do not generate fabricated evidence offsets.

Source inventory and publication counts are recorded under ignored
`data/processed/extraction_merge/`. The merged cohort combines different extraction
methods and completed worker shards; it is not a claim that the entire 433,215-posting
archive received LLM extraction.

Run the adapter from the repository root:

```bash
uv run --project backend python -m skillgap.market.llm_merge \
  --root data/processed/extraction_merge --exclude-empty-chat \
  --archives data/processed/eligibility_filter/archive/a116a63056f4530e74a01da1/retained.jsonl.gz
```

Review `merge-plan.json`, then repeat with `--publish` to create the new version.
Warm the reports for the published batch using `skillgap.market.cli warm-reports`.

The raw LLM fields can contain many one-off duty phrases. Before using the batch in
the UI, create its reporting projection:

```bash
uv run --project backend python -m skillgap.market.llm_merge \
  --root data/processed/extraction_merge --curate-batch <raw-batch-id>
```

This keeps all existing dictionary IDs and adds new names observed in at least three
distinct postings. Every original structured field remains in the extraction JSON;
only the global reporting vocabulary is reduced. The new reporting batch shares the
same posting corpus. `published.json` records the reporting batch and its raw parent.

The API compresses larger responses when the client supports gzip, including the
expanded trend reports. Existing dictionary skill IDs remain unchanged in the reporting
batch so saved user skills continue to count toward gap coverage.
