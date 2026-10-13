# Global posting prototype: audit, import, extraction, and trends

The prototype analyses skill **mentions in a bounded international hiring-post
sample**. It does not measure all vacancies, hires, or worldwide demand. Its
current frozen cohort covers July 2024 through June 2026. Display that cutoff
with every chart; this file does not contain live October 2026 demand.

## Source decision and actual audit

The one-day OpenJobData audit below describes the original prototype decision,
not the final source selection. A broader multi-period audit and schema-aware
OpenJobData pilot importer are now available in
[the OpenJobData workflow guide](openjobdata-workflow.md). The Kaggle snapshot is
retained unchanged as a working comparison/prototype corpus.

The selected input is version 1 of the
[Global Job Market Postings Dataset](https://www.kaggle.com/datasets/q1n9huan/global-job-market-postings-dataset).
The archive contains 59,299 records, all with parseable source dates, spanning
October 2018 to July 2026. Some dates are Unix milliseconds; the adapter converts
these and ISO timestamps to UTC. It preserves source dates separately from
`curated_at` observation dates.

The source mixes historical Hacker News hiring comments (`hnhiring`) with live
ATS snapshots. Pooling these would make a misleading time series. The cohort
uses only `hnhiring`, a consistent historical source. The supplier's skill and
role labels are not treated as ground truth. Technical eligibility and role
family are assigned from explicit title patterns, without inspecting skill
matches. Jobseeker cues, unsuitable description lengths, invalid source IDs,
and unsupported titles are excluded. These are automated screens and still
need an independent sample review.

The 24-month cohort has **2,141 unique posts**, with 52–116 posts per month:

| Role family | Posts |
| --- | ---: |
| Software engineering | 1,426 |
| Data and AI | 393 |
| Infrastructure | 190 |
| Mobile development | 61 |
| Cybersecurity | 46 |
| Quality assurance | 25 |

There are 1,755 posts with unknown country (81.97%). Country labels come from
the supplier and are unverified. Overall percentages include these posts;
geography filters use only the explicitly stored country, with `Unknown` as a
separate option. Most country/month combinations cannot support comparisons.
The API reports sample counts and withholds comparison changes below 30 posts
in either month. Thirty is a conservative display rule, not statistical proof
of representativeness or significance.

Source ID and whitespace-normalized exact description deduplication removed
245 repeated records within the cohort window, keeping the earliest occurrence.
Near-duplicates and edited reposts can remain. A hiring post may advertise
several positions: the counting unit is one distinct post, never inferred job
positions. Title-derived role filters should be described as provisional.

[OpenJobData](https://openjobdata.com/documentation) was audited at Hugging Face
revision `c364cb2b42f835da744e5bd4da32a9d66f06d605`. Its inventory contains dated
change files from May 26 to October 13, 2026. The bounded audit inspected both
minimal and full variants of July 1: each has 44,633 records, all classified
`legacy_status_change`. The minimal variant has no description field; 20,533
full records have a description of 200–50,000 characters in `job_model_json`.
Thus full descriptions are recoverable, but legacy events cannot reliably
distinguish newly opened jobs from updates. This is a sample finding, not an
audit of every OpenJobData row. It remains a candidate for a later live feed.

Detailed aggregates and checksums are saved locally in
`data/processed/global_audit/report.json`. The raw inputs and generated data
are ignored by Git. No email archive, annotation, or Kenyan holdout was changed.

## Reproduce the workflow

Run from the repository root:

```bash
make global-fetch
make global-audit
make global-freeze
docker compose up -d db
make migrate
make global-import
make global-extract METHOD=dictionary
make global-report
```

`global-fetch` downloads a pinned Kaggle archive and two declared OpenJobData
audit samples, approximately 170 MB compressed in total. It does not require
API keys. PyArrow is a pinned optional dependency installed by `global-audit`.
The audit reads the full OpenJobData sample in bounded batches.

`global-freeze` writes an immutable content-addressed folder below
`data/processed/global_corpora/<corpus-id>/`, containing `postings.jsonl` and
`manifest.json`. Existing identical snapshots are validated and reused. It
also records the selected corpus in a small mutable pointer; changing this
pointer never changes an older snapshot. Source archive, output text, source
row, and description hashes retain provenance.

Default dates are `START=2024-07-01 END=2026-07-01`, with an exclusive end.
`MAX_POSTINGS=10000` is an explicit cap, not silent truncation. A too-large cohort
fails and asks for a narrower interval. The freeze requires at least six months
with 30 posts per represented month and excludes July 2026's partial period.

`global-import` validates hashes before one transactional import. It is
idempotent and rejects changed stored records. Public records live in new
`market_*` tables alongside the existing private workflow, in the same PostgreSQL
database. The migration follows the existing versioned-taxonomy migration.

## Batch inference and evidence

Dictionary, pretrained GLiNER, and hybrid extraction share the existing engine:

```bash
make global-extract METHOD=gliner LIMIT=20
make global-extract METHOD=gliner
make global-extract METHOD=hybrid LIMIT=20
```

Each method produces a separate batch pinned to corpus, threshold, taxonomy,
engine code, proposal code, and model revision/weights where applicable. A
bounded pilot can be resumed by repeating the method without `LIMIT`. Completed
postings are skipped, including posts with zero skill mentions. Chunks are
committed durably, and a database lock serialises concurrent invocations of
the same batch. This is inference; no fine-tuning occurs in these commands.

Each prediction retains the exact surface, character offsets, taxonomy mapping,
and model score where available. Invalid source spans fail validation. Supplier
skill labels never enter the extractor. Dictionary coverage and GLiNER scores
are not substitutes for an independently annotated accuracy test.

`global-report` uses the most recent batch pointer; use `BATCH_ID=<id>` to select
another batch explicitly. Filtered reports have separate filenames:

```bash
make global-report ROLE=software_engineering
make global-report COUNTRY="United States"
make global-report ROLE=data_ai COUNTRY=Unknown
```

## Trend definitions

- **Frequency:** distinct eligible posts mentioning a skill in the selected month.
- **Percentage:** `100 × frequency / all eligible posts in that month and filters`.
- **Occurrences:** every extracted mention, reported separately from frequency.
- **Change:** current percentage minus the adjacent previous month's percentage,
  in percentage points. Relative percentage change is also available unless the
  previous share is zero.

Repeated mentions in one post count once in prevalence. Posts with no mapped
skills remain in the denominator. Failed or unprocessed posts are never assumed
to have no skills: percentages are withheld until all posts in that filtered
month have completed extraction. Empty months return `null`, not zero demand.
Comparisons require both adjacent months to have complete extraction and at
least 30 eligible posts; gaps are never bridged silently.

The first completed dictionary batch covers all 2,141 posts and detects 135
distinct mapped skills. For June 2026, Python occurs in 29 of 97 posts (29.90%),
compared with 21 of 87 in May (24.14%), a rise of approximately 5.76 percentage
points. This is a descriptive baseline result for the selected sample, not an
accuracy claim or a conclusion about all global employers.

## Read-only API

Start `make dev-backend`, then use the API docs at
`http://localhost:8000/docs`. New routes are available under `/api/v1/market`:

```text
GET /corpora
GET /corpora/{corpus_id}/facets
GET /batches?corpus_id={corpus_id}
GET /batches/{batch_id}/trends?role=software_engineering&country=United%20States
GET /batches/{batch_id}/skills/skill:python/evidence?period=2026-06
```

The evidence endpoint supports the same role/country filters, returns one
example per posting, and includes the public source link and exact phrase
context. Unknown batches return 404; invalid role, period, and pagination inputs
return 422. Database unavailability returns 503. These public read-only routes
do not expose private email workspaces and perform no external API calls.

The consumer dashboard is the next integration task; these stages currently
deliver the data pipeline, PostgreSQL evidence, JSON reports, and HTTP API.

## Verification

Backend tests cover timestamp formats, source isolation, jobseeker exclusion,
exact deduplication, immutable snapshots, import conflicts, resumable inference,
zero-skill posts, repeated mentions, partial coverage, small samples, empty
months, percentage-point changes, role/geography filters, evidence, and invalid
HTTP inputs. PostgreSQL integration tests use isolated UUID-named synthetic
schemas. Run `make test-backend` with `TEST_DATABASE_URL` configured to include
those tests, and `cd backend && uv run ruff check .` for the required lint check.

### Initial testing record

| Check | Expected | Actual |
| --- | --- | --- |
| First real corpus import | All frozen records stored | 2,141 inserted |
| Repeat import | No duplicate or changed records | 0 inserted; 2,141 unchanged |
| Full dictionary extraction | Every eligible post completed | 2,141 completed; 135 mapped skills |
| Repeat dictionary extraction | Completed posts skipped | 0 additional posts processed |
| GLiNER inference pilot | Separate bounded batch | 20 completed; batch correctly remains partial |
| Software role filter through HTTP | Denominator changes with role | 1,426 overall; 59 in June 2026 |
| Evidence through HTTP | Source-backed skill spans | Exact Python spans and public posting URLs returned |
| Missing batch / invalid role or month | Clear failure responses | 404 / 422 in integration tests |
| Stored text or geography edited | Import conflict; existing data preserved | Both conflict tests pass |
| Partial or sparse periods | No unsupported comparison | Shares withheld for partial extraction; changes null below sample rule |

During implementation the new migration was corrected to follow
`0002_skill_links`, ensuring one Alembic head. The conflict test also captures
the record key before rollback because SQLAlchemy expires loaded attributes on
rollback. Migration and isolated PostgreSQL tests were rerun after these corrections.
