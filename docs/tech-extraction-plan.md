# Broad tech LLM extraction: schema and cost plan

This is the proposed replacement extraction track for the broad first-pass cohort. It does
not change the frozen dictionary cohort or publish LLM results into the application. The
contract and offline planner are in `backend/src/skillgap/market/extraction_plan.py`.

## Measured result, 30 October 2026

The completed census verified the retained/unresolved gzip hashes against the completed archive.
The 2,153,695 retained candidates contain **9,490,360,066 description characters**, averaging
**4,406.55 characters per posting**. Tokenizing a uniform sample of 4,096 retained postings
projects **4,712,851,998 input tokens**, including **1,298 prompt/schema/formatting tokens per
request**. Approximate sampling variation alone is ±8.80 million tokens; this does not account
for differences in provider schema/chat serialization. No extraction text was truncated.

For all retained candidates, one request per posting, USD with 10% retry allowance:

| Total billed output tokens per job | Groq Batch 20B | Groq Batch 120B |
| --- | ---: | ---: |
| 300 | $301.01 | $602.03 |
| 700 | $443.16 | $886.31 |
| 1,500 | $727.44 | $1,454.89 |

Without that allowance the 700-token scenario is $402.87/$805.74. These numbers include
output/reasoning **assumptions**, not output measured from a paid run. They are materially
larger than the earlier conversational few-dollar estimates, which do not apply to this cohort.
Rate sources and the formula appear below. Results and reproduction metadata are saved in
`data/processed/extraction_planning/archive-a116a630/{inventory,cost-report}.json`.

At a $0.59/hour GPU reference rate, the same retained cohort would take/cost:

| Assumed completed jobs per second | Compute hours | Compute cost |
| --- | ---: | ---: |
| 1 | 598.25 | $352.97 |
| 5 | 119.65 | $70.59 |
| 10 | 59.82 | $35.30 |
| 20 | 29.91 | $17.65 |

These speeds are **unmeasured sensitivity scenarios**, not expected L4/A40 performance.
A $0.59/hour GPU would need to sustain approximately 0.876 complete jobs/second to beat the
20B batch 700-token base bill on compute cost alone, and about **24.93 jobs/second to finish
this cohort within 24 hours**. At $0.89/hour the compute break-even speed is 1.322 jobs/second.
This is why a cheap hourly rental does not establish a cheap or timely extraction run.

Unresolved census (separate from the costs above):

| Bucket | Records | Action before temporal use |
| --- | ---: | --- |
| Usable text, metadata repair | 1,077,615 | Repair date/identity; 1,077,320 carry missing-date reason |
| Missing description | 236,841 | Recover source text |
| Description shorter than 200 characters | 91,300 | Inspect/recover context; do not assume nontech |
| Truncated oversized description | 4 | Recover complete source text |
| Eligibility uncertainty only | 190 | Ready for LLM eligibility/extraction |

Extracting all metadata-repair text would add approximately **$218.41 (20B)** or
**$436.82 (120B)** at 700 billed output tokens plus 10% retry allowance; their dates would
still be unresolved. The 190 ready records add less than $0.10 under that scenario.
The retained cohort also has 33,936 posting-date conflicts flagged in provenance; preserve these
flags when producing temporal statistics rather than allowing the LLM to guess dates.

The first-pass archive finished all 438 files at 06:13 EAT on 30 October 2026. Its source
snapshot ends on **13 October 2026**, with posting dates from 1 January 2025. Consolidation
produced 2,153,695 retained candidates and 1,405,950 unresolved records. Retained means
candidate, not confirmed tech. The LLM performs eligibility and extraction together.

## One posting, one result

| Field | Meaning |
| --- | --- |
| `is_tech` | `true`, `false`, or `null` when evidence is insufficient |
| `eligibility_evidence` | One short exact quote from the input, or `null` |
| `role` | Normalized job role, or `null` for nontech/uncertain |
| `pathways` | All applicable broad work families; not limited to the legacy six pathways |
| `languages` | Programming, query and markup languages |
| `tools` | Tools, platforms, databases, cloud services, operating systems and enterprise apps |
| `skills` | Specific technical capabilities, methods and practices |
| `libraries_frameworks` | Software libraries and frameworks |
| `certifications` | Named technical professional credentials |

Each extraction item contains `text` (copied exactly from the posting) and `requirement`
(`required`, `preferred`, `mentioned`). A technology must be relevant to the job's actual
duties or requirements. No inferred prerequisites, guessed requirements, invented technologies,
numeric confidence, or output restricted to the 426-term dictionary. Generic office software
use does not make a job tech. Alias/canonical-ID linking happens locally afterwards, preserving
the original surface and avoiding payment for the model to rewrite the same vocabulary.

Pathways cover software/web, mobile, cloud/platform, DevOps/SRE, data/AI/BI, cybersecurity,
networks/IT support, UX/UI/design, software QA, embedded/robotics, computing hardware,
enterprise systems, technical product/delivery, solutions/integration, games/graphics/GIS,
and other digital tech. They can overlap. They are a new extraction taxonomy, not a migration
of the application's existing six-pathway profiles.

Synthetic example for `Required: Python and Terraform. Operate Kubernetes clusters.`:

```json
{
  "is_tech": true,
  "eligibility_evidence": "Operate Kubernetes clusters.",
  "role": "Platform engineer",
  "pathways": ["cloud_platform", "devops_sre"],
  "languages": [{"text": "Python", "requirement": "required"}],
  "tools": [
    {"text": "Terraform", "requirement": "required"},
    {"text": "Kubernetes", "requirement": "mentioned"}
  ],
  "skills": [],
  "libraries_frameworks": [],
  "certifications": []
}
```

