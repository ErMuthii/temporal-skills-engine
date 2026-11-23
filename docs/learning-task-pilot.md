# Learning tasks from job descriptions

Skills can show task suggestions for any tracked skill in any pathway, or across all pathways.
My skills and the web gap report check up to three skills from their existing suggestion or gap
lists when the reader opens the task section. The PDF includes one supported task per skill for
the same top gaps. Wording clusters and recent excerpts remain available on Skills.

The current method (`learning-tasks/v3`) uses platform-specific and shared task
patterns. For example, a clause that explicitly links a tool to automating regression tests
can support the same activity for Playwright or another testing tool. There are additional
rules for common SQL querying, defensive SIEM workflows, and common AWS activities. Broad fields
and credentials do
not qualify as tasks. Skill ranks and coverage still use the published batch's vocabulary.

For each skill in a completed batch, the application indexes task matches across every
posting that names it. A first visit starts preparation in the background. The index records one
verified source pointer per posting and task and is reused for later views. The report applies its
pathway, country, month and specific role filters to both the denominator and task support. A post
can support several tasks. A card requires at least 30 postings naming the skill in the view and
at least five supporting postings for the task. It shows up to three matching excerpts and labels
the practice exercise separately.

Counts cover the complete filtered view. The rules cover common English wording and miss some
paraphrases, activities outside the rule catalogue, and tasks expressed across sentences.
They do not separate required from preferred experience. A low-evidence result means no tracked
task reached the evidence threshold, even when many postings named the skill.

Use the existing market CLI to prebuild indexes for common skills before opening the app:

```sh
cd backend
uv run python -m skillgap.market.cli learning-tasks --batch-id <completed-batch-id> \
  --skill-id skill:python --skill-id skill:aws
```

The following corpus checks used the earlier sampled implementation.

## Expanded corpus check

Representative supported tasks on reporting batch `6de20ace61c7…` included React interfaces
(10), SQL queries in Data & AI (35), Terraform provisioning (17), SIEM alert triage (15),
Playwright testing (15), and Kotlin mobile app development (31). Each count was measured
among 1,000 sampled postings naming that skill in its pathway.

In the AWS Infrastructure view, v3 found 50 postings supporting provisioning or managing AWS
infrastructure and 13 supporting infrastructure as code. The Data & AI view had 10 supporting
AWS data pipelines. Each view contained 1,000 sampled AWS postings. The same thresholds apply.
An AWS service name on its own does not support a task.

## First corpus check

On reporting batch `6de20ace61c7…`, each pathway/skill view contained 1,000 sampled postings.

| Pathway and skill | Supported tasks and distinct posting counts |
| --- | --- |
| Infrastructure, Azure | Azure Pipelines 20, Azure monitoring 6 |
| Data & AI, Python | Data analysis 8, automation 8, data pipelines 5 |
| Software Engineering, Python | Backend services 14, automation 8 |

A separate sample of 450 postings per view excluded the postings used in the cards.
A spot check covered 13 matched excerpts and 15 withheld excerpts, including vague
experience requirements, mixed tool lists and alternatives. This was a qualitative check.
The automated regressions also cover repeated mentions, verified source offsets and filters.

## Cybersecurity taxonomy preview

Preview the new reporting version from a completed parent:

```sh
cd backend
uv run python -m skillgap.market.llm_merge \
  --root ../data/processed/extraction_merge \
  --curate-batch <completed-reporting-batch-id> --retire-cybersecurity
```

On `6de20ace61c7…` the preview found two umbrella IDs with 36,206 mentions across 13,816 distinct
postings. The candidate version `llm-report/v2-11bd08d4d51a` keeps the same posting cohort, the
Cybersecurity pathway and specific security skills. The preview did not change the active batch
or users' coverage. When releasing the candidate, refresh batch-derived reports and usage
clusters and verify the changes to skill coverage against the parent.
