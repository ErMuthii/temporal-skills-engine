# JobBERT-v2 title eligibility pilot

This is an isolated development experiment. It does **not** change the frozen
OpenJobData corpus, PostgreSQL rows, dictionary skill mentions, or public charts.

## Why v2 first

[JobBERT-v2](https://huggingface.co/TechWolf/JobBERT-v2) is an English job-title
similarity model. Its model card gives the asymmetric `anchor` title encoding
path used by this adapter. The authors' [v3 comparison](https://arxiv.org/html/2507.21609v1)
reports a slightly higher English title-matching MAP for v2 than v3. That
benchmark does not measure technical-job eligibility on our corpus, so it is
only a reason to *pilot* v2, not to adopt it without local evaluation.

JobBERT is not an explicit skill-span extractor. The existing description-based
dictionary output remains a separate pipeline. A title can suggest a role
family but cannot prove which skills appear in the description.

## Current pilot

`backend/src/skillgap/market/role_matcher.py` pins the model revision, encodes
titles with the model's `anchor` projection, and ranks each title against a
versioned bank of positive role-family and nearby non-tech prototypes. The
proposed decision is `accept`, `reject`, or `review`. The 0.03 cosine-score
margin is an **untuned abstention heuristic**; neither it nor the prototype
bank is a calibrated probability. Each output includes the baseline family,
nearest examples, and scores for error inspection.

The 48-record saved eligibility sample was selected from nine verified source
files and has 16 records in each of three strata: regex-accepted, rejected
with a technology hint, and other rejected. It is useful for development
diagnostics. Because the prototype bank was informed by an earlier exploratory
audit of this corpus, this sample is **not an untouched final test set**. Its
review template was blank at the start of this pilot. Do not present its pooled
accuracy as a population estimate.

The first Colab run used pinned revision
`99bb455558be0040a64d5ba9beddaa9d646a75ca` and saved predictions beside
the sample in Drive as `jobbert-v2-pilot-v1.jsonl` with metadata. The saved
rerunnable notebook writes `jobbert-v2-pilot-v1b.jsonl` because its code checksum
also includes the later corpus-preview routine. The score bank is unchanged. It completed
without a model-loading or adapter error. It proposed 17 accepts, 28 rejects,
and 3 reviews. Relative to the current title rule, 2 accepted records became
rejects; among the 32 rejected records, 3 became accepts and 3 became reviews.
These are **disagreements, not correct/incorrect counts**. Qualitative checks
show useful rejection of a power-control engineer and clinical-data analyst,
but suspicious admissions of a general automotive consultant and a commodity
planning analyst. The rejected “IC Design Engineer” remained rejected despite
software-tooling evidence in its description. That is a concrete limit of a
title-only model and a reason not to auto-process the whole corpus yet.

To run on a local copy of that frozen sample:

```sh
make install-role-model
make role-pilot-score SAMPLE_DIR=/absolute/path/to/sample \
  OUTPUT=data/processed/role_pilots/jobbert-v2-pilot-v1.jsonl
make role-pilot-evaluate SAMPLE_DIR=/absolute/path/to/sample \
  PREDICTIONS=data/processed/role_pilots/jobbert-v2-pilot-v1.jsonl \
  REVIEWS=/absolute/path/to/independently-reviewed.jsonl
```

The commands refuse a changed source checksum, partial source inventory,
duplicate/missing review keys, and overwriting different pilot results.
Predictions and metadata should stay in ignored/private data storage, not Git.

## Blind eligibility-review workbench

The admin sidebar now has **Global corpus → Role eligibility**. Run the local
backend with `make dev-review-backend`, sign in with the allowlisted Clerk admin
account, and open `/admin/global/eligibility`. Download only `manifest.json` and
`sample.jsonl` from the private 48-row Drive sample folder. Import those two
files in the workbench; its checksum and complete-source checks reject changed
or partial inputs. The data and saved decisions live under ignored
`data/processed/eligibility_review/`, not in Git or the public database.

The screen deliberately returns only title, description, date and source hash.
It does **not** return the current rule's stratum, predicted family, or
JobBERT prediction. Mark every row technical or non-technical; add a brief
evidence note for ambiguous cases. Saved decisions can be revised. Export is
enabled only when all rows are reviewed. Save the exported JSONL privately,
then run `make role-pilot-evaluate` with that file. This development sample
can reveal errors and guide changes but cannot be called an untouched test.

The separate Colab sampler now accepts `--exclude-sample-dir` when creating a
new sample from the same frozen source plan. Use a new seed and output folder;
it validates the earlier sample checksum and excludes its posting keys before
sampling. Reserve that disjoint sample for a later independent evaluation.
Do not import it into the routine development review or tune thresholds on it.

The existing [GLiNER suggestion engine](../backend/src/skillgap/annotation/suggestions.py)
and dictionary matcher solve a different question: **which named skills are
explicitly present in a description?** They retain character offsets and
reject model spans that do not exactly match source text. JobBERT-v2 must not
be used as evidence that Python, React, or any other skill was mentioned.

A separate `role-corpus-preview` command verifies the 109,814-posting frozen
corpus checksum and scores at most 1,024 of its **already accepted** records.
It confirms the batch path and immutable IDs without changing eligibility. It
cannot assess rejected-source recall. No unrestricted full-corpus model run is
enabled until the evaluation gate below is met.

The first 256-posting preview completed in Colab against the verified
`postings.jsonl` checksum; 232 titles were unique. JobBERT proposed 227 accepts,
23 rejects, and 6 reviews. These first records are not a random sample and the
counts are only a mechanical integration result, not a quality estimate. The
private preview output is saved under Drive `evaluations/role_pilots/`.

## Gate before a full-corpus rerun

1. Review a fresh, disjoint holdout from the frozen source. Write an explicit
   scope policy for software, data, cyber, cloud, software QA, embedded systems,
   hardware, clinical-data, and MarTech edge cases. Review title **and**
   description without seeing model predictions.
2. Report by stratum: false admissions, recovered technical roles among current
   rejects, and model abstentions. Include a confusion table for each role
   family and inspect the QA/application false positives and software-tooling
   misses noted in `docs/global-corpus-audit.md`. Estimate corpus-level effects
   only with appropriate stratum weights and source-file coverage caveats.
3. If acceptable, freeze a new eligibility version and produce a sidecar keyed
   by immutable source/posting IDs. Do not overwrite the original corpus. Batch
   **unique titles** when scoring the full corpus, checkpoint outputs, and
   reconcile posting-level deduplication before recomputing trend denominators.
4. Re-audit description-based skill mentions separately. New role inclusion
   changes the denominator even when skill extraction logic is unchanged.

Until this gate is met, `review` and model-positive regex-reject cases are
review candidates, not silently accepted jobs. This protects the existing
market statistics from a broad title-similarity model's false positives.
