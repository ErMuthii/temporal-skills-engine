# Structured JSON extraction in ChatGPT or Groq chat

This is a manual **chat lane** for the 433,215-posting high-score archive.
The A40 already returned 37,199 valid structured outputs. Its remaining
`failed`, `output_limit` and `deferred_context` records are useful candidates
for a larger chat model. The exporter reads the A40's saved results, excludes
every `ok` record, and divides candidates deterministically between
ChatGPT and Groq. The two chat providers do not receive the same posting.
This workflow is for bounded batches; manually pasting hundreds of thousands
of postings would be impractical.

The task is **structured extraction**, not the earlier tech/non-tech classifier
labelling. Each posting's output includes `eligibility_evidence`, `is_tech`,
`role`, `pathways`, `languages`, `tools`, `skills`, `libraries_frameworks` and
`certifications`. The batch prompt includes the full scope and JSON schema.
It covers software, cloud/platform, DevOps/SRE, data/AI, cybersecurity,
networks/IT, digital UX/UI, software QA, embedded/hardware, enterprise systems,
technical product delivery, solutions integration, games/graphics/GIS and
other digital work. The provider must copy evidence and extracted item names
from the visible posting text rather than infer them from a title.

## 1. Copy the A40 result parts locally

From the repository root:

```bash
mkdir -p data/processed/extraction_planning/a40-chat-source
rclone --config "$HOME/.config/rclone/tech-extraction.conf" copy \
  gdrive:tech-extraction/runs/high075-buckets-01-47-qwen35-a40-v1/first-run/ \
  data/processed/extraction_planning/a40-chat-source/ \
  --exclude current.jsonl --exclude '*.tmp'
```

This is read-only with respect to the A40 Drive run. It does not restart a
GPU. Keep the downloaded `parts/` folder together; the exporter reads all
sealed parts to decide which postings still need recovery.

## 2. Export small self-contained chat batches

```bash
uv run --project backend python scripts/structured_extraction_chat.py export \
  --provider chatgpt \
  --run-dir data/processed/extraction_planning/a40-chat-source \
  --limit 10 --per-batch 1

uv run --project backend python scripts/structured_extraction_chat.py export \
  --provider groq \
  --run-dir data/processed/extraction_planning/a40-chat-source \
  --limit 10 --per-batch 1
```

The commands write `batch-0001.md`, etc. under
`data/processed/extraction_planning/chat-extraction-recovery/chatgpt/` and
`.../groq/`. Each batch holds the actual instruction, exact schema, short IDs
and one posting. Use `--per-batch 2` or `3` only if the chat can comfortably
return complete JSON for every posting. The default shows up to 12,000
description characters per posting and marks truncation; extract only from
the visible text. The complete original description remains local for identity
checks. `--limit` controls *newly exported* postings; increase it gradually.

The default `--candidates retry` selects A40 failures. To process A40
postings that the GPU never reached, pass `--candidates unattempted` instead;
`--candidates both` permits either. Unattempted mode stays within A40 buckets
01–47 and does not touch the existing Colab or Kaggle buckets. If the A40 is
later restarted, its worker will not automatically know about separate chat
outputs; merge chat `accepted.jsonl` identities into the GPU skip set before
resuming those same buckets to avoid duplicate inference.

## 3. Ask the chat model and save its JSON reply

For each provider, paste one complete `batch-NNNN.md` into that provider's
chat. Ask it to follow the file exactly. Save the entire JSON response as the
matching `batch-NNNN.response.txt` beside the batch file. Do not change
`batch_id` or the short IDs. Each response has this envelope:

```json
{
  "batch_id": "batch-0001",
  "items": [
    {
      "id": "P1",
      "extraction": {
        "eligibility_evidence": null,
        "is_tech": null,
        "role": null,
        "pathways": [],
        "languages": [],
        "tools": [],
        "skills": [],
        "libraries_frameworks": [],
        "certifications": []
      }
    }
  ]
}
```

That null-filled object illustrates the shape, **not a label to copy**.
For a tech posting, the model must supply a source quote, normalized role and
one or more allowed pathways, plus the explicitly named technical items.
Each item has `{"text":"exact source term","requirement":"required"}`
with `preferred` or `mentioned` when that is what the posting says.
For nontech or uncertain postings, `role` is null and the arrays are empty.

## 4. Import validated outputs

Use the actual model name displayed by each chat. For example:

```bash
uv run --project backend python scripts/structured_extraction_chat.py import \
  --provider chatgpt --model "ChatGPT model shown in chat"

uv run --project backend python scripts/structured_extraction_chat.py import \
  --provider groq --model "Groq model shown in chat"
```

The importer requires every ID exactly once, checks the exact extraction
schema, resolves evidence and item names against the text actually shown to
the chat, and records any deterministic repairs. A bad batch stays pending
with a problem in `import-summary.json`; correct its response file and import
again. Successful records go to each provider's `accepted.jsonl` with posting
identity, provider/model, response hash and original source metadata. Imports
are idempotent by posting identity.

To export more unassigned candidates, rerun step 2. Existing exports
are skipped. Use `--again` only to create fresh batches for previously exported
postings that still lack an accepted response.

These chat records are kept separate from the A40's result parts. When
combining providers later, deduplicate by `key` and count only `status=ok`.
Do not present an `output_limit` or failed A40 record as a nontech decision.
