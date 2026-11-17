# Broad tech eligibility training

The first-pass classifier reads mixed public OpenJobData source records before title
admission. Its job is to retain plausible technology work for one later LLM extraction.
It is independent of the historical six-pathway classifier and does not replace a published
corpus. The broad scope is defined in `market/eligibility_training.py` and fingerprinted in
each training run.

## Scope

Include primary work in software/web/mobile; cloud/platform engineering; DevOps, DevSecOps,
SRE and release engineering; data/AI/ML/BI; cybersecurity; networks and IT support; digital
UX/UI/product/interaction design and UX research; manual/software QA and test automation;
embedded/firmware/robotics/IoT; computing hardware, digital electronics and semiconductor
design; enterprise/ERP/CRM systems; technical digital-product ownership and delivery;
technical solutions, integration and implementation; games/AR/VR, technical art, GIS,
scientific computing and developer documentation. The list is inclusive, not exhaustive.

Coding, a named technology and membership of the six existing pathways are not required.
Digital UX/UI roles count even without code. Employer industry is never a veto. Generic
office-software use does not by itself make a role technical. Insufficient description
evidence is labelled `uncertain`, not forced into the negative class.

## Source and sample

The original archives are under `My Drive/TemporalSkillsEngine/OpenJobData/raw/`, governed
by the `plans/full-*.json` manifest. The currently pinned plan was acquired as of 13 October
2026; it cannot supply postings that arrived after that cutoff.

`sample` selects a bounded set of raw active/change/closed files, checks their checksums,
and reads Parquet in batches. It does not call the old title admission function. Source
partition months and posting months are balanced separately. Every usable posting has a
random sampling route; broad title cues additionally enrich uncommon role families. These
cues determine training sample composition, never the job's label or admission.

Each record keeps its lifecycle/posting key, title, up to 1,000 prepared description
characters, original description hash, input hash, source revision/file/row hashes,
collection time and posting date. Repeated lifecycle records and same-employer exact-text
duplicates are not repeatedly labelled. Existing reserved sample keys and text hashes are
excluded when their folders are supplied through `--protected-root`.

```sh
uv run --project backend --extra global-data python -m skillgap.market.eligibility_training sample \
  --drive-root "/path/to/My Drive/TemporalSkillsEngine/OpenJobData" \
  --plan "/path/to/My Drive/TemporalSkillsEngine/OpenJobData/plans/full-<id>.json" \
  --output-root data/processed/eligibility_training \
  --protected-root data/processed/skill_test_samples \
  --protected-root data/processed/skill_dev_samples \
  --protected-root data/processed/eligibility_review \
  --count 5000
```

This bounded sample is training data, not a scan of all source records. The manifest records
the actual selected files, counts and months. Run on Colab with the Drive mount, or read the
same archives through the Mac's Drive mount. Only selected files are read.

The initial 28 October run read 549,265 raw source rows across 18 files and saved 5,000
deduplicated examples in `data/processed/eligibility_training/62579034eb9a71bbae14dcf5`.
Every posting month from January 2025 through October 2026 is represented. Sampling cues
retrieved 295 cloud/platform, 244 DevOps/SRE and 220 UX/UI examples, alongside other families
and randomly sampled mixed jobs. These are sample groups, not confirmed tech labels.

## Groq labels

```sh
make tech-filter-label SAMPLE=data/processed/eligibility_training/<sample-id>
```

The labeller uses the existing ignored `.env` `GROQ_API_KEY`, `openai/gpt-oss-120b`, and
structured JSON. Public title/description evidence is sent to Groq; the key is never printed
or stored in a dataset. Each response maps back to exactly the supplied posting keys.

Successful batches are saved immediately under `labels/<label-run-id>/batch-*.json`, with input
hashes, prompt/model fingerprints and token usage. A rerun skips completed records. The
default session token budget is the existing 180,000-token allowance, and requests are
paced. Quota or budget stops leave pending records explicitly unlabelled. Rerun the same
command when quota is available. `TOKENS` sets an explicit session allowance.

