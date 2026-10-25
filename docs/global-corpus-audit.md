# Frozen global corpus: import and preliminary quality audit

Status: **prototype baseline, not a validated labour-market estimate**. Audit date: 2026-10-15.

## Frozen input and database reconciliation

- OpenJobData corpus ID: `1609fe83ad48a23bd13938cc096b7af6b919b4ceef21873d0643fdfe14cd7a15`.
- Source inventory: 438/438 verified files. Analysis window: complete posting months June–September 2026. Counting unit: one deduplicated observed posting lifecycle, assigned to its posting month.
- Imported to PostgreSQL: 109,814 postings. Saved dictionary batch ID: `808ee7ede2495d42e9f13433ef70a6a8cb9364208721c72d8ead917cbcaac7ea`; status `completed`, 109,814 posting extractions and 1,174,474 saved mention-evidence rows. 11,769 postings had no dictionary mentions; these remain in the denominators.
- The independent Colab calculation and PostgreSQL report agree on every one of the four monthly denominators and every monthly posting count for all 164 mapped skills (zero discrepancies). The source postings and extraction-sidecar hashes were checked before import.
- Local, generated PostgreSQL report: `data/processed/global_reports/808ee7ede2495d42e9f13433ef70a6a8cb9364208721c72d8ead917cbcaac7ea-614a2d49c071.json`. A role-filtered `software_engineering` report also completed (40,264 postings across four months); September has 9,352 postings, with Python in 3,452 (36.9119%). These generated data files are ignored by Git.

| Month | Eligible postings | Python mentions | Python share | AWS mentions | AWS share |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-06 | 32,068 | 12,699 | 39.6002% | 9,031 | 28.1620% |
| 2026-07 | 28,253 | 10,955 | 38.7746% | 7,825 | 27.6962% |
| 2026-08 | 24,055 | 9,727 | 40.4365% | 6,613 | 27.4912% |
| 2026-09 | 25,438 | 10,295 | 40.4709% | 7,055 | 27.7341% |

Share = 100 × **distinct eligible postings containing an explicit, normalized skill mention** / **all eligible postings in that month and filter**. Repeated mentions within one posting do not increase its prevalence count. These are mentions in source descriptions, not confirmed requirements, vacancies, unique employers, or a census of all global jobs.

## Bounded sample audit

Two deterministic, checksum-identified review samples are saved in the connected personal Drive under `MyDrive/TemporalSkillsEngine/OpenJobData/evaluations/`:

- Eligibility sample `eligibility/0ddff44c405085ed6d4cff56454698f8c5bbe70470c83fedcba4628b94c1c9a0`: 48 raw-source records, 16 accepted, 16 rejected with technology hints, and 16 other rejected records. It was drawn from nine verified source files (1,238,074,138 bytes) after the full source inventory was complete. The selected files contain 6,756 accepted and 159,785 rejected candidate source *rows*; those counts are not deduplicated corpus counts. Its review template is still blank.
- Extraction sample `03a5c5e61474339b47bc05a7dcad27daa854f8612616e2a93b1bae927d5357e5`: 48 frozen eligible postings across six role families and four months, including eight deliberately selected zero-prediction cases. All 497 saved prediction spans exactly match the indicated source-description offsets; none are unmapped. This mechanical check does **not** establish that the mentions are relevant or complete. Its review template is still blank.

Qualitative spot-checks revealed specific errors, but are **not** formal precision/recall estimates:

1. The title rule for `quality_assurance` admits non-software work, including food safety, manufacturing GMP, laboratory, and customer-service quality roles. It also admits genuine software QA roles. In the extraction sample, the non-software examples include “Food Safety & Quality Assurance NSIS Technologist” and “QA Technician I, Operations”; “QA Groovy” is a genuine software test-automation role.
2. The broad `application` rule admits “Senior Application Development Engineer,” whose description concerns surface coatings and thermal-spray materials, not software. The accepted “Control Systems & Modeling Engineer, R&D” is primarily electrical/power-control engineering. These cases require a clearer project-scope decision and a context-aware eligibility check.
3. The rejected “IC Design Engineer” is a plausible missed software-tooling job: its description explicitly includes developing design-automation software in Python/C++. A title-only eligibility rule cannot capture every such case. The rejected “Technical Director, MarTech” is another scope-dependent case.
4. Dictionary extraction misses named technology in a genuine QA posting: Groovy, TeamCity, Bitbucket, TestNG and Spock appear in “QA Groovy,” while SQL, Jenkins, Git and JUnit are detected. “Senior Frontend Developer - Angular” has Angular in the title, but its description is a broken placeholder (`Job description $14 ...`), yielding no description skill mentions. Other genuine software postings describe concepts without naming taxonomy entries and correctly get zero explicit-name matches.

### Sensitivity and use policy

The full frozen title-rule cohort has 109,814 postings. Excluding the entire `quality_assurance` role family gives 96,404 (June 28,133; July 24,769; August 21,056; September 22,446). For September, Python prevalence changes from 10,295/25,438 = **40.4709%** to 9,671/22,446 = **43.0856%** in that sensitivity view. Exclusion is deliberately conservative: it also discards genuine software QA roles. Do not treat either view as the validated truth or silently replace the frozen corpus.

