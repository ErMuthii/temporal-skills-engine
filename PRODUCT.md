# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Students, job seekers, and tech enthusiasts explore evidence-backed skill trends
after sign-in. The capstone developer also reviews private university job-alert
emails, prepares training data, and demonstrates extraction to assessors.

## Product Purpose

Temporal Skills Engine supports evidence-based temporal skill-gap analysis,
starting with a global technical-job corpus. Kenyan job alerts remain a separate
private development track and a possible later regional extension. The student
explorer and the administrator's development workbench are distinct surfaces.

## Operating Context

React/Vite frontend, Clerk individual sign-in, FastAPI token verification, and
PostgreSQL application persistence. Private local annotation files remain
separate from public-corpus analytics. Email boundary review precedes technical-
skill annotation; development and training queues have separate labels.

## Capabilities and Constraints

Existing workflows: email review, skill annotation, skill curation, extraction
with dictionary/pretrained GLiNER/hybrid methods, and saved extraction history.
The signed-in student flow begins with open skill exploration; the six tech
career pathways are optional corpus filters, not an onboarding requirement.
It displays posting-level skill prevalence, period comparisons, and source
evidence when a processed market batch exists. Users can declare observed skills
they know, but the current "investigate next" list is not a career-fit model.
It must show an honest prepared/empty state until data is ready. Fine-tuning,
CV analysis, and production deployment are not implemented.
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
- Keep student trend claims tied to source coverage, dates, and postings; never
  describe a skill mention as proof of a hiring requirement.

## Accessibility & Inclusion

Keyboard-operable navigation and forms, visible focus, readable contrast, and
mobile navigation with an accessible close action.
