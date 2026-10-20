# Silver labelling for model training

Silver labels are **unverified language-model output** used to train the learned skill extractor
and the role-eligibility classifier. They are never evaluation data. Evaluation uses human gold
labels: the 48-posting development sample and the untouched 200-posting test sample.

| | Silver labels | Gold labels |
| --- | --- | --- |
| Made by | A language model, via `make silver-label` | A person, in the review workbench |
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
  whole-token occurrence (`C` does not match inside `C++`, `Java` not inside `JavaScript`,
  `R` not inside `R&D`). Matching is case-sensitive and longer spans win overlaps. Surfaces the
  model misquotes are kept in `unlocated_surfaces`, which measures its hallucination rate.

## Scope decisions built into the prompt

These follow `docs/skill-scope-and-onet-staging.md` and the project goal ("tools, skills,
methodologies"). They are policy choices, so change `SYSTEM_PROMPT` deliberately: it is hashed into
the plan, so a new prompt starts a new plan.

- **In scope:** named languages, frameworks, libraries, databases, cloud services, developer and
  delivery tools, operating systems, and named methods or ways of working (CI/CD, TDD, Agile).
- **Out of scope:** soft skills, broad fields, job titles, employers, and **regulations, standards,
  certifications and compliance frameworks** (ISO 27001, SOC 2, PCI-DSS, 21 CFR Part 820, AZ-900),
  plus generic concepts that are not a named tool or method (encryption, access control).
- A first pilot with a looser prompt labelled those standards and concepts as skills, which is
  why the exclusion is explicit. Re-check this on a sample after any prompt change.

## Providers

| Provider | Default model | Cost | Notes |
| --- | --- | --- | --- |
| `groq` (default) | `openai/gpt-oss-120b` | Free tier | Needs `GROQ_API_KEY`; paced requests; token budget per session |
| `anthropic` | `claude-opus-5-5` | Paid API credit | Needs `ANTHROPIC_API_KEY`; `MODEL=claude-haiku-5-5` is far cheaper |

## Running it on the Groq free tier

A dry run reads local data, sends nothing and prints the plan, strata and a rough token estimate:

```sh
make silver-label COUNT=300 DEV_SAMPLE_DIRS="/abs/path/to/dev-sample"
```

Add `SEND=1` to transmit posting titles and descriptions to Groq. A pilot measured about 2,000
tokens per posting (instructions + text + reasoning + answer), so a 200,000-token daily allowance
covers roughly 90 postings. Each session stops by itself once it has spent `TOKEN_BUDGET` tokens (default
180,000) and the same command resumes the same plan tomorrow:

```sh
make silver-label COUNT=300 SEND=1 DEV_SAMPLE_DIRS="..."              # day 1, ~90 postings
make silver-label COUNT=300 SEND=1 DEV_SAMPLE_DIRS="..."              # day 2, continues
make silver-label COUNT=300 SEND=1 TOKEN_BUDGET=30000 DEV_SAMPLE_DIRS="..."  # small first session
```

Keep `COUNT`, `SEED`, `MAX_CHARS` and `DEV_SAMPLE_DIRS` identical between sessions; changing them
creates a new plan. The first real session reports `measured_tokens_per_posting`; use it to
judge how many days a plan needs. A long rate limit (daily cap) pauses the run without recording
failures. Shorter limits are retried automatically and requests are paced.

A few hundred well-labelled postings are enough to start fine-tuning an extractor: each contains
many mentions. Capping `MAX_CHARS` saves little (the instructions dominate) and biases the sample
toward short postings, so the default of 20,000 is recommended.

## Running it on Anthropic

```sh
make silver-label PROVIDER=anthropic COUNT=2000 MODEL=claude-haiku-5-5 SEND=1 DEV_SAMPLE_DIRS="..."
```

The dry run prints an estimated cost for each model. It excludes thinking tokens, so real cost is
higher; run a small pilot first.

## Labelling by hand in a chat assistant

When the API allowance is used up, any chat assistant can do the same job. The export command
writes ready-to-paste batches of postings that still have no label; the import command checks
the replies and stores them in the same plan.

```sh
RUN=data/processed/silver_labels/<plan-id>        # the folder printed by make silver-label
make silver-chat-export RUN_DIR=$RUN LIMIT=12     # 12 postings = 3 batches (default 4 each)
```

1. Open a **new chat** with the assistant. Paste the whole of `$RUN/chat/batch-001.md` as one
   message. It contains the instructions, the reply format and four postings.
2. The assistant should reply with a single JSON block. Copy the whole reply and save it as
   `$RUN/chat/batch-001.response.txt` (the name must match the batch). Extra chatter around the
   JSON is fine.
3. Repeat for each batch. Start a new chat every 3–4 batches: long chats drift from the
   instructions.
4. Import what you have, as often as you like:

```sh
make silver-chat-import RUN_DIR=$RUN MODEL_NAME="ChatGPT"
```

The import prints how many labels it stored and a list of problems (unreadable reply, a posting
missing from the reply, an unknown id). Fix a problem by pasting that batch again, or export again
with `AGAIN=1` to get fresh batches for only the postings that are still unlabelled. Importing
twice is safe.

**Using an agent instead of pasting.** If the other assistant is an agent that can read and write
files and run commands in this repository, give it
[silver-labelling-agent-prompt.md](silver-labelling-agent-prompt.md) instead. It does the loop
itself, imports after every batch so nothing is lost when its budget runs out, and stops with a
report.

Things to know:

- **Spans are still located by the script.** The chat only names skills; offsets come from the
  exact text, so a misquoted skill is logged as unlocated instead of guessed.
- **Provenance is recorded.** Each label carries `provider: chat_manual` and the `MODEL_NAME`
  you give, and the final manifest counts labels by source. Use one consistent name per assistant.
- **Mixed sources are fine for training, but note them.** A weaker assistant gives weaker labels;
  spot-check a sample against your gold labels before trusting them.
- **Privacy.** The posting text goes to that provider. The postings are public data, but check the
  provider's data-use settings and the OpenJobData terms before pasting.
- **Finishing.** When nothing remains, rerun the normal `make silver-label ... SEND=1` command
  once. It finds nothing to send and writes the final manifest.

## Failures and resuming

Failures (refusals, invalid output, API errors) are written to `failures.jsonl` and are never
treated as postings with no skills. A rerun retries only postings that have no stored label.
Requests already in flight when a session stops are saved, because they were paid for.

## Leakage rules

- At least one `--exclude-sample-dir` is required; the Makefile always excludes the untouched
  test sample. Pass **every** development sample you review through `DEV_SAMPLE_DIRS`.
- Exclusion is by posting key **and** by description hash, so duplicated text cannot leak.
- Excluded samples must belong to the same corpus and match their manifest checksums.
- Nothing is truncated: postings above `--max-chars` are skipped instead.

## Outputs

Written to ignored `data/processed/silver_labels/<plan-id>/`: `plan.json`, `labels.jsonl`
(no description text; join on `posting_key` and `text_sha256`), `failures.jsonl` and, when
complete, an immutable `manifest.json` with the provider, model, prompt hash, usage and
limitations.

## Known limitations

- The corpus only contains postings the title rules admitted, so eligibility negatives are limited
  to that rule's false admissions. Learning to recover roles the rule missed needs rejected
  postings from the raw source files.
- Selection is stratified by pathway and month with square-root allocation, so small pathways are
  over-represented relative to the corpus. Weight accordingly in any corpus-level statistic.
- Every occurrence of a returned surface is labelled, so very short skill names can create false
  positives in unrelated sentences. Spot-check a sample before training.
- A free-tier open model is a weaker labeller than a frontier model. Measure its labels against
  your gold development set before trusting them as training data.
