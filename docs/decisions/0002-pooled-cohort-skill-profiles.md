# ADR 0002: Pooled-cohort skill profiles as the primary analysis

Status: proposed (22 October 2026; revised 23 October 2026 with CV processing, target roles,
the co-occurrence method, specific roles and posting matching as evidence). Change this line to "accepted" once the project owner and
supervisor agree; the README, `PRODUCT.md` and the handover should be updated only after that.

Numbered after [ADR 0001](../architecture/0001-colab-drive-batch-processing.md) so the sequence
stays unique across both folders.

## Context

The student explorer is built around **monthly** posting-level prevalence: a skill's share of
eligible postings per month, adjacent-month change in percentage points, and suppression when a
month is incomplete or has fewer than 30 eligible postings. That contract is sound, but it makes
time the headline when the data cannot carry it well:

- The frozen corpus (`1609fe83…`) covers four months, June–September 2026. Each filter therefore
  has at most three adjacent comparisons. That is too short to separate a real trend from changes
  in source coverage, eligibility rules or taxonomy version, and no 12-month corpus is frozen.
- Country and smaller-pathway filters often fall under the 30-posting floor for a single month, so
  many comparisons are withheld; the same filters frequently clear it once months are combined.
- The question students bring is mostly "what do postings for the role I want name, and how far is
  my skill set from that?" That is a gap question, not a trend question. The original proposal's
  personalised-gap objective was set aside, not answered.

Two papers describe the common shape of skill-gap systems:

- M. Sujitha, T. V. Ananthan, G. Lakshmi, A. Ramya Teja Sree and G. Sahithi, "Skill Gap Analysis
  Using Machine Learning," *IJSREM*, vol. 9, no. 3, March 2025, doi:10.55041/IJSREM42529.
- V. Vanaja, K. Karthik Reddy, B. Deepika, B. Srisailam and A. Harshavardhan, "TalentMap – AI Skill
  Gap & Career Prediction System," *IJCOPE*, vol. 2, no. 4, April 2026,
  doi:10.55041/ijcope.v2i4.224.

Both parse a résumé into skills, compare it against a list of skills "required" for a role, score
the match, predict a suitable role, and recommend learning resources. Neither is usable as
evidence: the first reports no experiments, and the second reports 88.2% SVM accuracy with no
dataset size, source or class count. Neither keeps provenance for its role requirement lists or
shows where a requirement came from. They are cited as related work showing the expected product
structure; this project's contribution is building that structure on dated, source-backed
posting evidence.

## Decision

### 1. The pooled cohort profile becomes the primary unit

For skill *s*, pathway *p*, optional country *c* and a cohort window *W* of whole months:

`pooled frequency = distinct eligible postings in W (and filter) with >=1 mapped mention of s`

`pooled share (%) = 100 × pooled frequency / all eligible postings in W (and filter)`

The rules of the monthly contract carry over unchanged. Repeated mentions in a posting count
once. Zero-skill postings that were processed stay in the denominator. A pooled figure is withheld
unless extraction is complete for every month in *W* under that filter, and unless the pooled
filter has at least 30 eligible postings. Months are not reweighted: larger months (June,
32,068 postings) contribute more than smaller ones (August, 24,055), and the report says so.

A pathway's **profile** is its pooled shares over *W*; a specific role (see D) has a profile in
the same way once it has enough postings. Pooling is a query over the existing frozen
corpus, extraction batch and taxonomy. It needs no new corpus ID. The default *W* is every
complete month of the frozen corpus.

The monthly series and adjacent-month comparisons stay available with their current contract.
They become a secondary "rising / steady / falling" indication beside a pooled figure, not the
headline.

### 2. Components adopted

Each component reuses the batch's taxonomy version, and a version mismatch is refused, as the
curriculum gap analysis already does. Each one keeps automatic output visibly separate from
anything a person confirmed.

**A. CV skill extraction with confirmation.** Any signed-in student may upload a CV. It is
processed in memory, in this order:

1. *File to text* through the existing outline reader in `market/curriculum.py`: `.txt`, `.md`,
   `.docx` (paragraphs and tables) and text-based `.pdf`. Scanned PDFs are refused. The upload is
   limited in size and pages, its type is checked from its content rather than its extension, and
   the text is capped at the engine's 50,000 characters.
2. *Layout repair*: rejoin words hyphenated across line breaks, expand typographic ligatures and
   drop bullet glyphs. Match offsets refer to this repaired text, which is also the text the user
   sees when confirming.
