# Technical-skill scope and O*NET candidate staging

## What the project measures

The current dashboard counts **tracked, explicitly mentioned technical skills** in
eligible digital-tech job postings. It does not measure all possible skills, an
individual's competence, or actual vacancies filled outside posted adverts.
Mentions are counted once per distinct posting for the monthly share denominator.

Include named programming languages, frameworks, libraries, developer tools,
platforms, databases, cloud services, operating systems, testing and delivery
tools, and specific technical methods or practices (for example CI/CD or TDD).
Annotate the smallest explicit text span that identifies the skill. Keep the
surface text and source offsets. A job title alone does not establish a skill
mention, and we do not infer unstated skills from an occupation or pathway.

Exclude soft skills and broad career pathways or domains such as
"Cybersecurity", "software engineering", "web development", and "data science"
when used only as umbrella labels. A specific method or tool in those domains,
such as penetration testing or Wireshark, can qualify. Existing `local-skills/v3`
contains some broad terms, including Cybersecurity; those remain in the frozen
baseline for reproducibility but should be removed or narrowed in a **new**
taxonomy version after an impact audit.

Keep umbrella products and their services distinct if each is explicit: "AWS"
and "AWS Lambda" may both be mentioned, but a bare "AWS" mention must not be
expanded into Lambda or S3. Do not create speculative aliases or map an
ambiguous abbreviation without context. Store aliases with one canonical term;
review conflicts rather than choosing automatically.

## Pinned source and why it is staged

