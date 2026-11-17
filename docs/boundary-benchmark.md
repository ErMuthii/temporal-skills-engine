# Offline email-boundary comparison

This pilot compares complete job-description spans on manually labelled
development emails. It is a diagnostic for choosing an assisted review method,
not a final model evaluation or a source of new verified labels.

## Prepare once

From the repository root:

```sh
make boundary-benchmark
```

The command prints the private `benchmark_directory` and `comparison_file`.
Currently, the default selects 16 complete independent development labels:
four calibration emails and twelve comparison emails. You may set
`TARGET=... CALIBRATION=... SEED=...` when there are enough completed labels.
Keep at least two comparison emails; the command limits a run to 32 emails.

The ignored `data/processed/boundary_benchmarks/benchmark-*/` snapshot contains:

| File | Meaning |
| --- | --- |
| `manifest.json` | Frozen source, label, sample, split, rule-code and artifact fingerprints. |
| `emails.jsonl` | Selected staged emails with unchanged source line numbers. |
| `references.jsonl` | Private human labels. Never give this file to a parser. |
| `calibration-requests.json` | Numbered emails for prompt development; review labels separately. |
| `comparison-requests.json` | Numbered emails without reference answers. |
| `baseline.jsonl`, `revised.jsonl` | Rule predictions on exactly those emails. |
| `prompt.json`, `response-schema.json` | Starting instructions and expected JSON record shape. |
| `scores/score-*/comparison.json` | Separate calibration/comparison rule scores. |

Files in the snapshot are checked against its manifest before every scoring or
import operation. Make a new snapshot if the source or labels change. Existing
annotations, canonical records, frozen partitions and holdout files are not
modified. The benchmark does not call an API.

The staged text has contact-pattern redaction, but this does **not** guarantee
that every name or private detail was removed. Inspect any numbered requests
before sending them to an external provider. Do not commit or upload the private
snapshot. Local Python with an external API is still cloud processing.

## Produce an external prediction file

Use one chosen model and the same `prompt.json` and `response-schema.json` for
all emails in one run. During prompt development, use the four calibration
requests. Lock the prompt before generating the twelve comparison predictions.
If you revise the prompt, create a new benchmark and record the new version.
Provider/model names, cost and time are recorded from your input; the offline
runner cannot attest what an external service actually used.

Write **one JSON object per line**, copying `message_key` and
`source_content_hash` from each request. A successful no-job response has
`"status": "success", "jobs": []`. Explicit `error` and `truncated`
responses have empty job lists. If an email has no prediction record, the
importer records it as missing. All fields shown below are required, including
nullable company evidence and `review_flags`:

```json
{"message_key":"COPY_FROM_REQUEST","source_content_hash":"COPY_FROM_REQUEST","status":"success","jobs":[{"start_line":7,"end_line":31,"title":"Software Engineer","company":"Example Ltd","company_line":6}],"review_flags":[]}
```

Use inclusive, 1-based source lines. A company can appear just before the job
span, so its evidence line is separate. Use `null` for both company fields when
the company is not explicit. Copy the title from the proposed role span. Do not
rewrite a description or invent missing attachment text. The importer checks
range order, overlaps, source hashes, title presence within the span, and company
evidence. Invalid records count as failures; missing emails do not disappear.
The complete supported flags are in `response-schema.json`.

The `response-schema.json` describes the local JSONL contract. Adapt it to any
provider's particular structured-output restrictions before sending requests;
the offline tool does not perform that conversion or make paid calls.

## Opt-in Groq adapter

The separate `benchmark-groq` command requires a new `source-boundary/v2`
snapshot. The provider returns only `jobs` with `start_line`, `end_line` and
`title`. The adapter adds source IDs and hashes locally, sets company fields to
`null`, and leaves `review_flags` empty. Company extraction is deferred; it is
not needed to compare job boundaries. Old v1 snapshots remain intact but cannot
be sent with the v2 adapter.