For the prototype, label charts as **provisional observed posting mentions** and expose the source, window, filter, denominator, and extraction method. Before making stronger claims, independently adjudicate the saved eligibility and skill-review templates, state whether hardware, clinical-data management, and MarTech roles are in scope, then freeze a revised eligibility version and rerun the analysis. Do not tune on the held-out review samples and then report their results as independent evaluation.

**Evaluation status update (2026-10-18):** The 48-posting extraction sample above
has already informed error analysis and taxonomy planning, so it is now a
development sample, not an untouched final test. A fresh disjoint test sample
was frozen from the same corpus at
`data/processed/skill_test_samples/evaluations/5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd/`.
It has 200 postings across all 24 role-family/month strata and 30
dictionary-zero cases. Its manifest records exclusion of the **actual** Drive
development sample `03a5c5e61474339b47bc05a7dcad27daa854f8612616e2a93b1bae927d5357e5`
(48 keys); direct key comparison found zero overlap. It remains unreviewed and
must not be used for candidate discovery or tuning. Regenerating 48 postings
with the old default seed had produced a different sample ID; that local sample
was not used as the exclusion. No held-out extraction recall is reported yet.

## Wider window: January 2025 to September 2026 (corpus `e246c310…`, 2026-10-25)

Decision (project owner): extend the cohort back to January 2025 from the same pinned snapshot
(`c364cb2b…`). No raw file was reprocessed. The 438 existing checkpoints were consolidated again with
`--start 2025-01-01 --end 2026-10-01`, using the matching Colab runtime bundle (`03a5b4ae1845`, so
the run id `8141f734…` is reproduced). Corpus ID
`e246c310eb0b45948bb37599d9e8ca3956f6c1251869d065c3c66d57d5765ed3`: 171,047 postings and 1,787,759
sidecar mentions. The sidecar extractions come from the shard run (taxonomy `local-skills/v3`); a
database batch with the current taxonomy still has to be run after import.

| Months | Eligible postings |
| --- | ---: |
| 2025-01 to 2025-03 | 428, 446, 490 |
| 2025-04 to 2025-09 | 897, 1,245, 861, 893, 960, 1,200 |
| 2025-10 to 2025-12 | 1,705, 1,693, 1,885 |
| 2026-01 to 2026-05 | 3,435, 4,579, 7,441, 12,337, 24,133 |
| 2026-06 to 2026-09 | 30,245, 27,492, 23,594, 25,088 |

**Read these limits with every figure from this corpus.**

- **Survivorship.** The dataset began tracking on 2026-05-24 and its first closure file is
  2026-05-26. A posting dated before then is present only if it was still open, or closed after,
  that date. The counts rise toward May 2026 for that reason (in the 26 May closed file, 2024
  posting dates are 1.6% and 2025 are 8% of 27,026 closures). Months before June 2026 are
  survivors, not samples of what was posted. Treat them as a different population from June to
  September.
- **Thin months.** January to March 2025 have fewer than 500 postings each, so a single skill's
  monthly share carries roughly ±4 to 5 points of sampling error. Prefer pooled figures over
  monthly ones before mid-2025.
- **Counts moved for June to September.** Deduplication now looks across the longer window, so
  June to September have fewer postings than in `1609fe83…` (June 30,245 against 32,068; July
  27,492 against 28,253; August 23,594 against 24,055; September 25,088 against 25,438).
  Same-company text duplicates grew from 15,167 to 25,144. Compare figures only within one corpus.
- **Evaluation samples.** All keys stay excluded from training. Not every sample posting survived
  the new deduplication (test 194 of 200, development 44 of 48, review 47 of 48).
- **Dates.** `posted_at` is supplier-provided and can be wrong. The check against the dataset's own
  `first_seen_at` was deferred by the owner and has not been run.
- **October** is not included. It will be added from a newer snapshot after month end.

**Imported and extracted (2026-10-25).** The corpus is in PostgreSQL (171,047 postings, keyed by its
own corpus ID, so `1609fe83…` is untouched). The dictionary batch is
`f4133e86cddd15b483364312b053a0ebf21ad01e082cb69e47061c0b70303008`, extracted with the reviewed
vocabulary `local-skills/v5-reviewed-2892fb67927d` (426 terms), the same one as the `1609fe83…`
batch `5d10aaafc41e…`. An earlier batch `e51efc9d6f69…` used the built-in `local-skills/v5` by mistake
and should not be used. The selected-corpus pointer and `latest_batch.json` were left on `1609fe83…`
and `5d10aaafc41e…`; the new batch is recorded in `data/processed/global_corpora/batches/`. 12,349 of
171,047 postings (7.2%) have no mapped skill. Pass `--batch-id` explicitly for this batch.

**The app shows this batch (owner decision, 2026-10-25).** The student explorer and gap report take the
newest completed batch from `/market/batches`; there is no pointer. Batch `f4133e86…` is therefore the
default, and the earlier `1609fe83…` batch is reachable only by its ID. The June to September
corpus is still the audited, evaluated one; the earlier months are survivor-biased (see above), so
quote figures with that in mind.

Consistency check: Python's share for June to September 2026 is 39.9, 38.9, 40.5 and 40.6% in the new
batch against 39.6, 38.8, 40.4 and 40.5% in the old one. In 2025 it ranges from 26% (May) to 43%
(November). April and May 2025 are low (29.1 and 26.3%) in the months where volume jumps, which is a
sign of a change in source mix, not of the job market; treat those months with caution.
