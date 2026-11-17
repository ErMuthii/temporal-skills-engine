# Training-pool review and vocabulary curation

The development labels and training labels are separate. The frozen holdout is
not available in either dashboard queue. This stage prepares training data; it
does not fit a model yet.

## Curate the revised development labels

Open **Annotate verified tech skills**, expand **Vocabulary curation**, then
load the curation queue. Each unmapped term shows an exact vocabulary match when
one exists and links back to its source role. Select mappings only after reading
the source context, then save the revised label. Loading curation is read-only.
Refresh the queue after saving to see the remaining terms.

The v3 local vocabulary adds 33 distinct concepts observed in the reviewed
labels. Existing IDs are retained; v1 and v2 annotations remain readable and are
not automatically rewritten. The vocabulary is a project-specific technical
catalogue, not a claim to cover every technology. Tools, platforms and broad
technical competencies have separate IDs. Soft skills remain outside this
experiment's annotation scope.

Do not automatically interpret `Oracle`, `Fusion BI`, `Streams`, or `relational`
as a particular technology. Check compound spans such as `DAMs/WAFs`: those may
need separate source spans rather than one invented combined skill. Whitespace
and uncovered-vocabulary flags are prompts for inspection, not confirmed errors.

## Prepare training batches

From the repository root:

```sh
make training-sample
```

The default is 20 **emails**, not 20 roles or skill mentions. Each email may
contain multiple jobs. Sampling uses only the frozen `train_pool`, takes one
representative per exact-duplicate group, and balances years. It is not a
representative survey of the Kenyan labour market. A manifest binds the sample
to source checksums and frozen partitions. Re-running reuses the batch.

To append more emails later without reshuffling the existing batch:

```sh
make training-sample TARGET=40
```

Shrinking a batch, changing its seed, or changing frozen inputs is rejected.
Existing human labels are never replaced by sampling.

## Review roles before skills

Before rebuilding the working canonical dataset after editing existing email
labels, run the non-destructive refresh audit:

```sh
make dataset-refresh-audit
make boundary-evaluate
```

The first command rebuilds into a new ignored `data/processed/dataset_refreshes/`
directory, compares changed records and eligibility, then checks every existing
skill label and suggestion against the proposed canonical text and partition.
It flags removed/boundary-changed records, ineligible roles, stale source hashes,
incorrect spans, overlapping suggestions and duplicate records. It **never**
replaces the working dataset, relocates offsets, deletes labels, regenerates
suggestions or changes the frozen split. If an input changes during the audit,
the command fails; the snapshot is not approval to overwrite the dataset.

Review `blocking_issues` in the printed audit path before any normal dataset
build. Correct mistaken email relevance labels through the development dashboard.
If a role truly ceased to be eligible or its boundaries changed, preserve its
old annotation/proposal in a separate private archive and explicitly adjudicate
the replacement; do not silently shift spans. Archiving/adjudication is not
automated by this command. Rerun the audit after those decisions. The existing
`build-training-dataset` command is a write operation, not a guarded audit: do
not run it while blockers remain or use an old audit after further edits.

The second command compares original and revised splitting on the same reviewed
development sample, writing proposed candidates and comparison metrics separately
under `data/processed/boundary_evaluations/`. It does not overwrite the candidate
or quarantine files bound into the frozen split. These are small, unweighted
development diagnostics, not archive-wide accuracy or untouched test results.
Do not rerun `split-vacancies` against the frozen source files to get new proposals.

1. Open **Review training emails** on the overview.
2. Click **Prefill proposed boundaries**. Proposed titles and source-line ranges
   become editable drafts only; relevance, scope and dates remain unknown.
   Read the whole email, correct ranges, remove false positives, add missing roles
   and label relevance including non-tech roles. For an unsupported layout, no
   whole-email fallback is accepted automatically: enter the boundaries manually.
   Check **I checked all boundaries, missing roles and technical relevance**
   before saving an assisted job-alert label. Any role edit clears confirmation.
   To insert a missed role between proposals, click **Add another role**, fill
   its fields, then use **Move up** / **Move down** in its header. Moving a role
   preserves all of its fields and any active source-line picker; it does not
   change the line ranges. Keep roles in source order with non-overlapping
   inclusive ranges. Reordering clears confirmation and stays unsaved until you
   explicitly save the label. The same controls work when revising saved labels.
   Saved assisted labels preserve the boundary-rule version; merely loading drafts
   makes no file changes. Development email review stays independent and has no
   proposal button. The protected holdout is never exposed.
3. Use explicit posting dates only when present. Email time remains the observed
   time, not an inferred posting date. Kenyan source curation is not verified
   work location.
4. Once the batch is reviewed, build canonical rows from both label queues:

```sh
make build-training-dataset
```

Only reviewed role spans enter the canonical dataset; unreviewed emails do not.
The skill queue includes only verified tech roles without exact duplicates.
The usual `make build-dataset` also includes the training label file when it
exists, preventing subsequent rebuilds from dropping reviewed training roles.

5. Open **Annotate training skills**. Mark exact technical skill phrases, their
   vocabulary IDs (or unmapped labels), and requirement context.
6. Optionally generate proposals after role verification:

```sh
make train-skill-suggest
```

The first five proposal roles are reserved for blind manual review. Proposal
files are separate for training and development. Assistance is recorded on human
labels and is not independent evaluation evidence. Do not regenerate development
proposals just to update vocabulary mappings; preserve original run provenance.

7. Audit and freeze completed annotations:

```sh
make skill-evaluate
make skill-export
```

Audits include both queues and report proposal diagnostics by partition as well
as review method. Export requires all currently eligible skill roles to have a
completed decision; deferred roles are not complete. Snapshots are immutable and
include source partitions, taxonomy, input fingerprints and assistance metadata.
No random vacancy-level train/test resplitting is allowed.

## Private file layout

| Purpose | Development | Training pool |
| --- | --- | --- |
| Email sample | `review_sample.jsonl` | `train_review_sample.jsonl` |
| Human role labels | `alert_labels.jsonl` | `train_alert_labels.jsonl` |
| Human skill labels | `skill_labels.jsonl` | `train_skill_labels.jsonl` |
| Unverified proposals | `skill_suggestions.jsonl` | `train_skill_suggestions.jsonl` |

These files live under ignored `data/annotations/`. The shared canonical dataset
preserves each row's original partition. Review APIs are opt-in and local to the
development environment; production cannot expose them. `queue=holdout` is not
an accepted API parameter. Commit source code and synthetic tests, not real emails,
labels, reports, model checkpoints or dataset snapshots.
