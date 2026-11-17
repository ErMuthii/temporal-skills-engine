# Curriculum gap analysis

Your original motivation was that what students learn and what employers name can differ. This
feature compares a programme's **course outlines** with the skills named most often in the job
postings, and lists what the outlines do not name.

## What it does

1. Reads one outline per course from a folder (`.txt`, `.md`, `.docx` or `.pdf`). A scanned PDF with
   no selectable text is refused with advice to export text or run OCR.
2. Finds which dictionary skills each outline **names**, using the same taxonomy version the market
   report was extracted with (a mismatch is refused, so skill ids always line up).
3. Takes the most common skills in the chosen pathway and latest complete month (at least 30
   postings each) and marks each one **named**, **not named**, or **possibly covered**.
4. Writes a report with coverage, share-weighted coverage, the biggest gaps, gaps that are rising,
   outline skills that postings rarely name, and a plain-language summary whose every number is
   re-checked against the report (the same method as the trend explanations).

"Possibly covered" is the optional semantic step (`SEMANTIC=1`): a skill the outlines do not name
but that is close to an outline topic (for example AWS and "cloud computing concepts"). It is a
suggestion for a human to review and **never counts toward coverage**. Course titles are not used
for it. Its similarity threshold (0.5) is an untuned heuristic.

## Running it

```sh
# put one outline file per course in data/raw/curriculum/ (ignored by Git; nothing is sent anywhere)
make curriculum-analyze COURSES_DIR=data/raw/curriculum ROLE=software_engineering SEMANTIC=1
```

Optional `programme.json` in that folder sets `institution`, `programme` and `source_kind`
(`real` or `synthetic_example`). The result is stored in ignored
`data/processed/curriculum_gap/<id>/report.json` and shown at **/curriculum**.

## Who can see it

The API (`/api/v1/curriculum/gap`) and the page are **admin-only** for now. A report names a
programme and its courses, so whether students should see it is your decision. To change that, relax
the dependency in `api/routes/curriculum.py` and move the nav link out of the admin check.

## The example

`docs/examples/curriculum-sample/` holds eight **invented** outlines, marked
`synthetic_example`; the page shows a red "Synthetic example" banner for them. Run against the real
market data for software engineering (September 2026), the example names 10 of the 30 most common
skills, finds 4 more possibly covered (AWS, Azure, GitHub, Relational databases) and misses 16,
led by CI/CD, React and TypeScript. That says nothing about any real curriculum; it only shows the
pipeline works.

## Limits

- An outline that does not name a skill may still teach it, for example in labs or projects.
- A skill's share is how often postings name it, not proof that employers require it.
- Only dictionary skills are recognised, and matching is by name.
- The market data is one source over four months, not all jobs.

## Status

Built and tested on synthetic outlines. It has **not** been run on a real curriculum, because none
was available. Supplying real outlines is the next step.
