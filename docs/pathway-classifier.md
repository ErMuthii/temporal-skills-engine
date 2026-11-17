# Pathway classifier (per request)

On the gap page, "Closest to your skills" ranks the six pathways with a logistic regression that
runs on every request, and explains each score by the student's own skills. Roles are still ranked
by cosine similarity of shared skills, in a separate list.

## How it works (`pathway-classifier/v1`)

- **Training (offline).** `make pathway-model BATCH_ID=<batch>` fits scikit-learn's
  `LogisticRegression` (C = 1.0, lbfgs, seed 20261023) on the binary skill indicators of the
  co-occurrence training split (four fifths of postings with at least one tracked skill, chosen by
  posting key), scores it once on the held-out fifth, and stores the pathways, skill features,
  coefficients, intercepts, held-out metrics and parameters in `market_pathway_models`
  (migration 0017). It is the same model as `make nearest-eval` evaluates. `REBUILD=1` trains again.
- **Serving (per request).** `GET /market/batches/{batch}/nearest` reads the stored weights once
  per training run and process, then computes softmax scores for the student's confirmed skills
  in plain Python (about 0.04 ms). The API image needs no model file and no scikit-learn.
- **Explanation.** A skill's contribution to a pathway is its coefficient minus its mean
  coefficient across the six pathways; softmax does not change when every pathway shifts by the
  same amount, so only this difference carries meaning. The interface lists up to three skills
  that push towards each pathway and up to two that pull away. Skills the model never saw are
  counted and left out.
- **Wording.** Scores are shown as "model score N of 100" and add up to 100 across pathways. They
  describe which postings the student's skills resemble, not which career fits them.

## Results on the current batch (`5d10aaaf…`)

| Measure | Value |
|---|---|
| Training / held-out postings | 81,618 / 20,413 |
| Macro-F1 (cosine baseline) | 0.760 (0.688) |
| Accuracy (largest pathway alone) | 0.781 (0.378) |
| Expected calibration error (10 bins) | 0.041 |
| Per-pathway F1 | cybersecurity 0.83, data and AI 0.82, software engineering 0.80, infrastructure 0.73, mobile 0.72, quality assurance 0.66 |

An expected calibration error of 0.041 means that, on held-out postings, the top score was on
average about 4 points away from how often the top pathway was right.

## States

| State | Meaning | Interface |
|---|---|---|
| `ready` | Model stored and at least one of the student's skills is known to it | Pathways by the model, roles by similarity |
| `not_built` | No model for this batch | The earlier cosine list of pathways and roles |
| `no_skills` / `no_known_features` | Nothing to score | The cosine list, if any |

## Limits

Pathway labels come from title rules, so the model learns to reproduce those rules from skills;
it does not measure career fit. Larger pathways have larger intercepts, so a balanced skill set
leans towards software engineering. Retraining is needed for each new batch.