The command reads the ignored repository-root `.env`
(`GROQ_API_KEY=...`) or an exported environment variable. Never add the real key
to `.env.example`, the frontend, or a command argument. It uses
`openai/gpt-oss-120b` with Groq's strict JSON schema. Only the numbered text
for the selected cohort and frozen prompt go to the API; local IDs, hashes,
subject and date, reference labels, the raw
MBOX, and the holdout are not sent. Inspect the numbered requests and Groq's
data controls before any real upload. Redaction is incomplete by design.
The adapter uses `httpx`; the earlier Python `urllib` transport was blocked by
Cloudflare 1010. Failure metadata now records only sanitized HTTP/error codes,
never provider response bodies or the API key.

Preflight is local and does not read the key or make network calls:

```sh
./scripts/annotate.sh benchmark-groq \
  --benchmark 'data/processed/boundary_benchmarks/benchmark-ID'
```

After inspecting the **calibration** requests, explicitly authorize that
cohort:

```sh
./scripts/annotate.sh benchmark-groq \
  --benchmark 'data/processed/boundary_benchmarks/benchmark-ID' --send
```

The command writes a private `groq-calibration-predictions.jsonl` plus metadata
next to the snapshot, without modifying labels. It refuses to overwrite an
existing run. HTTP failures, invalid responses, and requests above the default
18,000-character conservative input guard become empty error/invalid records,
not missing emails or silently truncated input. The guard is *not* an exact
token count; use account limits and actual token usage to judge feasibility.
The adapter requests low reasoning effort and caps each completion at 3,072
tokens. Metadata records reported prompt/completion/total tokens by request
ordinal and in aggregate. Provider errors may have no usage record, so these
figures are not necessarily the same as the account dashboard total.
Requests are spaced 65 seconds apart by default and rate-limit errors are
retried twice. `--interval-seconds` and `--max-input-chars` may be adjusted
after checking your account limits. For this pilot, use one frozen model and
prompt, and do not treat its outputs as verified labels.

After reviewing calibration results, the comparison cohort requires its own
explicit invocation (preflight it first, then add `--send`):

```sh
./scripts/annotate.sh benchmark-groq \
  --benchmark 'data/processed/boundary_benchmarks/benchmark-ID' \
  --cohort comparison --send
```

To score, combine the two JSONL prediction files into a new ignored file,
then pass it to `benchmark-import` below. The adapter does not auto-promote or
score its output. The calibration cohort is for prompt iteration; leave the
comparison cohort unseen until the prompt is frozen.

## Import and compare

Use the path and prompt checksum printed by `make boundary-benchmark`:

```sh
./scripts/annotate.sh benchmark-import \
  --benchmark 'data/processed/boundary_benchmarks/benchmark-ID' \
  --predictions '/absolute/path/to/predictions.jsonl' \
  --provider 'provider-name' \
  --model 'model-id' \
  --prompt-sha256 '64-character-checksum'
```

`--cost-usd` and `--elapsed-seconds` are optional. Omit them if unknown rather
than entering zero. An imported run gets its own ignored directory with the raw
and validated predictions, failure reasons, declared provider metadata and a
comparison report. You can rescore the same frozen inputs:

```sh
./scripts/annotate.sh benchmark-score \
  --benchmark 'data/processed/boundary_benchmarks/benchmark-ID' \
  --run 'data/processed/boundary_benchmarks/benchmark-ID/runs/external-ID'
```

The report shows job precision/recall using one-to-one span matches at line IoU
of at least 0.5, exact counts, both start and end boundaries, matched titles,
negative-email false positives, status coverage and per-email counts. Invalid,
failed and missing positive emails reduce recall. They never count as correct
negatives; read precision together with coverage. The earlier `boundary-evaluate`
metric checks internal start boundaries only, so its percentages are not directly
comparable with this report. Company accuracy is unscored because current human
labels do not contain a separate company field.

There is no automatic acceptance decision. After scoring, time correction on a
small set of *different* development emails. Record total review minutes and
missed/extra roles for each method; repeated review of the same email gives a
misleading speed advantage. Keep the frozen holdout untouched during method
selection. Later final evaluation needs new human reference labels independent
of the winning method.
