# Retention cutoff and full archive filtering

The completed classifier uses cutoff **0.14**. A scorable posting with a score at or
above 0.14 is retained as a candidate for the later LLM step. Records with missing,
short or oversized descriptions, invalid dates/identities, or incompatible event
metadata go into a separate unresolved queue. Matching input fingerprints from the
123 training-uncertain records are also preserved in that queue.

## Why this cutoff

Five grouped folds refit both TF-IDF vectorizers and logistic regression. Identical
prepared descriptions stay in the same fold. The largest cutoff at or below 0.50
must retain at least 98% of LLM-labelled tech examples overall and 95% within each
sampling cue group containing at least 20 tech examples. This selected 0.14:

| Cross-fitted agreement with LLM labels | Cutoff 0.50 | Cutoff 0.14 |
| --- | ---: | ---: |
| Tech examples retained (recall) | 93.75% | 99.63% |
| Tech label among retained (precision) | 93.38% | 80.29% |
| LLM tech examples rejected | 204 | 12 |
| LLM nontech examples retained | 217 | 799 |

At 0.14 the cloud/platform and DevOps/SRE cue groups retain 100% of their tech-labelled
examples, and UX/UI retains 99.51%. These are development agreement estimates against
LLM-generated labels. The cutoff was selected on these same out-of-fold scores, so the
numbers are not an independent final assessment or human-gold accuracy. Scores are
not calibrated probabilities. The sample was deliberately enriched for role groups;
its retained percentage does not predict the full archive's tech share.

The report and bound policy are in:
`data/processed/eligibility_policy/f9670dfd7c976a41630b88f0/`.

## Notebook and figures

Open `notebooks/tech_filter_classifier.ipynb`. It contains the actual pre-rendered:

1. Training label balance.
2. Recall/precision/retention versus cutoff.
3. Cross-fitted confusion matrix against LLM labels.
4. Cross-fitted score distributions.
5. Tech retention by sampling cue group, including cloud, DevOps and UX/UI.

Each figure is also exported as PNG and PDF in the analysis folder's `figures/`.
The notebook includes a final archive-outcome plot that becomes available when the
archive pass and consolidation finish. It keeps raw event counts and deduplicated
identity counts separate.

For a local interactive session, use the project environment with matplotlib and Jupyter:

```sh
uv run --project backend --with matplotlib --with jupyter jupyter notebook notebooks/tech_filter_classifier.ipynb
```

`data/processed/eligibility_filter/tech-filter-runtime.zip` is a whitelisted CPU runtime
for Colab. The notebook includes an upload/install/mount cell. The ZIP includes public
training data and labels, source, the fitted model, the analysis and the acquisition plan;
it excludes API keys, private CV/email data, reserved review samples, and raw archives.
Inference package versions are pinned from the policy. Colab output should go to Drive,
while temporary SQLite indexes and downloads stay in `/content` outside Drive.

## Archive runner

The pinned plan contains all 438 declared source files, totalling 52.02 GB, acquired as
of 13 October 2026. It includes active snapshots, changes and closures. The posting-date
window starts on 1 January 2025 and includes the partial October 2026 source month.
This source cannot supply postings acquired after its as-of date.

The runner bypasses the old title admission gate. It scores Parquet in batches of 128,
reuses scores for identical prepared inputs, preserves full retained descriptions,
and saves one checksum-verified checkpoint per source file. On the Mac, `origin` mode
downloads one source at a time from the immutable public repository revision and checks
its size/hash against the Drive acquisition plan. Each temporary download is removed
after that source finishes. This avoids hydrating a 52 GB Drive cache onto a Mac with
about 19 GB free. `SOURCE_MODE=drive DRIVE_ROOT=...` reads the mounted archive instead.
No LLM/API inference, GPU or API credential is used in this phase.

