# Learned role-eligibility classifier

The frozen corpus admits postings by **title rules**. Your audit found they let in some
non-software roles (food-safety and manufacturing "quality assurance", coating "application
development") and miss some digital-tooling roles ("IC Design Engineer"). This experiment asks
whether a small model that also reads the description does better. It is a **comparison on the
side**: nothing here changes the frozen corpus, its denominators, or any published result.

```text
silver labels (training only) --> classifier --> scored on 48 blind human reviews (never trained on)
                                       \--> corpus audit: postings it questions, for human review
```

## How it is built

- **Training data:** clear technical and non-technical silver labels from the silver-label runs.
  Borderline labels are not used. Every training posting is checked against the 200-posting test
  sample, both 48-posting development samples and the eligibility gold sample, by posting key and
  by description hash.
- **Gold:** the 48 blind human eligibility reviews (15 technical, 33 not), in three strata: rule
  accepted, rejected with a tech hint, rejected at random. They score the model and never train it.
- **Four variants:** title TF-IDF; title + description TF-IDF; JobBERT-v2 title embeddings; and
  TF-IDF + JobBERT. All use class-balanced logistic regression.
- **Synthetic easy negatives:** about 90 hand-written generic non-digital job titles (nurse,
  barista, forklift operator and so on; `eligibility_negatives.py`). They are needed because all of
  the silver non-technical examples are *hard* negatives (QA inspectors that the rule let in), so a
  model trained on them alone has never seen an obviously non-digital role. Every variant is
  reported with and without them.

## First run: 87 training postings (gold, 48 rows, default 0.5 cut-off)

| | Precision | Recall | F1 | Accuracy | AUC | False admissions | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Existing title rule** | 0.88 | 0.93 | 0.90 | **0.94** | n/a | 2 | 1 |
| Title TF-IDF | 0.34 | 1.00 | 0.51 | 0.40 | 0.97 | 29 | 0 |
| Title TF-IDF + easy negatives | 0.71 | 1.00 | 0.83 | 0.88 | 0.98 | 6 | 0 |
| Title + description + easy negatives | 0.65 | 1.00 | 0.79 | 0.83 | 0.98 | 8 | 0 |
| JobBERT titles + easy negatives | 0.58 | 0.93 | 0.72 | 0.77 | 0.97 | 10 | 1 |
| TF-IDF + JobBERT + easy negatives | 0.60 | 1.00 | 0.75 | 0.79 | 0.98 | 10 | 0 |

Trained on 87 postings (77 technical, 10 not). With 48 gold rows every interval is wide (the report
has Wilson intervals); treat differences of a few rows as noise.

## Rerun with all 300 silver labels (2026-10-21)

The silver plan finished (251 technical, 28 not digital tech, 21 borderline unused), so the
training set grew from 87 to 279 postings plus the same easy negatives. Same 48 gold rows, never
trained on. Run folder: `data/processed/eligibility_model/run-2026-10-21-full300/`.

| | At 0.5: accuracy | At the silver-chosen cut-off: precision | recall | accuracy | False admissions | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Existing title rule** | n/a | 0.88 | 0.93 | **0.94** | 2 | 1 |
| Title TF-IDF + easy negatives | 0.83 | 0.65 | 1.00 | 0.83 | 8 | 0 |
| Title + description + easy negatives | 0.79 | 0.65 | 1.00 | 0.83 | 8 | 0 |
| JobBERT titles | 0.62 | 1.00 | 0.87 | **0.96** | 0 | 2 |
| JobBERT titles + easy negatives | 0.81 | 1.00 | 0.80 | 0.94 | 0 | 3 |
| TF-IDF + JobBERT + easy negatives | 0.77 | 1.00 | 0.80 | 0.94 | 0 | 3 |

- The cut-off is chosen from silver cross-validation only, never from the gold rows. For the
  JobBERT variants that cut-off (0.74 to 0.82) removes every false admission.
- **JobBERT titles now match the title rule (0.94 to 0.96 against 0.94), with no false
  admissions, but it misses 2 to 3 technical roles.** On 48 rows that is one or two postings, so
  this is a tie, not a win. The variant was picked after seeing these 48 rows, so a fresh
  eligibility sample is needed before claiming anything.
- Going from 10 to 28 non-technical examples is what changed JobBERT from unusable at 0.5
  (accuracy 0.62) to competitive once the cut-off is set from silver data.

## What the first run (87 postings) showed

1. **The model ranks well but is poorly calibrated without easy negatives.** AUC is about 0.97 for
   every variant, yet the plain variants call nearly everything technical at 0.5. A threshold chosen
   from silver cross-validation does not fix it, because the silver negatives are the wrong kind.
   Easy negatives fix most of it (accuracy from 0.33–0.58 to 0.77–0.88).
2. **It does not beat the title rule yet.** On rule-admitted postings the model and the rule tie
   (14 of 16): both wrongly admit "Control Systems & Modeling Engineer, R&D" and "Clinical Data
   Analyst II", the false admissions your audit documented. On random rejected postings both are
   perfect. On rejected postings with tech hints the model **recovers "IC Design Engineer"** (the
   rule's miss) but is fooled by tech-flavoured non-tech roles such as "Electrical Engineer - CxA
   Data Centre", so the rule is still better overall.
3. **The cause is data, not method.** Ten non-technical examples cannot teach the model what a
   clinical-data or control-systems role looks like. More hard negatives come from continued
   silver labelling (about 15% of labelled postings are not digital tech).

## Corpus audit: the postings it questions

Scoring all 109,719 frozen postings takes about 25 seconds. The model gives **1,311 (1.2%)** a
technical probability below 0.2, and **1,310 of them are in the `quality_assurance` family**
(9.8% of that family). Almost none are anywhere else. The most questioned titles are "Quality
Assurance Technician" (150), "Quality Assurance Specialist" (105), "Quality Assurance Coordinator"
(62), "Quality Assurance Manager" (37) and "Quality Assurance Inspector" (30).

This independently supports the false-admission problem in the corpus audit and sizes it, but it is
a **list for review, not a correction**: the model learned from few examples, some "Quality
Assurance Specialist" postings may be genuine software QA, and the 0.2 cut-off is arbitrary. The
report includes the 150 lowest-scoring and 150 random questioned postings for a human to read.

## Running it

```sh
make eligibility-train SILVER_RUNS="data/processed/silver_labels/<plan-id>" \
  DEV_SAMPLE_DIRS="<dev sample dirs>" OUTPUT_DIR=data/processed/eligibility_model/run-<date>
make eligibility-audit MODEL="<OUTPUT_DIR>/model-title_description_tfidf+easy_negatives.joblib" \
  OUTPUT=<OUTPUT_DIR>/audit.json SILVER_RUNS="data/processed/silver_labels/<plan-id>"
```

The first run downloads JobBERT-v2 (needs the `role-model` extra). Rerun after more labels arrive
and compare the table. Outputs live in ignored `data/processed/`; model files stay out of Git.

## Limits

- The training labels are unverified silver output, and the non-technical class is tiny.
- The 48 gold rows are development data. Comparing variants on them is mild tuning, and a fresh
  reserved eligibility sample is needed before any final accuracy claim.
- Silver postings all passed the title rules, so the model cannot learn to recover roles the rule
  missed; that needs rejected postings from the raw source files.
- No model is wired into the corpus, and any change to eligibility needs a new corpus version.
