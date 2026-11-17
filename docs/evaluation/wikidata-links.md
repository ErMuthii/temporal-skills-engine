# Wikidata links for the v5 vocabulary

Status: built and loaded on 25 October 2026. The owner's review of the sample is still to do.

## Inputs

| Input | Value |
|---|---|
| Vocabulary | `local-skills/v5-reviewed-2892fb67927d`, 426 skills |
| Snapshot | `data/processed/wikidata/caf33d9a…` (names only sent; 241 queries in the last resumed run) |
| Link set | `data/processed/wikidata/links/b3ea4a8b…` |
| Relation version | `wikidata-links/v3-b3ea4a8b3c51` (loaded into PostgreSQL) |

## Counts

| Status | Skills |
|---|---|
| linked automatically | 271 |
| linked by override | 2 |
| unlinked by override | 14 |
| ambiguous (left unlinked) | 45 |
| type mismatch (left unlinked) | 52 |
| no match | 42 |

The 63 broader edges come from two sources:

- **The linked item itself is a vocabulary skill.** For example, Continuous integration → DevOps,
  and C# → .NET.
- **The reviewed class map.** For example, PostgreSQL → Relational databases, Kanban → Agile
  development, and PyTorch → Machine learning.

The class map has 10 entries:

- relational DBMS, NoSQL DBMS and DBMS;
- version control system;
- continuous integration software;
- agile software development;
- machine learning framework;
- information security;
- data warehouse;
- Linux distribution.

## What the first pass got wrong, and what changed

The first link set used looser rules: 279 links and 43 edges, before the class map was added.
Scanning every linked skill and every edge by hand found these problems:

- **Loose description test for concepts.** Words such as "test", "code" and "design" counted as
  computing. As a result:
  - Agile linked to a 1967 nuclear test;
  - SLOs linked to Slovenia's vehicle code;
  - SOAR linked to a spaceplane;
  - Computer networking linked to a generic "networking".

  The test now needs a whole computing word, and these links are either gone or now point to the
  right item.
- **Chains of `part of`.** Selenium, Cypress and JUnit were linked to Test-driven development,
  and MySQL to Software architecture. `part of` is now followed only as the first step.
- **Product names that match something else.** These were unlinked by override, each with a
  reason in `wikidata_overrides.json`:
  - Snowflake (censorship software);
  - Firewalls (a video game);
  - AWS CDK and AWS Bedrock (unrelated libraries);
  - RDS (a Linux distribution);
  - Amazon ECS (Elastic Cloud Storage, through the alias "ECS");
  - Database activity monitoring (digital asset management);
  - RAG (a research project);
  - AutoGen (GNU AutoGen);
  - Databricks, Datadog, Okta, SageMaker and dbt (their Python client packages).
- **Software treated as a creative work.** Wikidata files all software under *creative work*,
  which is a denied class. That had kept Databases, Microservices, GraphQL, JSON, REST APIs and
  Generative AI unlinked, and marked Docker Compose and load balancers as "not a skill" in the
  vocabulary cycle's hints. A denied class now counts only when the item is not also software,
  a computer language, a platform or a certification (`wikidata-links/v3`).
- **Overrides that link to the right item.** Algorithms now points to Q8366 (algorithm) and
  Agile to Q30232 (agile software development).
- **Blocked edges.** Eleven edges were blocked, each with a reason, including:
  - Confluence → Version control;
  - Software composition analysis → Data analysis and → Algorithms;
  - Reinforcement learning → Algorithms;
  - Event-driven architecture → Systems engineering;
  - Software architecture → Systems engineering;
  - Microservices → Design patterns, and Serverless computing → Enterprise architecture;
  - SSAS, SSIS and SSRS → Databases (only through being part of SQL Server).

These checks were made while building the set. They are not an independent measure of
precision.

## Owner review still needed

`review-sample.json` in the link-set folder has 50 linked skills chosen by hash, all 45
ambiguous skills and all 63 edges, each with a blank verdict. Until the verdicts are filled in,
describe the related-coverage figure in the gap report as indicative.
