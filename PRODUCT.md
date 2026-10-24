# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Students, job seekers, and tech enthusiasts compare their own skills with what
tech job postings name, after sign-in. The capstone developer also reviews private university job-alert
emails, prepares training data, and demonstrates extraction to assessors.

## Product Purpose

Temporal Skills Engine supports evidence-based skill-gap analysis on a global
technical-job corpus: which skills a pooled cohort of dated postings names, how a
student's skills compare, and which pathways and roles they most resemble.
Month-to-month change is secondary context (ADR 0002). Kenyan job alerts remain a
separate private development track and a possible later regional extension. The
student explorer and the administrator's development workbench are distinct surfaces.

## Operating Context

React/Vite frontend, Clerk individual sign-in, FastAPI token verification, and
PostgreSQL application persistence. Private local annotation files remain
separate from public-corpus analytics. Email boundary review precedes technical-
skill annotation; development and training queues have separate labels.

## Capabilities and Constraints

Existing workflows: email review, skill annotation, skill curation, extraction
with dictionary/pretrained GLiNER/hybrid methods, and saved extraction history.
The signed-in student flow starts on Explore with the student's own skills: an
optional CV upload whose detected skills are confirmed one by one (the file is
read in memory and never stored), an optional target pathway, and the skills
postings name most often pooled over every complete month. Skills ranks every
skill by pooled share with a monthly chart, checked summary and source evidence
for the one selected. My gap report compares marked skills with a target
pathway or one of 31 specific roles, ranks the closest pathways and roles, and
downloads as a PDF. The six pathways and the roles are filters and targets, not
an onboarding requirement. Role labels and the closest-role ranking come from
titles and are not career-fit models; coverage is not readiness; the My skills
"worth a look" list is still a popularity ranking. It must show an honest
prepared/empty state until data is ready. Fine-tuning and production deployment
are not implemented.
The holdout must remain hidden from routine review. Source evidence, character
offsets, timestamps, and saved labels must survive frontend changes unchanged.

## Brand Commitments

The user selected the official shadcn sidebar-03 example for the administrator's
workbench: grouped navigation with submenus, breadcrumbs, dark neutral surfaces,
and a clear active page. The separate student explorer takes its visual cue from
Career Dreamer: a bright, approachable field guide with porcelain surfaces,
deep ink, and cobalt emphasis for selected evidence. Both surfaces use Geist
for interface text and Geist Mono for data, and the student explorer adds
Newsreader for page titles. Both keep clear focus and honest source-backed
states; the student palette does not replace or restyle the administrator's
dark workbench.

## Product Principles

- Make the next review action findable without returning to a landing screen.
- Clearly distinguish automatic predictions from verified human annotations.
- Show live evidence and unavailable states; never fabricate progress.
- Protect unsaved work and maintain development/training separation.
- Keep student claims tied to the source, the months combined, and posting
  counts; never describe a skill mention as proof of a hiring requirement, or
  coverage as readiness.

## Accessibility & Inclusion

Keyboard-operable navigation and forms, visible focus, readable contrast, and
mobile navigation with an accessible close action.
