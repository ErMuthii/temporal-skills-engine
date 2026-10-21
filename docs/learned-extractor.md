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
- Only postings a human marked technical are scored. Incomplete reviews are refused unless
  `PARTIAL=1`, and then the output is labelled partial.
- **Choose the threshold on the development sample only.** Run the untouched 200-posting test
  sample once, with the model and threshold already fixed.
- `LABELS=project` gives the base model the project's five labels; `single` matches fine-tuning.

## Status

Verified: data builder on real silver labels (34 postings, 685 spans, 0.4% dropped), a real
2-step CPU fine-tune that saves a loadable model, and the evaluator on partial gold labels.
Not done: a GPU training run and any accuracy claim. No fine-tuned model is wired into the
extraction batch, and nothing here changes the published dictionary results.
