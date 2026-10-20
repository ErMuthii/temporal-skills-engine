# Silver labelling for model training

Silver labels are **unverified Claude output** used to train the learned skill extractor and the
role-eligibility classifier. They are never evaluation data. Evaluation uses human gold labels:
the 48-posting development sample and the untouched 200-posting test sample.

| | Silver labels | Gold labels |
| --- | --- | --- |
| Made by | Claude, via `make silver-label` | A person, in the review workbench |
| Used for | Training | Evaluation |
| Verified | No | Yes |

## What is labelled

For each sampled posting the model returns:

- `role_category`: one of the six pathways, `other_digital_tech`, `borderline_scope` (embedded,
  hardware, MarTech, clinical data and similar disputed cases) or `not_digital_tech`.
  `technical_role` is derived from it and is `null` for borderline cases, so they never become
  training targets until a scope decision is made.
- `mentions`: every distinct explicit technical skill, tool or method, copied exactly from the
  text, with a category. The script, not the model, finds character offsets for every
  whole-token occurrence (`C` does not match inside `C++`, `Java` not inside `JavaScript`).
  Longer spans win overlaps. Surfaces the model misquotes are kept in `unlocated_surfaces`, which
  measures its hallucination rate.

## Running it

A dry run reads local data, sends nothing and prints the plan, strata and a rough cost:

```sh
make silver-label COUNT=2000 DEV_SAMPLE_DIRS="/abs/path/to/dev-sample"
```

Sending posting titles and descriptions to the Anthropic API needs `ANTHROPIC_API_KEY` in the
ignored `.env` and an explicit `SEND=1`. Run a small pilot first:

```sh
make silver-label COUNT=30 MODEL=claude-haiku-5-5 SEND=1 DEV_SAMPLE_DIRS="..."
```

The estimate excludes thinking tokens, so real cost is higher. A run is resumable: rerun the same
command to retry failed or missing postings. Failures (refusals, invalid output, API errors) are
written to `failures.jsonl` and are never treated as postings with no skills.

## Leakage rules

- At least one `--exclude-sample-dir` is required; the Makefile always excludes the untouched
  test sample. Pass **every** development sample you review through `DEV_SAMPLE_DIRS`.
- Exclusion is by posting key **and** by description hash, so duplicated text cannot leak.
- Excluded samples must belong to the same corpus and match their manifest checksums.
- Nothing is truncated: postings above `--max-chars` (default 20,000) are skipped instead.

## Outputs

Written to ignored `data/processed/silver_labels/<plan-id>/`: `plan.json`, `labels.jsonl`
(no description text; join on `posting_key` and `text_sha256`), `failures.jsonl` and, when
complete, an immutable `manifest.json` with the model, prompt hash, usage and limitations.

## Known limitations

- The corpus only contains postings the title rules admitted, so eligibility negatives are limited
  to that rule's false admissions. Learning to recover roles the rule missed needs rejected
  postings from the raw source files.
- Selection is stratified by pathway and month with square-root allocation, so small pathways are
  over-represented relative to the corpus. Weight accordingly in any corpus-level statistic.
- Every occurrence of a returned surface is labelled, so very short skill names can create false
  positives in unrelated sentences. Spot-check a sample before training.
