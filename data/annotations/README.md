# Human review rubric

The sample, labels and evaluation report in this directory are private local
files. Git ignores them. Keep this rubric in version control so decisions can
be repeated consistently.

## Review unit

The unit is one staged email alert. Read its full line-numbered text before
deciding. The review command does not show the splitter's proposed titles or
counts, so the human labels can serve as an independent reference.

- **Job alert:** the message advertises at least one actual role, internship or
  contract opening. Label each distinct role block. A single role advertising
  several identical openings is one role block here; headcount is a later field.
- **Not a job:** no actual vacancy is advertised, such as a training event,
  scholarship or general announcement.
- **Unclear:** the available email evidence is too incomplete to decide.

For each role, mark the first and last source lines that support that vacancy.
Ranges are inclusive, ordered and may not overlap. Give the role title supported
by the text; enter `Unknown role` if there is no explicit title. Do not turn an
email subject describing a digest into the title of every role.

## Scope and dates

- **Tech relevance = yes** when the role's main work concerns software, data,
  IT infrastructure, cybersecurity or closely related technical practice.
  Incidental use of office software in an HR or sales role is `no`.
- **Market scope** describes Kenyan relevance or location eligibility. Record
  its evidence separately: `explicit_in_role` when the role block states it,
  `explicit_in_alert` when a digest-wide statement states it, or
  `source_curation` when Kenya is inferred solely because the university
  circulated the opportunity to Kenyan students. Source curation does **not**
  verify the job's work location. Use `remote_eligible` only when the alert
  explicitly permits applicants working from Kenya; use `outside_kenya` for
  explicit overseas location without Kenyan eligibility. If there is no
  defensible scope, choose `unclear` with `unknown` evidence.
- **Posting date** is entered only when the alert explicitly gives the original
  publication date. A closing deadline and the email's sent date are different
  facts. Leave posting date blank if it is not stated. The email sent date is
  already preserved as the observation date in the staged source.

The first sample deliberately includes every alert with an explicit heading
detected by the baseline splitter, then selects fallback cases across years.
This is useful for finding errors. Unweighted metrics from that sample should
not be described as estimates for the whole archive.

Labels created before the evidence-basis field may carry an unspecified basis.
For the current university-curated archive, the reviewer clarified that the
Kenya choices came from source curation, not verified role locations.
`./scripts/annotate.sh backfill-scope-basis` previews a one-time backfill;
adding `--apply` saves a checksum-verifiable copy of the old labels before
marking legacy Kenya choices as `source_curation`. Revisit individual labels
when a role or whole email explicitly states a different scope or location.

## Local workflow

From the repository root:

```bash
make split-vacancies
make annotation-sample
make annotation-audit MBOX="../Capstone Job Alerts.mbox"
make annotation-review-fallback
make annotation-evaluate
```

To use the browser instead of the terminal, run `make dev-review-backend` and
`make dev-frontend` in separate terminals, then open `http://127.0.0.1:5173`.
Choose **Open local review workspace**. The backend is explicitly opt-in and
binds to loopback; the normal Compose stack does not expose review endpoints.
The browser uses these same private sample and label files. Keep one reviewer
session open at a time, and do not run the terminal reviewer simultaneously.

`annotation-review` handles one alert and saves its label before returning.
`annotation-review-fallback` chooses only fallback cases, without changing the
fixed sample or hiding the source text from the reviewer. The audit writes
aggregate cue counts to `format_audit.json`. With `MBOX`, it also counts HTML
headings, list items, table rows and MIME alternatives in the original messages.
It never exports subjects, message text, addresses, links or message keys.
Cue presence is not a count of jobs, and this intentionally enriched sample is
not representative of all alerts.
Repeat the review command as time allows. In the review prompt, `s` saves a deferred decision
and moves forward on the next run; `q` quits without saving that alert. To
review several in one session, run `./scripts/annotate.sh review --max-items 10`.
To revise one label, use its full message key with `--message-key KEY --replace`.
The sample command refuses to overwrite an existing sample unless `--force` is
specified. Replacing a sample can invalidate labels already recorded for it.