3. *Section split*: a heading-based rule splitter labels Skills, Experience, Projects, Education,
   Certifications and Interests. Each detection is shown with its section ("mentioned under
   Interests") so the user can judge aspirational or negated mentions. The section never removes a
   detection.
4. *Extraction*: dictionary/alias matching (`extraction/engine.py`) with the batch's taxonomy
   version, so detected skill IDs line up with the market figures. GLiNER is not used here: a name
   outside the vocabulary has no market evidence to compare against.
5. *Confirmation*: the user confirms or rejects each detected skill. Only confirmed skill IDs are
   written to `user_preferences.known_skill_ids`; unconfirmed detections are discarded.

General NLP preprocessing (stop-word removal, stemming, lemmatisation, spaCy pipelines) is
deliberately not used. It prepares bag-of-words features that this design does not use, it shifts
character offsets and so breaks source evidence, and it damages skill names: "Go", "R" and "C"
look like stop words, and "pandas" lemmatises to "panda". The matcher already does the
normalisation it needs: case folding, whitespace collapsing, word boundaries, and exact case for
spellings that are ordinary words.

Beyond skills (all seven kinds, including certifications), only the job titles the person has held
are extracted, for the role suggestion in D. Names, contact details, age, gender, nationality,
photographs, addresses, institutions and grades are not extracted. Years of experience are not
extracted until postings carry a comparable seniority signal (see D). The file, its text and the
extracted titles are never stored, logged or sent to an external model; titles are used only for
that session's suggestion. Tests use synthetic CVs only.

**Target role.** Separately from the CV, the user may either name a target pathway or role ("I
have a role in mind") or ask for suggestions ("not sure"). A target drives the gap report (B);
"not sure" uses the ranking in D. When both are available, the report shows both: the gap to the
chosen target, and the pathway or role the user's skills currently most resemble. Today
`user_preferences.role_family` stores a pathway; storing a specific role needs a column for the
role ID and its version.

**B. Profile-versus-target gap report.** Generalise `build_gap_report` so it compares any skill
set (a confirmed CV, a manual selection or course outlines) with the profile of the user's target
pathway or role. It reports:

- **coverage**: the share of the pathway's top 30 pooled skills that the set contains (the first
  paper's "Proficiency Match Rate"; its "Skill Gap Index" is the complement and is not reported
  separately);
- **share-weighted coverage**;
- the uncovered skills, ranked by pooled share, with evidence links;
- the posting-level figure and example postings described in E.

Coverage measures overlap with what postings name. It does not measure readiness or competence.

**C. Co-occurrence: skills to learn alongside, and alternatives.** Within each pathway (or role,
see D) and window, count the distinct postings that name both skill *a* and skill *b*. The pair
counts come from one self-join over distinct (posting, skill) rows in `market_skill_evidence`,
computed once per extraction batch and cached. Counting within a pathway matters: across all
postings, pairs would mostly reflect which pathway a posting belongs to. From the counts:

- conditional share P(*b* | *a*) = postings naming both ÷ postings naming *a*;
- lift = P(*b* | *a*) ÷ pooled share of *b*.

*Learn alongside* ranks candidate skills by conditional share. It keeps only candidates with lift
above 1 and needs at least 30 postings naming *a*. Lift is not used on its own for ranking because
it favours rare skills.

*Alternatives* use cosine similarity between two skills' co-occurrence profiles, meaning their
vectors of conditional shares with every other skill. Skills that seldom share a posting but have
similar neighbours, such as AWS and Azure, are substitutes rather than complements.

Skills are nodes and pair counts are weighted edges, so this is a knowledge-graph projection
derived from relational rows, as AGENTS.md requires. There is no graph database, no ontology and no
typed relation such as "prerequisite of". The first paper's K-means clustering is optional and
only groups skills visually; recommendations do not depend on it. The claim stays "postings that
name *a* also name *b* in *x*% of cases", never a prerequisite order or a learning path. Learn
alongside replaces "popular minus known" in "investigate next" only once it beats that baseline in
the evaluation below.

**D. Specific roles and nearest role.** Six families are too broad to guide a student, so roles
are added beneath them. Each posting keeps its raw `title`. A versioned role mapping assigns titles
to a fixed role list nested under the six families, for example Data Engineer, Machine Learning
Engineer and Analytics Engineer under data/AI, Site Reliability Engineer and Cloud Engineer under
infrastructure, and Penetration Tester under cybersecurity. The list is seeded from the JobBERT
pilot's prototypes (`market/role_matcher.py`) and checked against the staged O\*NET occupation
titles.

1. Normalise titles with rules: strip seniority markers (Senior, Junior, Lead, II/III, Intern,
   Graduate), locations, "Remote" and company tags.
2. Map normalised titles by exact rules first, then by JobBERT-v2 nearest prototype. When the
   margin is below the abstention threshold, the posting stays at family level.
3. Store the result in a separate versioned table (posting key → role ID, role version, method).
   The frozen corpus and `role_family` are not edited, and families keep `title_rules_v1`.

The stripped seniority markers are stored as a second field of the same version, so an
entry-level/graduate filter becomes possible. It records title wording, not verified seniority.
A role gets its own profile only when it has at least 100 pooled postings; 30 remains the floor
for any single figure. Otherwise the UI falls back to the family. Mobile development has 1,705
postings in total, so only its larger roles will clear the floor.

*Nearest role.* Rank the six pathways, and the roles that clear the support floor, by cosine
similarity between the user's binary skill vector and each profile. Show the shared skills behind
each score. Job titles from a CV can be compared with the role list through the same JobBERT
encoder; this is a second signal, displayed separately and never blended into the score. The papers'
classifier is tested as a comparison only. A logistic regression is trained on posting skill sets
to predict their pathway, using a split that excludes the blind 200-posting test set and the
development samples, and is scored by macro-F1. It replaces the cosine ranking only if it does
better and its coefficients stay explainable. Pathway labels come from automated title rules, so
the wording is "your skills most resemble postings in *p*", never career fit or suitability.

**E. Posting-level match, as evidence inside B.** The postings are dated June–September 2026 and
many are closed. Whether one is still open cannot be checked: `closed_at` appears in source
metadata only where the supplier gave it, its coverage is unmeasured, and source links may no
longer work. Matching is therefore not a job list and has no "apply" framing. It appears inside the
gap report in two forms:

- one distribution figure: the share of the target's postings in which the user covers at least
  50%, 70% and 90% of the named skills;
- a few example postings ranked by that coverage, labelled "posted *month*; may be closed", with
  their source phrases. They show how employers describe the role and explain the ranking in D.

Postings with no tracked skill are left out of the ranking, because there is nothing to match, but
they stay in every denominator.

**F. Extraction feedback.** A signed-in user can flag one evidence row as wrong. The flag stores
the batch ID, posting key, skill ID, user ID and time, and appears in the admin review queue.
Flags are not gold labels. They change published figures only through a new taxonomy version and
a full rerun.

### 3. Components rejected

| Paper component | Reason |
| --- | --- |
| Hand-curated "required skills per role" database | Replaced by pathway and role profiles derived from postings, which carry source evidence |
| Generic NLP preprocessing (stop words, stemming, lemmatisation, spaCy) | Shifts offsets, damages skill names, and the matcher needs none of it (see A) |
| Presenting matched postings as current openings | Openness is unknown and the window has passed (see E) |
| Selection probability per company (TalentMap) | No hiring-outcome data; any probability would be invented |
| Live web lookup of a role's skills (TalentMap) | Replaces sourced evidence with unsourced, unversioned results |
| Scraped course recommendations and generated interview questions | Unverifiable, depends on third-party services, goes stale; at most link a skill's official documentation |
| Classifier that predicts whether a gap exists | A gap is a set difference between two known skill sets; a model adds error and nothing else |
| Proficiency-level regression | No proficiency labels exist; stated years of experience could be extracted later as separately evaluated work |
| Naive Bayes / logistic regression / SVM accuracy comparison | One interpretable model against a transparent baseline answers the question; an accuracy race does not |

### 4. Architecture

This stays within the modular monolith. Profiles, pair counts, role mapping and matching go in new
`market` modules. Routes go in `api/routes/market.py`, and CV handling goes in a service that does
not persist the upload. Alembic migrations add the pooled pair-count cache, the versioned
posting-role table, the feedback table and a role column on user preferences. No new service,
datastore or external model call is introduced; JobBERT runs from a pinned local copy, downloaded
once from Hugging Face. Any narrative written for these figures passes the same number checks as
`market/narrative.py`.

Build order: A, the target-role input and B first, with E built as part of B; then C; then the
role mapping and nearest role (D); then F.

## Evaluation required before each claim is shown to students

- **Extraction precision and recall** are still measured on the blind 200-posting test set. This
  decision does not change that, and gap figures inherit its error.
- **CV extraction**: a small synthetic CV set with exhaustive labels, reported separately from
  posting extraction, because CVs are written differently from postings. Include multi-column
  PDFs, hyphenated line breaks and aspirational mentions, and report results by section.
- **Role mapping (D)**: about 300 titles not used to build the prototypes, labelled with the
  existing eligibility review tooling. Report accuracy per role and the abstention rate.
- **Alternatives (C)**: there is no ground truth, so the top pairs are checked by hand and the
  feature is presented as exploratory.
- **Next skills (C)**: hold out one skill from each held-out posting's skill set, then measure
  whether the method recovers it (hit@5) against the popularity-minus-known baseline.
- **Nearest pathway (D)**: macro-F1 of cosine and of logistic regression on the held-out split,
  plus a confusion matrix, since software engineering and data/AI overlap.

## Consequences

- The headline becomes a larger, more stable sample per filter, so fewer figures are withheld.
  The cost is that a pooled share hides change within the window, and the window has to be stated
  everywhere the figure appears.
- The temporal machinery (completeness rules, comparisons, caches) is kept rather than removed.
  A future 12-month corpus can make trends the headline again without schema changes.
- The project's stated objectives change from temporal trend analysis to evidence-backed skill-gap
  analysis with temporal context. The supervisor needs to agree, and the dissertation's
  objectives, the README, `PRODUCT.md` ("CV analysis … not implemented") and the handover must be
  revised together. Whether to rename "Temporal Skills Engine" is left open.
- CV upload brings personal data into the student flow for the first time. Held job titles are
  personal data too. The rule that nothing is stored except confirmed skill IDs (and a chosen
  target) must be enforced in code and tests, not only in documentation.
- Roles add a second versioned classification whose errors compound with extraction errors.
  Family-level figures stay available as the fallback, and a role figure always names the role
  version it comes from.
- Every new figure keeps the existing explainability contract: source, revision, window,
  denominator, taxonomy version, filters and exact source phrases.

## Settled during implementation (23 October 2026)

- The default window is every complete month of the frozen corpus (June–September 2026).
- CV upload is open to every signed-in student, with no feature flag.
- A role needs 100 pooled postings for its own profile.
- The posting-level figure in E reports coverage of at least 50%, 70% and 90%.
- JobBERT-v2 is downloaded once at a pinned revision and run locally over distinct titles.
- `pypdf` and `python-docx` move from the optional `curriculum` extra to the base dependencies,
  because the Docker image installs no extras.

- CV upload sits on the Explore page. Detected skills start ticked except those found only
  under Interests, confirmed skills are added to (not replace) those marked by hand, and uploads
  are capped at 5 MB and 20 pages.
- The gap report is a new "My gap" page (`/gap`); the one-month printable report stays. The
  saved focus pathway is the target, every skill type counts, and the location filter applies
  with the 30-posting floor.
- Each batch's exact vocabulary is stored (`skill_vocabularies`) and checked against the batch's
  recorded hash before a CV is matched. Older snapshots are registered with
  `make vocab-register`.
- Per-posting skill sets (`market_posting_skill_sets`) and pathway pair counts
  (`market_skill_pairs`, pairs in at least three postings) are derived once per completed batch
  by `make global-warm-reports`, or on first use. Posting matching reads the skill sets
  (about 0.5 s for the largest pathway) instead of 1.8M evidence rows.
- Posting-match examples need at least three named skills, so a posting naming one skill the
  student knows is not shown as a "100%" match.
- My gap and the one-month printable report are one page, "My gap report" (`/gap`; `/report`
  redirects). The page is a preview (coverage, the top five gaps, the closest pathways and roles)
  with the PDF download as its main action. The PDF is rendered on the server with ReportLab from
  the same data, so the same inputs give the same document, with its provenance and limits.
  The one-month report and its endpoint were removed, so students never see two different
  "learn next" lists.
- Skill landscape and Trends & evidence are one **Skills** page (`/skills`; the old paths
  redirect with their query). It ranks skills pooled over every month by default, with each
  skill's monthly share as a sparkline and its latest monthly change as context; choosing a month
  shows that month alone. One detail panel holds the pooled headline, the monthly chart, the
  checked summary for the latest complete month and recent source excerpts. The bubble overview
  stays as an optional view. Student navigation is now Explore, Skills, My skills and My gap
  report.
- The following were chosen from the recommended defaults while the project owner was away
  (23 October 2026): co-occurrence is counted per pathway across all locations; learn-alongside
  is shown on the gap page; the "investigate next" list on My skills is unchanged for now.

## Results for component C (23 October 2026)

`make cooccurrence-eval` on batch `5d10aaafc41e…` (v5-reviewed-2892fb67927d) hides one skill
from each held-out posting (a fifth of postings, chosen by key; at least three skills) and asks
whether it appears in the top five suggestions. Pairs and popularity are counted on the other
four fifths only.

| Pathway | Cases | Popular minus known | Max | Mean |
| --- | --- | --- | --- | --- |
| Software engineering | 2,000 | 20.2% | **36.3%** | 28.8% |
| Data & AI | 2,000 | 30.8% | **46.0%** | 42.4% |
| Infrastructure | 2,000 | 24.7% | **38.1%** | 35.7% |
| Cybersecurity | 1,287 | 24.8% | **39.1%** | 31.9% |
| Quality assurance | 1,276 | 24.9% | **47.7%** | 45.1% |
| Mobile development | 304 | 48.4% | 66.5% | 67.1% |

The maximum beats the popularity baseline in every pathway and the mean in five of six, so it is
used, and each suggestion names the known skill behind it. The "any known skill" variant was not
evaluated: it needs a posting-level scan per case, which was too slow for this check. hit@5 on
hidden skills is a proxy for usefulness, not a measure of good advice.

**Alternatives were dropped.** Cosine similarity of co-occurrence profiles (conditional shares,
then positive PMI), restricted to skills that seldom appear together and then to the same kind,
failed the manual check. AWS came out closest to Salesforce and OpenStack, PyTorch to Node.js,
and SQL to machine learning. Postings list real alternatives together ("AWS, Azure or GCP"), so
the "seldom together" test excludes exactly the pairs it should find. No alternatives are shown
to students.

## Results for component D (23 October 2026)

`make roles-assign` stored role version `title-roles/v1-4b904103ea48` for the frozen corpus:
31 roles under the six families, seeded from the JobBERT pilot's prototypes plus common
titles it lacked (AI engineer, data analyst, data architect, analytics engineer).

| Placed by | Postings |
| --- | --- |
| Title rules | 84,752 (77%) |
| JobBERT-v2, nearest prototype inside the family | 8,726 (8%) |
| Left at family level | 16,336 (15%) |

Thirty roles clear the 100-posting floor; business intelligence developer (88) does not. A
manual spot check of the first run found three problems, which were fixed before this version:

- JobBERT mapped manufacturing and lab QA titles ("Quality Assurance Manager", "QA Specialist …
  Rotating Shift") to QA engineer. Quality assurance is now placed by rules only, and QA engineer
  fell from 6,769 to 2,402 postings.
- "Java Developer" became full-stack. Plain "developer" and "software" titles in software
  engineering now fall to the generic software-engineer role by rule.
- "Internship – Data Engineer" lost its role because only the text before the dash was kept.

Title seniority wording is stored with each posting (unspecified 58,248; senior 46,670; entry
3,305; intern 1,591) for a later entry-level filter. **Role labels are not yet evaluated:** the
300-title reviewed sample in the evaluation section still has to be drawn and labelled, and
role views say so.

`make nearest-eval` predicts each held-out posting's family from its skills (81,618 training
and 20,413 test postings with at least one tracked skill; the majority family is 37.8% of test
postings):

| Method | Macro-F1 | Accuracy |
| --- | --- | --- |
| Nearest pathway profile (cosine) | 0.688 | 0.706 |
| Logistic regression on skill indicators | 0.760 | 0.781 |

Logistic regression does better. Both methods learn to reproduce title-rule labels, so neither
score measures career fit.

**Update (25 October 2026): pathways now use the classifier.** The two objections to logistic
regression were explanation and deployment, and both were answered without giving up its
accuracy (see [pathway-classifier.md](../pathway-classifier.md)):

- *Explanation.* Each pathway's score is explained by the student's skills that push towards it
  or away from it, read straight from the model's weights.
- *Deployment.* The evaluated model's coefficients and held-out metrics are stored per batch in
  `market_pathway_models` (migration 0017). Requests score students with plain arithmetic, so the
  API image needs no model file and no scikit-learn; training stays offline
  (`make pathway-model`). The stored model reproduces the evaluation exactly (macro-F1 0.7602,
  accuracy 0.7811 on the same split) and its expected calibration error is 0.041.

Roles still use cosine similarity, because the classifier predicts pathways only; the interface
shows the two lists separately so a pathway is never ranked twice.

Not built: comparing a CV's held job titles with the role list through JobBERT (component D's
second signal). It would put PyTorch and the 425 MB model into the API image.

## Open questions

- Should learn-alongside replace "popular minus known" on My skills, as the evaluation supports?
- ~~Should the nearest ranking switch to logistic regression?~~ Decided on 25 October 2026 for
  pathways; see the update above.
- Should CV job titles be matched to roles with JobBERT inside the API, given the image size?
