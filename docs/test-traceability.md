# Test traceability

The report's functional test table (Chapter 5) describes each test case from the user's side.
This file lists, for each test case, the requirement it verifies and the automated tests that
repeat it on every change.

| Test | Requirement | Automated tests |
|---|---|---|
| TC-01 Sign-in and access | FR-01, NFR-01, IR-01 | `test_auth_access`, `test_security`, `AuthGate.test.tsx` |
| TC-02 Cohort import | FR-02, DR-01, DR-03 | `test_market_workflow`, `test_global_corpus`, `test_openjob` |
| TC-03 Skill extraction | FR-03, DR-02, NFR-05 | `test_extraction_engine`, `test_extraction_workflow` |
| TC-04 Posting shares and withholding | FR-04, NFR-03 | `test_market_statistics`, `careerPooled.test.ts` |
| TC-05 Skills page | FR-05, IR-02 | `test_market_workflow`, `test_evidence_excerpt`, `CareerApp.test.tsx`, `SkillUniverse.test.tsx` |
| TC-06 CV upload | FR-06, NFR-02, DR-06, DR-07, IR-03 | `test_cv_skills`, `CvImport.test.tsx` |
| TC-07 Gap report | FR-07, IR-04 | `test_gap`, `CareerGap.test.tsx` |
| TC-08 Learn-alongside | FR-08 | `test_cooccurrence` |
| TC-09 Roles and closest pathways | FR-09, DR-05, IR-05 | `test_roles`, `test_role_matcher` |
| TC-10 PDF report | FR-10 | `test_gap_pdf` |
| TC-11 Vocabulary review | FR-11 | `test_candidate_review`, `test_candidate_promotion`, `test_vocabulary_bulk_api`, `VocabularyReview.test.tsx` |
| TC-12 Blind test labelling | FR-12, DR-04 | `test_skill_test_review`, `test_extractor_eval`, `TestSkillReview.test.tsx` |
| TC-13 Checked summaries | NFR-04 | `test_explanations`, `test_narrative` |
| TC-14 Accessibility and states | NFR-06, IR-04 | `CareerLayout.test.tsx`, `App.test.tsx`; manual keyboard and phone-width check |
| TC-15 Response time | NFR-07 | Timed requests in the documented environment (no automated test) |
| TC-16 List expansion | FR-03 | `test_coordination`, `test_extractor_eval` |
| TC-17 Usage groups | FR-05 | `test_usage_clusters`, `test_market_workflow`, `CareerApp.test.tsx` |
| TC-18 Related skills | FR-07 | `test_wikidata`, `test_gap`, `test_market_workflow`, `CareerGap.test.tsx` |
| TC-19 Vocabulary audit | FR-11, NFR-01 | `test_vocabulary_expansion`, `test_vocabulary_cycle`, `test_auth_access`, `VocabularyAudit.test.tsx` |

Backend tests are in `backend/tests` (unit tests in `unit/`, PostgreSQL tests in `integration/`,
which run when `TEST_DATABASE_URL` is set). Frontend tests are in `frontend/src/test`.
