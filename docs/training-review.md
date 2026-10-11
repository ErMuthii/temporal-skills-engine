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

1. Open **Review training emails** on the overview.
2. Read every source email; label all role boundaries and relevance, including
   non-tech roles. Do not treat splitter candidates as ground truth.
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
