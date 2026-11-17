# Label the broad tech sample in a chat

This uses the same export → chat → save reply → import workflow as silver skill labelling.
The task here is simpler: assign `tech`, `nontech` or `uncertain`, plus a short role family
and reason. It does not extract skills. Use the chat model you select; the export/import
commands run offline and do not use Groq or any other API key. Chat account limits still apply.

At the start of the chat workflow, 384 Groq labels were already saved and 4,616 postings
remained. On 29 October, all 5,000 labels were imported and the classifier was trained on
4,877 resolved examples: 3,266 tech and 1,611 nontech. The 123 uncertain labels were excluded.
The commands below remain available for resuming a partial run or working with a new sample.
The full scope includes cloud/platform, DevOps/SRE, UX/UI engineering/design/research,
software, data/AI, security, IT support, embedded/hardware, enterprise systems and other
digital work. Each exported batch repeats the full definition, including ambiguous-role
and employer-industry guidance.

Run these commands from the repository root:

```sh
SAMPLE=data/processed/eligibility_training/62579034eb9a71bbae14dcf5
LABELS=$SAMPLE/labels/fd345ff54d98fc98
CHAT=$LABELS/chat

make tech-filter-chat-export SAMPLE="$SAMPLE"
```

The default is 20 postings per batch: 4,616 pending postings become 231 batches. To export
just the next 100 postings, use `LIMIT=100`; to make smaller batches, use `PER_BATCH=10`.
An ordinary export skips both saved labels and already exported postings. `AGAIN=1`
creates fresh batches for postings that are still unlabelled, including prior exports.

## Plain chat

1. Open `$CHAT/batch-001.md`. Paste the entire file into the chat, or attach it and ask
   the model to read every posting and follow its instructions. Each batch is self-contained.
2. Save the complete JSON reply as `$CHAT/batch-001.response.txt`. Keep the matching batch
   number and the returned `batch_id`. Short IDs such as `P1` map back to real postings locally.
3. Import the reply, using the actual model name shown in your chat. Replace the example
   name below; if unknown, record `ChatGPT (model not recorded)` instead of guessing.

```sh
make tech-filter-chat-import SAMPLE="$SAMPLE" MODEL_NAME="ChatGPT (model not recorded)"
```

4. Continue with `batch-002.md`, saving `batch-002.response.txt`, and so on. Import after
   each batch or a few batches. Each import prints `labelled`, `pending` and `problems`.
   If a reply is missing IDs, duplicates an ID, or names the wrong batch, redo that batch;
   the importer keeps the batch pending. Re-importing completed replies does not add duplicates.
   Already saved Groq labels are never overwritten, including if Groq completed another
   posting after it was exported for chat.

Every checkpoint records `provider=chat_manual`, the supplied model name, source text
hashes, prompt hash and response-file hash. Chat token usage is marked unrecorded;
the zero in the API-usage field is not a claim that the chat used no tokens. Training
records each provider/model separately in `label_sources`; the root run manifest retains
the original Groq configuration for API resumption.

When you have imported more labels, train a new model snapshot:

```sh
make tech-filter-train SAMPLE="$SAMPLE" LABELS="$LABELS"
```

## A model with repository access

If the other model can read files and run commands in this repository, give it
[tech-filter-labelling-agent-prompt.md](tech-filter-labelling-agent-prompt.md). It can read
one batch, write its reply and import it before moving on. A chat without local file
access needs the manual steps above.

## What the Groq traceback meant

`Groq returned labels for a different set of postings` means one response did not match
the requested posting IDs. That error does not establish that tokens were exhausted.
The 384 completed labels survived; the failed batch was not imported. The API path now
stops with `invalid_response_membership` or `invalid_response_schema`, saves its token
usage in a failure checkpoint, and writes a summary instead of raising that traceback.

OpenAI's [ChatGPT documentation](https://learn.chatgpt.com/docs/use-chatgpt) describes
working from pasted context and attached files. This project supplies the batching and
local import steps; ChatGPT does not need direct access to the original Google Drive archive.
