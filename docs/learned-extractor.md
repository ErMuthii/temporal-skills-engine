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
`training.json` records the dataset hashes, base revision and hyperparameters.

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
