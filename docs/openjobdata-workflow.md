# OpenJobData: schema-aware acquisition, audit and pilot import

This workflow supplements, rather than replaces, the existing frozen Kaggle/HN
prototype. It uses the same canonical posting model, PostgreSQL tables and batch
skill extractor. No email labels, Kenyan holdout, existing corpus, or selected
corpus pointer are modified by planning, auditing or freezing an OpenJobData pilot.

## Source contract and scope

Primary documentation: <https://openjobdata.com/documentation>.
Repository: <https://huggingface.co/datasets/scholarweave/Jobs-Dataset-v2>.
The implemented revision is `c364cb2b42f835da744e5bd4da32a9d66f06d605`.
The active manifest's as-of time is preserved independently from posting dates.

Two independent axes matter: full/minimal representation and active/changes/closed
record selection. Minimal text fields are optional; full retains source and
normalized JSON that can recover missing text. Neither guarantees descriptions.
Supplier skill lists and description summaries are never extraction inputs.
Companies are optional enrichment, not required for the prototype. Employer
names remain blank when a company snapshot has not been joined; company IDs are
preserved and must not be displayed as fabricated names.

The default coverage audit spans May 26, June 15, July 1, August 15, September 15
and October 13, 2026. It selects one deterministic full change file per date,
closure files on the first/last dates, one active shard, and their minimal pairs.
There are 18 files totalling 898,991,750 bytes. July's prior audit files are reused
when their SHA256 matches, so the initial additional download was 752,788,565 bytes.

**This is a coverage audit and pipeline pilot, not a complete research corpus.**
One part from an eight-part day is not that day's complete data. Minimal and full
variants are paired copies of records, not additional jobs. The plan records the
selected/available file counts; partial acquisition cannot establish a complete
historical denominator or estimate all global employers' demand.

## Commands

Run from the repository root:

```bash
make openjob-plan
```

This reads immutable repository metadata and the current manifest and writes a
content-addressed plan. To choose different dates, use an explicit space-separated
`AUDIT_DATES` list. Unavailable dates fail rather than silently substituting a date.
The plan includes every selected path, byte size and SHA256. It can be inspected
before downloading Parquet. Downloads have a default 1.2 GB total/250 MB per-file
bound; an oversized plan fails instead of silently dropping files.

For the default pinned plan:

```bash
OPENJOB_AUDIT_PLAN=data/processed/openjob_audit/plan-e302a1e60e7457627bfe5c2d8102731cc190b337e187f5a7e6db7e9cdba674c8.json
make openjob-fetch PLAN="$OPENJOB_AUDIT_PLAN"
make openjob-audit PLAN="$OPENJOB_AUDIT_PLAN"
make openjob-freeze PLAN="$OPENJOB_AUDIT_PLAN" START=2026-05-01 END=2026-10-01 ALLOW_SAMPLED=1
```

Use the plan path printed by `openjob-plan` if the generated identity differs.
`openjob-freeze` requires explicit month boundaries, an exclusive end, and
`ALLOW_SAMPLED=1` to acknowledge this is a pilot. October is incomplete at the
pinned as-of date and cannot be included as a complete historical month.
Active snapshots are excluded from the historical pilot by default; explicitly
set `INCLUDE_ACTIVE=1` only when the additional snapshot-selection bias is acceptable.

The freeze prints an immutable `corpus_path` and `corpus_id`. Pass that path to
the existing `make global-import CORPUS=...`, then run extraction with an explicit
`CORPUS_ID`. It does not silently switch the selected Kaggle corpus. Reporting a
non-selected corpus requires its explicit `BATCH_ID`. Existing shared extraction
commands update the latest-batch pointer, so use explicit IDs while comparing
corpora. No training or paid API calls occur in this workflow.

## Schema routing and text recovery

- Legacy files: `id`, `record_quality`, `job_model_json`, `entire_json`,
  `fetched_time` and `close_time`.
- Current full: `id`, lifecycle fields, `job_model_json`, `entire_json`,
  `first_seen_at` and `last_seen_at`; pinned schema version 2.0.0.
- Current minimal: `posting_id`, lifecycle fields and optional `description_plain`.
- Dated events: `posting_id`, lifecycle fields, `event_type`, `event_time`,
  `closed_at`, and (full) `normalized_payload` / `source_payload`.
  The inspected dated files actually use schema version 1.0.0. The adapter also
  accepts major 2 for the same recognized column contract; unknown major versions
  or unrecognized identity/date schemas fail instead of guessing.

JSON columns may be objects, JSON strings, or JSON-encoded JSON strings. The
adapter decodes at most four layers using the strict JSON parser; it does not
repair arbitrary malformed syntax. JSON `null` means missing payload, not corrupt
JSON. Raw/nested ATS description fields provide a fallback when the normalized
plain text is missing, short or oversized. HTML is converted to readable text;
script/style content is excluded. The selected source field is recorded for
every posting. Text eligibility is currently 200–50,000 characters, matching the
existing canonical corpus; oversized text is audited/excluded, not truncated.

Technical eligibility uses the existing explicit-title role rules, independently
of whether extraction finds a skill. They are conservative, English-title-biased
and provisional. A job with usable text but zero detected skills remains a valid
denominator record. A missing description or extraction error is not a zero-skill job.

## Dates, versions and deduplication

Source `posted_at` determines posting-month cohorts. Observation times and closure
detection times are preserved separately; neither is silently substituted for
missing posting dates. Invalid years, malformed dates and dates after the source
partition/as-of boundary are rejected. This validation cannot prove every remaining
employer-provided date is correct.