All fields are required; missing information uses `null` or empty arrays. Nontech and uncertain
results have `role: null` and empty arrays. The provider-independent Pydantic contract forbids
extra fields; local grounding rejects extracted surfaces absent from the supplied text.
Strict schema adherence controls structure; it does not establish the truth of a classification.

The application should attach `posting_key`, selected `text_sha256`, source revision/file/row
pointer, posted and observed timestamps, eligibility-policy ID, schema/prompt hash, provider/model,
request ID, extraction timestamp and actual token usage **locally**. These fields should not be
generated by the LLM. The full source record remains authoritative. Reuse results by exact input
hash + prompt/schema/model/settings, and map responses by request/custom ID rather than order.

## Offline measurement

Run from the repository root with the backend environment. `tokenizers` is used only for the
estimate; it is already installed with the project's model tooling. No inference/API key is used.

```sh
backend/.venv/bin/python -m skillgap.market.extraction_plan inventory \
  --archive data/processed/eligibility_filter/archive/a116a63056f4530e74a01da1 \
  --output data/processed/extraction_planning/archive-a116a630 --sample-size 4096

backend/.venv/bin/python -m skillgap.market.extraction_plan estimate \
  --output data/processed/extraction_planning/archive-a116a630 \
  --tokenizer data/processed/extraction_planning/tokenizer/tokenizer.json
```

The tokenizer is the public `openai/gpt-oss-20b` tokenizer at immutable revision
`6cee5e81ee83917806bbde320786a8fb61efebee`. Its source metadata is saved beside the tokenizer.
No model weights were downloaded and no postings were uploaded. The planner streams both gzip
files, verifies their compressed hashes against the completed archive and counts every record
and character. It tokenizes a uniform reservoir of up to 4,096 real postings per usable bucket.
This avoids loading the archive or millions of tokenized sequences into the 8GB Mac's RAM.

`inventory.json` has exact counts and character totals. `cost-report.json` has projected token
totals and sample variation, tokenizer/prompt/schema hashes, price sources, output scenarios,
and GPU break-even speeds. The report exports the exact JSON Schema and system prompt.
The total bill is an **estimate**, not a quote: model-generated output and hidden reasoning
do not exist yet. The input projection also includes an explicit chat/schema formatting allowance.

## Costs and execution choices

Groq published synchronous rates per million tokens checked on 30 October 2026:

| Model | Input | Output | Batch input | Batch output |
| --- | ---: | ---: | ---: | ---: |
| GPT-OSS 20B | $0.075 | $0.30 | $0.0375 | $0.15 |
| GPT-OSS 120B | $0.15 | $0.60 | $0.075 | $0.30 |

Sources: [20B model](https://console.groq.com/docs/model/openai/gpt-oss-20b),
[120B model](https://console.groq.com/docs/model/openai/gpt-oss-120b),
[50% batch discount and supported models](https://console.groq.com/docs/batch).
Both support [strict JSON Schema output](https://console.groq.com/docs/structured-outputs).
No prompt-cache discount is assumed. Dollar figures are USD before tax/currency fees.

`cost = (input_tokens × input_rate + output_tokens × output_rate) / 1,000,000`.
The three scenarios use **300, 700, or 1,500 total billed output tokens per posting**,
including visible JSON and hidden reasoning. They are budget sensitivities, not measured model
output lengths. A separate 10% allowance models retries; it is not a guaranteed upper bound.
Every row is budgeted as an extraction request even if the model eventually says nontech.

GPU cost depends on the actual complete job-processing rate, including tokenization, prefill,
JSON generation, reasoning, schema constraints and I/O. Token speeds quoted for individual chat
responses are not an aggregate throughput estimate. The planner shows assumed 1/5/10/20 jobs/s
at published reference hourly prices: L4/A40 $0.59, RTX 4090 $0.89, L40S $1.09
([Runpod pricing](https://www.runpod.io/pricing)). These prices are page-listed reference rates,
not reserved capacity or a claim of model fit/speed. Storage, startup, transfer, idle time and
retries are additional. A span-only GLiNER run does not replace the role/pathway/eligibility LLM
task, so its runtime is not used to claim a full-JSON cost.

## Handling unresolved records

Missing or very short descriptions cannot be made complete by an LLM. Truncated descriptions
require raw-source recovery before full extraction. Records with substantive text but missing
dates/identity or lifecycle issues can be classified as text, but still need metadata repair
before inclusion in temporal statistics. Only records uncertain purely about tech eligibility
are immediately ready to join extraction. Their counts and incremental costs are separate.

Descriptions for retained candidates are full selected lifecycle versions; the first-pass
1,000-character evidence string is not the extraction input. Do not silently truncate extraction
text to save money. If a chosen model cannot fit a full posting plus prompt/output, use explicitly
tracked overlapping chunks and merge mentions, preserving the whole-job eligibility decision.

## Future run mechanics

Prepare small request shards incrementally, checkpoint each response and reuse successful
results. Groq allows up to 50,000 JSONL lines and 200MB per file; split on **both** limits,
leaving room below the byte limit. Its documented processing window is 24 hours to 7 days and
expiration is possible; the project deadline must be considered separately from price.
Batch transport does not amortize the prompt: the present estimate repeats it for each job.
Packing multiple jobs into one model request could reduce prompt overhead but requires a new
multi-item schema, output/identity handling and a fresh estimate.

The Mac currently has limited free disk, so do not materialize all expanded input shards locally.
Stream a bounded queue, store results in the project data area/private Drive, and retain source
provenance. No provider has been selected and no paid extraction job has been submitted.
