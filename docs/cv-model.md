# CV skill model (per request)

When a student uploads a CV, the fine-tuned GLiNER extractor reads it alongside the dictionary.
It is the project's own trained model, served on every upload. The reported market figures still
come from the dictionary, and only skills the student confirms are saved.

## What the model adds

| Model span | Effect | Shown as |
|---|---|---|
| Overlaps a dictionary match | Confirms it | The skill lists both sources (`found_by`) |
| Maps to a vocabulary skill the dictionary missed (plural, version number, hyphen or case) | Adds the skill as a proposal | "Found by the skill model" |
| Names something the vocabulary does not hold | Listed only | "Skills we don't track yet"; never added to the profile or the gap |

Spans pass the same filters as the vocabulary harvest (`extraction/model_spans.py`): requirement
phrasing, generic words and job titles are dropped, and one-word names need a capital, digit or
symbol. Case-sensitive vocabulary names (Go, R, Word) must keep their listed spelling.

## Serving

- **Loading.** With `CV_MODEL_PATH` set, the API starts loading the model in a background thread
  at start-up (about 8 s on a laptop). `GET /health` reports `cv_model.state` as `disabled`,
  `loading`, `ready` or `failed`, with the model version (folder name and weights hash).
- **Requests.** One worker thread runs the model on the repaired CV text, in 120-word windows,
  at threshold `CV_MODEL_THRESHOLD` (0.5 until chosen on development CVs). The request waits at
  most `CV_MODEL_TIMEOUT_SECONDS` (8 s).
- **Fallback.** If the model is off, still loading, failed or too slow, the upload still succeeds
  with the dictionary result. The response's `model.state` says why, and the page shows "Only
  exact names were matched this time, because …".
- **Privacy.** The CV text stays in the API process: no outside service, nothing logged or stored.

Measured on the development laptop (Apple silicon, CPU only): about 65 ms for a one-page
synthetic CV once warm and 218 ms for the first request. On a synthetic data-engineering CV, the
model confirmed 16 of the dictionary's 18 skills and listed Dagster, ROS2 and Great Expectations
as untracked. It added no vocabulary skill the dictionary had missed, so its main value is the
untracked list and the confirmations. This is one CV, not an evaluation; use `make cv-eval`.

## Deployment

The default backend image is unchanged and does not include the model. To serve it:

```sh
# .env
CV_MODEL=true
CV_MODEL_DIR=./models/artifacts/extractor-v1/results/a0c77ccc362c/final
CV_MODEL_PATH=/models/cv
```

`CV_MODEL=true` installs CPU-only PyTorch (`download.pytorch.org/whl/cpu`) and GLiNER at the
versions in `uv.lock`. The PyPI build of PyTorch bundles CUDA, several gigabytes a CPU server
never uses. The model folder (593 MB, self-contained, loads offline) is mounted read-only at
`/models/cv` and never copied into the image. Allow about 1.5 GB of memory for the model, so a
server running the app, the database and the model needs about 4 GB.

## Evaluation (`make cv-eval`)

Put synthetic CVs (PDF, Word or text) in a folder with `labels.jsonl`, one line per CV:

```json
{"file": "cv-01.pdf", "skills": ["skill:python", "skill:sql"], "untracked": ["Dagster"]}
```

`skills` are the vocabulary skill IDs the CV really shows; `untracked` are real skills or tools in
the CV that the vocabulary does not hold. Then:

```sh
make cv-eval LABELS=path/to/cvs BATCH_ID=<batch> THRESHOLD=0.5
```

The report compares the dictionary alone with the dictionary plus model (precision, recall and F1
with 95% Wilson intervals), scores the untracked list, and lists each CV's false matches and
misses. Choose the threshold on development CVs and keep separate test CVs for one final run.