After all sources finish, disk-backed consolidation keeps a lifecycle if any observed
version passed, selects its highest-scoring retained version, and removes identical
company/title/description copies. Legacy identities are shadowed only by matching,
equally or more strongly retained explicit copies. Legacy reopen ambiguity and source
date conflicts remain in provenance. Exact-text deduplication can merge identical
vacancies. Unresolved source rows use distinct provenance keys, not fabricated job IDs.

The temporary SQLite database follows the existing project's consolidation approach;
it is a rebuildable processing index, not a new application datastore. PostgreSQL
remains the application source of truth. Use one worker for each output run folder.

```sh
MODEL_DIR=models/artifacts/eligibility_filter/93d4882877d2a844b0d6e05e
POLICY=data/processed/eligibility_policy/f9670dfd7c976a41630b88f0/policy.json
PLAN=data/processed/eligibility_filter/archive-plan.json

make tech-filter-archive MODEL_DIR="$MODEL_DIR" POLICY="$POLICY" PLAN="$PLAN"
```

This starts/resumes every remaining source. Use `MAX_FILES=2` for a bounded invocation.
Keep the Mac awake for a local run. Completed source checkpoints survive interruption;
an interrupted source is redone. Moving the whole output run folder to another machine
preserves completed work; the scratch cache is optional and can be rebuilt. Do not start
another worker against the same output folder while the current one is running.

The storage-efficient worker automatically resumes compatible existing runs. Internal
event parts can omit the description of a losing lifecycle version while preserving its
score, text hash and raw source pointer. The eventual selected retained/unresolved version
must have its full description; consolidation checks this before export. Body-owner indexes
are rebuilt from completed parts when a scratch cache is missing. Executions and per-source
checkpoints record worker hashes, including the upgrade from the initial worker.

The selected description is the highest-scoring observed version and can be later than
`posted_at`. Use observation/source provenance to define temporal analyses; do not present
this selected description as a guaranteed copy of the job's original published text.
Disk-space guards preserve checkpoints and stop if consolidation needs more free storage.

## Current execution and outputs

The full CPU worker was started on 29 October 2026. Progress lives in:

- `data/processed/eligibility_filter/worker.json`: process metadata and command.
- `data/processed/eligibility_filter/archive-filter.log`: live source-file progress.
- `data/processed/eligibility_filter/archive/a116a63056f4530e74a01da1/status.json`: phase,
  completed source files, event counts, and final consolidated counts when complete.

A run is complete only when `complete` is true after all 438 sources and consolidation.
Candidate counts from a subset of event files are not a final cohort size. Final files:

- `retained.jsonl.gz`: deduplicated tech candidates, with full descriptions for the LLM.
- `rejected.jsonl.gz`: compact rejected records with scores and raw source pointers.
- `unresolved.jsonl.gz`: records needing better evidence or source recovery.
- `outside_date_window.jsonl.gz`: source records outside the requested posting window.

Every output retains source revision/file/row provenance, classifier score, model hash,
and policy ID. A retained classification is a candidate decision; the later LLM can
confirm tech eligibility from the full text while extracting structured fields.

## Background recovery

After transient DNS/TLS connection failures, the Mac batch job is launched through
`scripts/run_tech_filter_worker.py --record data/processed/eligibility_filter/worker.json`.
This job-scoped supervisor uses the already installed `truststore` package for native
trusted certificate stores, with certificate and hostname verification enabled. HTTPX
documents this supported configuration in its [SSL guide](https://www.python-httpx.org/advanced/ssl/).

Transient connection/time-out failures retry after 30 seconds, increasing to at most
five minutes between attempts. Completed file checkpoints are reused. Data, integrity,
disk-space and other non-network failures stop for investigation; an explicit interrupt
also stops the job. The supervisor exits when the worker completes. Its idle-sleep
assertion is tied to that lifetime. `worker.json` records the supervisor and child PIDs
and whether the batch is running, waiting to retry, stopped or complete. Do not launch
a second worker while this supervisor is running or waiting for a network retry.