Country is currently preserved as an **unverified supplier label**. The real pilot
contains country names, abbreviations, cities and regional strings in that field.
These must be normalized/validated before presenting geographic comparisons;
they must not be interpreted as already-clean country categories.

Explicit `lifecycle_id` distinguishes reopening from an update. The importer
retains one earliest available usable version per lifecycle and checks conflicting
valid posting dates. Repeated updates never become extra posting counts. Source
text can have changed before we observed it: this is not guaranteed to be the
original text on the posting date.

Legacy IDs lack a reliable reopening sequence. They are marked `legacy_unresolved`
and counted once, not assigned an invented lifecycle. If an explicit lifecycle
overlaps a legacy posting ID, the legacy record is dropped in favour of explicit
records. This avoids double-counting but can lose unresolved historical lifecycles.
Exact whitespace-normalized text deduplication across different posting IDs is
limited to the same employer; it can still merge separate identical vacancies.
Explicit reopens of the same posting ID remain distinct even with unchanged text.

Each frozen record retains repository revision, original file path/checksum,
source-row/text hashes, selected description field, employer ID, lifecycle identity
quality, source timestamp values, schema version and event metadata. The adapter's
code hash is included in the corpus identity and audit report. PostgreSQL stores
this provenance, and repeat imports reject changed records rather than overwriting.

## Coverage report and verification

`data/processed/openjob_audit/coverage-<plan-id>.json` contains per-file schemas,
event types, schema versions, source quality, technical-title counts, description
coverage, source-date failures, provider/country distributions, eligible posting
months, exclusions, duplicate lifecycle counts and paired text-recovery comparisons.
Coverage percentages describe the inspected files only; they are not extraction
precision/recall or global population estimates.

Synthetic unit tests cover legacy/current/daily routing, double-encoded JSON,
HTML recovery, null/malformed inputs, unsupported schemas, future/invalid dates,
repeated updates/reopens, source provenance, immutable freeze, paired recovery,
download limits and corrupted files/plans. PostgreSQL integration tests verify
OpenJobData normalization → freeze → import → repeat import → dictionary extraction.
Tests never include real job descriptions or private emails.

Real-data verification also found Unicode line/paragraph separators inside
descriptions. The canonical JSONL loader now reads physical records rather than
using `str.splitlines()`, which incorrectly splits valid JSON string content.
A regression test covers these separators without modifying skill-span offsets.

```bash
make test-backend
cd backend
uv run ruff check .
```

The tests using Parquet need the optional `global-data` extra. Set
`TEST_DATABASE_URL` to the local test database to include isolated synthetic
PostgreSQL schemas; otherwise database integration tests are skipped.

Before a final market analysis, acquire a consistently specified corpus with
adequate posting-date coverage, including closed jobs. Download all parts/runs
needed for that acquisition, not just the audit's sampled parts. Do not relabel
this pilot as a representative global labour-market dataset. An independently
verified skill sample is still needed for extraction accuracy evaluation.

## Results of this bounded audit

The paired audit scanned 257,448 rows per representation (514,896 total reads
across both variants). These are event/snapshot rows, not 514,896 unique jobs.
There were 10,582 technical-title rows in the full files, before identity/date/
text eligibility and deduplication. Description coverage is measured among
technical-title rows using the existing 200–50,000-character criterion:

| Inspected slice | Minimal usable descriptions | Full usable descriptions |
| --- | ---: | ---: |
| Five legacy change dates, May–September | 0% on each sampled date | 94.0–98.4% |
| October 13 change part | 31.5% | 96.7% |
| May 26 closed file | 0% | 99.3% |
| October 13 closed part | 34.3% | 99.1% |
| Current active shard 0062 | 59.9% | 97.3% |

These results support full payload acquisition for this project. Much of the
additional text comes from normalized HTML rather than normalized plain text.
Double-encoded JSON decoding also recovers payloads in legacy closure/current
files. This is evidence about text availability, not skill extraction accuracy.

A separate May–September pilot was frozen and imported:
`933eb53a12ba907ef4ef350e2f47f411235c79644e033e29effc896cf27edd99`.
It contains 5,845 postings: May 2,105; June 862; July 741; August 904; September
1,233. There are 5,391 unresolved legacy identities and 454 explicit lifecycle
identities. These limitations remain in each corpus manifest and record.

| Verification | Expected | Observed |
| --- | --- | --- |
| First OpenJobData pilot import | All frozen records inserted | 5,845 inserted |
| Repeat import | No duplicates or overwrites | 0 inserted; 5,845 unchanged |
| Repeat freeze | Same immutable pilot reused | Same corpus ID and count |
| Original Kaggle corpus repeat import | Prior records unchanged | 0 inserted; 2,141 unchanged |
| Selected-corpus pointer | Not silently switched | Original Kaggle ID retained |

To import the verified pilot again:

```bash
OPENJOB_PILOT_CORPUS=data/processed/global_corpora/933eb53a12ba907ef4ef350e2f47f411235c79644e033e29effc896cf27edd99
make global-import CORPUS="$OPENJOB_PILOT_CORPUS"
```

Actual skill extraction on this pilot has not been run yet. The next inference
command can use its explicit corpus ID, first with a bounded verification batch:

```bash
make global-extract CORPUS_ID=933eb53a12ba907ef4ef350e2f47f411235c79644e033e29effc896cf27edd99 METHOD=dictionary LIMIT=20
```

Inspect source-backed evidence and run a small independent extraction evaluation
before interpreting rankings. Normalize geography before country comparisons,
and define a consistently acquired final cohort before claiming market trends.
