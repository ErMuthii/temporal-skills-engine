# Learned skill extractor (GLiNER fine-tuning)

The production batch is a literal dictionary. This track tests whether a fine-tuned span model
finds skills the dictionary misses (new tools, aliases), and at what precision cost. It is an
experiment until it beats the dictionary on **human gold labels** it never trained on.

```text
silver labels  ->  extractor-data  ->  extractor-train (GPU)  ->  extractor-eval  <-  gold labels
(training only)    GLiNER windows      fine-tuned model           dev sample, then test sample once
```

## 1. Build training windows

```sh
make extractor-data SILVER_RUNS="/abs/path/silver_labels/<plan-id>" DEV_SAMPLE_DIRS="/abs/dev-sample ..."
```

- Uses only postings the model marked as clear technical roles; borderline and non-digital
  postings are skipped.
- Re-checks every labelled posting against the evaluation samples (by key and text hash) and
  drops overlaps, even if they were labelled before a sample was added. The test sample is always
  excluded.
- Spans are aligned to GLiNER's own tokenizer; spans that do not land on token boundaries, or are
  wider than 12 words, are dropped and counted. Windows of ~120 words never cut through a span.
- One label (`technical skill`), so the few hundred labels are not split across categories.
- The validation split is silver too. It is for early stopping and is **not** an accuracy number.
- About 58% of windows contain no skill (benefits and boilerplate). That is realistic, but biases
  a model toward under-predicting; compare recall against the dictionary before trusting it.

## 2. Fine-tune

Run on a GPU. The code path is verified on a CPU for 2 steps; real training needs Colab.

```sh
make extractor-train DATASET_DIR=data/processed/extractor_data/<id> OUTPUT_DIR=models/artifacts/extractor-v1
```

Install with `uv sync --extra extractor-training`. Model weights stay out of Git. The output
`training.json` records the dataset hashes, base revision and hyperparameters, and `history.json`
holds the training and validation loss at each logged step (for the learning-curve plot).

Every window is trained with the fixed label set `["technical skill"]`. Without it, a batch where
no window contains a skill (most windows contain none) has no label classes and GLiNER's loss
fails with a reshape error; a real CPU run caught this.

### Colab GPU run (recommended)

```sh
make extractor-bundle DATASET_DIR=data/processed/extractor_data/<id> \
  DEV_SAMPLE_DIR=data/processed/skill_dev_samples/evaluations/<dev-id>
```

This writes `data/processed/colab_extractor/<id12>/` with a checksummed ZIP (package source, the
training windows and the development sample with its human reviews) and a matching notebook. The
ZIP holds posting text, so keep it on private Drive only. Upload the ZIP to
`My Drive/TemporalSkillsEngine/extractor/`, open the notebook in Colab with a T4 GPU, and run the
cells in order. It trains, plots the loss curves, scores the dictionary, the untuned base model and
the fine-tuned model against the human gold labels, and saves everything to Drive under
`extractor/results/<id12>/`. Download `final/` into `models/artifacts/` for local use. The
notebook never overwrites a previous run and ships with empty outputs; re-run it to see results.

What to show a reader: the loss curve (the model fits the silver labels), then the gold table
(whether it beats the dictionary). The first is not evidence of accuracy; only the second is.

## 3. Evaluate against human gold labels

```sh
make extractor-eval SAMPLE_DIR=data/processed/skill_dev_samples/evaluations/<dev-id> \
  DICTIONARY=1 MODELS="base=/path/to/base finetuned=/path/to/model" THRESHOLDS="0.3 0.5 0.7" \
  LABELS=project PARTIAL=1
```

- Reports exact-span and lenient (IoU >= 0.5, one-to-one) precision, recall and F1, with Wilson
  and posting-clustered bootstrap intervals, using the project's existing metric code.
- Also reports **skill-level** scores (`skill_exact`, `skill_lenient_iou_0.5`): one item per
  distinct skill surface per posting. The human gold labels each skill once, while an extractor
  marks every mention, so span-level scores count repeats as false positives. Skill-level is the
  fair headline and matches the market statistics (postings per skill). Strict means the same
  surface (case and spacing ignored, any occurrence); lenient also accepts overlapping mentions.
  Surfaces are not merged across aliases, so "AWS" and "Amazon Web Services" are different skills.
- **Scope audit.** The project counts named tools and specific methods, not generic concepts. If
  `scope-audit.json` sits in the sample folder (or `--scope-audit` is given), the report adds
  `skill_in_scope_*` scores that leave the listed concept surfaces out of both sides (a predicted
  concept is neither a hit nor a false positive), and `out_of_scope_found` (how many of those
  concepts were found, reported separately). The file lists surfaces, not postings. The current one
  was written by a language model, not a person: **read it and move surfaces between its lists
  before relying on those scores.** Borderline surfaces are counted in scope, which is the
  stricter choice.
- Only postings a human marked technical are scored. Incomplete reviews are refused unless
  `PARTIAL=1`, and then the output is labelled partial.
- **Choose the threshold on the development sample only.** Run the untouched 200-posting test
  sample once, with the model and threshold already fixed.
- `LABELS=project` gives the base model the project's five labels; `single` matches fine-tuning.

## Status

First GPU run (Colab T4, 432 s, dataset `a0c77ccc362c`, 5 epochs, silver validation loss flat
after about epoch 1.5). Scored on the development sample, **12 technical postings with 130 human
gold skills** (35 of the 48 postings are still unreviewed, so this is partial and preliminary).
Skill-level, lenient, threshold 0.5. "In scope" leaves out 28 gold skills (22%) that the audit
judges to be generic concepts (for example design patterns, data structures, distributed systems);
the remaining 102 are named tools and specific methods.

| | All 130: P / R / F1 | In scope (102): P / R / F1 | Concepts found (of 28) |
| --- | ---: | ---: | ---: |
| Dictionary | 0.50 / 0.37 / 0.42 | 0.48 / 0.42 / 0.45 | 5 |
| Base GLiNER, untuned | 0.42 / 0.58 / 0.49 | 0.42 / 0.73 / 0.53 | 2 |
| **Fine-tuned** | 0.65 / 0.69 / 0.67 | 0.65 / 0.87 / 0.74 | 1 |

- On named tools and methods the fine-tuned model finds about 87% of what the human labelled
  (dictionary 42%), with the same 0.65 precision. Thresholds 0.3 to 0.7 move its in-scope F1 between
  0.69 and 0.76, which is within noise on 12 postings.
- It finds almost none of the generic concepts (1 of 28), by design: the silver guideline excluded
  them. That is consistent with the scope, not a defect, and it is why the concepts are reported
  apart. The dictionary finds 5 of 28 only because its taxonomy has a few broad terms.
- Boundary differences ("Groovy" vs "Groovy scripting") still fail even the lenient match.

Results are saved under `data/processed/extractor_eval/` (ignored by Git). Not done: the
200-posting test sample (it has no human reviews yet) and any claim beyond this development
sample. No fine-tuned model is wired into the extraction batch, and nothing here changes the
published dictionary results.