The evaluation report contains count accuracy, mean absolute count error,
internal boundary precision and recall (within two source lines), and exact
title match rate for alerts whose vacancy count was correct. Undefined rates
are `null` until supporting labels exist. Its explicit-market-scope count
excludes labels supported only by source curation. Previously reviewed fallback
emails are development examples; do not treat their metrics as final held-out
performance.

Before further tuning, run `make freeze-split` once. This creates a private,
checksum-bound assignment of usable alerts to development, untouched holdout,
and train pool. The existing enriched review sample is development data; exact
repeated source/candidate text is grouped with it to avoid leakage. Do not
regenerate or inspect the holdout to guide splitter changes. `make build-dataset`
then exports only completed human-reviewed role spans and a private aggregate
quality report; rerun it after adding labels. These rows do not yet contain
skill spans or normalized skill IDs, so they are not a skill-extraction
training set.

## Skill review rubric

After `make build-dataset`, the private browser workspace has a separate
**Annotate verified tech skills** queue. Only completed human-reviewed tech
roles are eligible; it does not show proposed splitter segments or holdout
alerts. Select the smallest exact phrase naming a skill or tool. The saved
range is zero-based, end-exclusive, and counted in Unicode characters within
the canonical vacancy text. Annotate each distinct explicit occurrence; do
not infer an unstated skill from the job title or employer. Avoid overlapping
spans.

Use `required` only when the advert requires the skill, `preferred` for a
clearly optional advantage, `mentioned` when it is named without either
qualification, and `unclear` when the wording cannot resolve that distinction.
Choose a local taxonomy ID only when its meaning matches the phrase; otherwise
mark it `unmapped` and retain the source term for later curation. The taxonomy
is a provisional local vocabulary, not a claim of ESCO equivalence. Use **No
explicit skills** for a genuinely skill-free description and **Defer** when
evidence is uncertain. Skill labels are private and separate from the
canonical vacancy dataset; they are not yet a training export.

## Model assistance

`make skill-suggest` generates private GLiNER proposals after the optional
dependencies are installed. The five earliest verified tech role IDs are
reserved for a manual pilot. Their proposal text is hidden in the review API;
label those five without model assistance. Use them for a preliminary error
check, not as the final project evaluation set.

Other roles have an explicit **Show model suggestions** button. Read the full
source, since the model can miss skills as well as suggest incorrect ones.
Add or dismiss each proposal and verify the mapping and requirement wording.
Scores are model span scores, not calibrated probabilities of correctness.
Proposals also include explicit vocabulary matches without a model score.
The expanded v2 vocabulary contains names, categories and aliases; search
these in the mapping control. Keep genuinely absent terms unmapped rather
than forcing a similar ID. Vocabulary coverage is intentionally open-ended.
Skill labels retain `review_method` and `suggestion_run_id`, so assisted labels
can be distinguished from independent labels. A new proposal run never writes
human labels and preserves the pilot IDs.

## Skill quality checks and snapshot export

Run `make skill-evaluate` after review. `skill_evaluation.json` checks exact
source-bound spans, whitespace boundaries, existing-alias mapping conflicts
and possible omitted vocabulary occurrences. `skill_curation_queue.json`
groups unmapped terms with source offsets. No command changes human labels;
revise them in the local dashboard after rereading the source. Only explicit
technical skills, competencies and development methods are in scope. **No
explicit skills** means no in-scope technical mentions, not no soft skills.

The manual pilot is a development diagnostic. Other manual labels are reported
separately; assisted labels measure agreement only, never independent accuracy.
All scores are provisional if annotations are incomplete or need adjudication.

`make skill-export` freezes completed labels into a content-addressed private
snapshot under `data/processed/skill_datasets/`. It retains manual/assisted
separation, original text, source hashes, dates, taxonomy and frozen partition
provenance. It never converts development data into a training/test split.
Resolve scope, boundary and vocabulary issues before building a training set.