## CPU training

If Groq allowance is unavailable, continue with the same sample and saved labels using
the [chat labelling workflow](tech-filter-chat-labelling.md). It exports only pending
postings, imports replies offline, and preserves each model's provenance. The classifier
can train on the combined Groq and chat labels with the command below.

```sh
make tech-filter-train SAMPLE=data/processed/eligibility_training/<sample-id> \
  LABELS=data/processed/eligibility_training/<sample-id>/labels/<label-run-id>
```

Tech/nontech labels train a single binary classifier; uncertain labels stay out. Title
word features (1–2 grams, up to 15,000), title character features (3–5 grams, up to 25,000),
and description word features (1–2 grams, up to 30,000) use sparse TF-IDF. Tokenisation
preserves names such as C++, C# and .NET. Balanced logistic regression uses liblinear,
C=1 and a fixed seed. No embedding model, GPU, gold-report runner or synthetic easy-negative
augmentation is involved.

Outputs are ignored `models/artifacts/eligibility_filter/<model-id>/model.joblib` and
`manifest.json`. Pending labels and class counts are recorded, so an initial model trained
on a partial labelling run is distinguishable from the final 5,000-record run. Adding labels
and training again creates a new model snapshot. `score_records` reuses the exact vectorizers
and preprocessing. Choosing the retention cutoff and filtering all original records are the
next phase; this training command does not admit/reject any corpus records.

## Initial saved model: 28 October 2026

The first bounded Groq run stopped at its session token allowance after labelling 348
postings: 223 tech, 116 nontech and 9 uncertain. The CPU classifier trained on the 339
resolved labels, with 39,253 sparse features. The saved model is approximately 1.8 MB.
Its training data includes 13 positive cloud/platform examples, 21 DevOps/SRE examples
and 22 UX/UI examples; every sampling group has positive tech examples.

The remaining 4,652 sample records are pending. This is an initial training snapshot,
not the completed 5,000-record labelling run. Current artifacts are:

- Sample: `data/processed/eligibility_training/62579034eb9a71bbae14dcf5/`
- Labels: `data/processed/eligibility_training/62579034eb9a71bbae14dcf5/labels/fd345ff54d98fc98/`
- Model and manifest: `models/artifacts/eligibility_filter/a65a8d693b3c58bfdbb779d1/`
- Run status: `data/processed/eligibility_training/run_status.json`

When Groq allowance is available, resume and then create an updated model with:

```sh
make tech-filter-label SAMPLE=data/processed/eligibility_training/62579034eb9a71bbae14dcf5
make tech-filter-train SAMPLE=data/processed/eligibility_training/62579034eb9a71bbae14dcf5 \
  LABELS=data/processed/eligibility_training/62579034eb9a71bbae14dcf5/labels/fd345ff54d98fc98
```

## Completed training: 29 October 2026

All 5,000 sample records are now labelled, with zero pending: 3,266 tech, 1,611 nontech
and 123 uncertain. The 384 Groq labels and 4,616 imported chat labels retain separate
provider/model provenance. The chat model name was not recorded. These counts describe
the deliberately enriched training sample.

The completed CPU training run used all 4,877 resolved labels and excluded the 123
uncertain labels. It saved 68,963 sparse features and the fitted logistic regression in
`models/artifacts/eligibility_filter/93d4882877d2a844b0d6e05e/model.joblib`, with a matching
`manifest.json`. The shared `data/processed/eligibility_training/run_status.json` points
to this completed snapshot. Earlier model snapshots remain available.

The next phase is selecting the retention cutoff and running the saved classifier over
the full raw archive in batches, then sending the retained tech cohort for LLM extraction.

The [archive filtering workflow](tech-filter-archive.md) now records the selected 0.14
cutoff, cross-fitted LLM-label agreement figures, notebook, and resumable full-source runner.
