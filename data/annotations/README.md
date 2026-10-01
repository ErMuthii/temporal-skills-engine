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