O*NET 31.0 [Software Skills](https://www.onetcenter.org/dictionary/31.0/excel/software_skills.html)
is the primary external candidate source. The supplied workbook is pinned to
SHA-256 `9875a87371c8efc6ea9e1c551271a7fadefe2e6f8f5d1d2bca7b0c55face010f`
and 31,821 rows. Its `Workplace Example` is a candidate term. `Title` and
`O*NET-SOC Code` are occupation provenance, **not** skills. `Element ID/Name`
are source categories. `Hot Technology` and `In Demand` are O*NET's own flags;
they are **not** demand percentages or trend labels for our corpus. Preserve
the release, source URL, hash, flags and occupation links for auditability.

Run:

```bash
make onet-stage ONET_XLSX='/Users/EricMuthii/Downloads/Software Skills.xlsx'
```

The command validates checksum, seven-column schema and row count, then writes
`manifest.json` and `candidates.jsonl` to an ignored, versioned directory under
`data/processed/onet_candidates/`. It refuses to overwrite an existing stage.
It marks only exact case/whitespace matches to current local names/aliases as
`existing_exact`; all other examples are `pending_review`. This is not a fuzzy
normalizer and imports **nothing** into the live taxonomy or PostgreSQL.
O*NET covers many non-digital occupations and includes generic or proprietary
software names, so all pending items need scope and alias review before promotion.

## Ranked discovery and admin decisions

The complete discovery pass matches pending O*NET examples against the frozen
109,814-posting corpus while excluding the untouched 200-posting test sample.
It found 801 candidate terms with at least one literal match; this is **not**
801 validated skills. The pinned artifact is under ignored
`data/processed/candidate_discovery/114c224c2cbf0b7c71a877d2ef286051b580fc3095341c525b47dcbd8bfb1daf/`.
Its `manifest.json` records the source and output checksums, the excluded test
sample, and 109,614 scanned postings. Reproduce it with
`make candidate-discover`. An earlier 256-posting pilot is intentionally not
accepted by the review API.

The admin-only `/admin/global/vocabulary` page ranks terms by unique postings
and displays O*NET metadata plus up to three source excerpts. Each approve,
merge, or reject decision requires a reason and stores the candidate's evidence
hash, Clerk reviewer ID and timestamp in an append-only PostgreSQL table.
`make migrate` creates the table. Decisions do not change live extraction.
For secure review from another network, see
[`private-remote-review.md`](private-remote-review.md).

The 801 number is candidate **terms with at least one literal posting match**,
not 801 postings or 801 independently confirmed skills. To avoid reviewing
every long-tail term immediately, the workbench defaults to candidates present
in at least 100 distinct postings; lower the threshold when the high-impact
queue is done. A bounded Groq triage can prefill the queue:

```bash
make candidate-triage MAX_CANDIDATES=20      # dry-run: no API request
make candidate-triage MAX_CANDIDATES=20 SEND=1
```

The current v3 mode sends **only the O*NET term name and an opaque candidate
ID**: no job description, snippet, email, CV, role title, frequency or O*NET
category. It asks whether the name is a specific digital technical skill,
tool, methodology or practice; role/domain names and generic terms are
separate labels. The reserved 200-posting test set remains excluded from
candidate discovery. The command uses the configured `GROQ_API_KEY`, caps
requests at 20 names and 7,000 input characters, and saves immutable,
resumable suggestions under ignored `data/processed/candidate_triage/`.
The metadata records model, prompt/request hashes, candidate evidence hashes,
and provider-reported token usage. An invalid model item becomes **ambiguous**.
Earlier v1 excerpt-based suggestions remain on disk for audit, but v3
name-only suggestions take precedence in the queue. The initial bounded
context-assisted calibration happened before the name-only decision; do not
repeat it for the remaining candidates.

The 20-name pilot used 2,212 provider-reported tokens. It also confidently
misclassified **E-Verify** (a compliance notice in sampled postings) and
**iCIMS** (a recruiting-site footer) as skills. Both are quarantined from bulk
approval. The high-frequency preview also proposed rejecting **Figma**, a
specific design tool whose relevance to our current pathways needs individual
review, so it and Canva are kept out of the bulk decision path. This is direct
evidence that name-only confidence is not accuracy.
The completed v3 pass classified all 801 matched names in nine immutable runs
and 42 successful requests: 564 proposed additions, 143 proposed rejections,
and 94 uncertain terms. Provider-reported usage for those successful requests
was 82,339 tokens (37,612 input and 44,727 output); a transient failed request
may not be included in that total. These are suggestions, **not** saved admin
decisions. Name-only triage cannot discover a term absent from O*NET or decide
whether a matched term is an actual requirement in a particular posting.
The admin page supports “Use as draft” for an individual proposal and a
separate **Preview bulk decisions** action. Bulk plans include only pending,
high-confidence v3 proposals, skip known misleading or ambiguous terms,
existing taxonomy names, and O*NET categories such as HR, word processing or
office communication that require job-context verification. Those skipped
terms remain available for individual review. Each confirmation is capped at
200 decisions. The preview lists
every affected name and count. Exact matches to an existing tracked skill after
conservative vendor/descriptor removal (for example, “Jenkins CI” → “Jenkins”)
are proposed as aliases rather than duplicate new skills. A second explicit
confirmation saves decisions with the Clerk admin ID, model plan and a note
that job context was not
individually verified. The model never writes decisions by itself. Treat
bulk-confirmed additions as **model-assisted provisional vocabulary**, not
human gold labels or measured mention-level extraction quality. The taxonomy
and trend results still do not change until promotion and a full-corpus rerun.

Use `MIN_POSTINGS=1` to include the long tail; page through it with
`OFFSET=<number> MAX_CANDIDATES=120 SEND=1`, checking daily token allowance.
Do not call role/domain names skills, even if they belong to digital work.

After reviewing the useful candidates, run `make candidate-promote`. It refuses
to run without approved additions or aliases and creates an immutable
`taxonomy.json` plus manifest under ignored
`data/processed/vocabulary_versions/<identity>/`. It never overwrites the v3
source file. Individually reviewed names receive `O*NET reviewed software`;
bulk-confirmed Groq names receive `O*NET model-assisted provisional`. Refine
both in a later version if needed. The
snapshot version includes a digest of the audited decisions. Start the backend
and extraction command with `SKILL_TAXONOMY_FILE` set to the absolute path of
that snapshot, then run `make global-extract METHOD=dictionary` to create a new
versioned batch across **all** frozen postings. Do not mix evidence from the
old v3 sidecar into that batch. Verify batch completion and all four monthly
denominators before replacing the student-facing batch.

## Evaluation and promotion gates

The 48-posting extraction sample recorded in `docs/global-corpus-audit.md`
has already been inspected and used to identify errors. Treat it as a
development/error set, not an untouched test set. Do not assume that a newly
generated 48-posting sample is the same: compare its sample ID and source keys.
To label the original sample in the admin workbench, run the development-only
review backend, sign in as an allowlisted admin, and open **Global corpus →
Skill development review** (`/admin/global/development-skills`). Download
`manifest.json` and `sample.jsonl` from the private OpenJobData evaluation
folder for sample
`03a5c5e61474339b47bc05a7dcad27daa854f8612616e2a93b1bae927d5357e5`
and import both files there. The page verifies the original sample identity,
source completeness, row keys and checksum, hides extractor predictions while
labelling, and saves review progress under ignored
`data/processed/skill_dev_samples/`. It is separate from **Blind skill test**,
which remains bound to the untouched 200-posting sample. Export the completed
development labels privately; do not add either sample or labels to Git.
Before frequency-ranked candidate discovery, reserve a disjoint, untouched
test set of roughly 150–300 postings stratified by pathway and dictionary-zero
cases. The `sample` command supports `--exclude-sample-dir` and verifies the
excluded sample's corpus ID, checksum and posting keys. The original Drive
sample was supplied locally and used to freeze a 200-posting test set on
2026-10-18; see `docs/global-corpus-audit.md` for its ID and counts. Keep that
new test set out of vocabulary discovery and prompt/threshold tuning. Review
the development set to define false positives and omitted mentions, then rank
external/model candidates by **distinct postings mentioning them**, not by
O*NET occupation count. Approve, merge or reject candidates with examples.

After copying the three original sample files (`manifest.json`, `sample.jsonl`,
`review-template.jsonl`) into one private local directory, run:

```bash
make skill-test-sample \
  DEV_SAMPLE_DIR='/private/path/to/original-48-sample' \
  CORPUS_DIR='data/processed/global_corpora/1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15' \
  COUNT=200
```

The sample and its manifest remain in ignored `data/processed/skill_test_samples/`.
The command is shown for reproducibility; the 200-posting set already exists
and is awaiting independent review. Do not review or mine it while tuning the
extractor.

When promotion is ready, create a new immutable taxonomy version, rerun every
month of the same frozen corpus with that version, and rebuild aggregates. Never
mix `local-skills/v3` sidecar results with a later taxonomy: that would produce
artificial temporal changes. On the untouched test set, measure mention-level
precision and recall, include uncertainty and pathway/zero-hit breakdowns, and
audit false positives. Do not call the 164 current terms or the O*NET candidate
count a coverage result.

After the **full** versioned batch completes, export predictions for exactly
the frozen 200-posting test set (this fails if the corpus, source text, batch
status or evidence spans differ):

```bash
make skill-test-export \
  SAMPLE_DIR='data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd' \
  BATCH_ID='<completed-versioned-batch-id>'
```

The resulting `predictions-<batch-id>.jsonl` is immutable. Keep it hidden while
the independent reviewer labels explicit spans. Once every held-out posting has
a human `technical_role` and exhaustive `gold_mentions`, evaluate using the
matching taxonomy snapshot:

```bash
cd backend
uv run python -m skillgap.market.cloud_cli evaluate \
  --drive-root '../data/processed/skill_test_samples' \
  --sample-dir '../data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd' \
  --review-file '../data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd/human-reviews.jsonl' \
  --predictions-file '<predictions-file.jsonl>' \
  --taxonomy-file '<promoted-taxonomy.json>'
```

The review API checks saved labels against their source-text hashes; the
evaluator verifies complete posting keys, prediction source spans, batch/taxonomy
identity and gold span offsets. It reports exact-span and normalized-ID metrics,
Wilson descriptive intervals, posting-cluster bootstrap intervals, pathway
breakdowns and zero-prediction cases. These numbers cannot be reported until
the independent gold labels are actually complete.

## Four-month v4 execution record (2026-10-19)

The approved decisions produced immutable taxonomy
`local-skills/v4-onet31-899dcd368e37` (218 tracked terms: 54 additions to the
164-term v3 baseline, plus four new aliases). Batch
`37c18c779f07364720b38781fb4700f8692ab90e0e9d68561bd61aa436dde29c`
completed dictionary extraction for all 109,814 frozen June–September 2026
postings. Each monthly processed count equals its eligible-posting denominator.
The completed report is in ignored
`data/processed/global_reports/37c18c779f07364720b38781fb4700f8692ab90e0e9d68561bd61aa436dde29c-614a2d49c071.json`.

| Month | Eligible / processed | No tracked skill | Share |
| --- | ---: | ---: | ---: |
| June | 32,068 / 32,068 | 3,511 | 10.95% |
| July | 28,253 / 28,253 | 2,885 | 10.21% |
| August | 24,055 / 24,055 | 2,559 | 10.64% |
| September | 25,438 / 25,438 | 2,604 | 10.24% |

The number of zero-mention postings fell from 11,769 in the completed v3
batch to 11,559 in v4. This indicates additional detected names, **not**
measured recall: none of the 48 development or 200 untouched test review
templates has exhaustive human skill labels yet. Immutable v4 prediction files
were exported for both samples; eight development and 29 test postings have no
predicted skill. Keep the test predictions hidden until blind labels are done.

The production batch is still literal dictionary/alias matching. The optional
pinned `urchade/gliner_small-v2.1` span model completed a local smoke test on
one development posting (31 proposed spans, 25 not in the taxonomy), but has
not been evaluated for accuracy on this corpus and was not used in this batch.
Unmapped proposals require review; they are not automatically new skills.
JobBERT was only piloted for role-title similarity. V4 remains
provisional: it retains broad baseline term `Cybersecurity` and misses known
tool/language names absent from the exact O*NET candidate matches (for example
TeamCity, Bitbucket, Spock, and unprefixed Groovy). Correct these in a new
taxonomy version and rerun every month together, after the development review.
