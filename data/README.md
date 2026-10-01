# Data zones

The repository contains directory structure and documentation only. Real job
alerts, CVs and derived datasets remain local and are excluded from Git.

| Zone | Purpose | Version-controlled? |
| --- | --- | --- |
| `raw/` | Immutable source files such as MBOX archives | No |
| `staging/` | Parsed records before validation | No |
| `processed/` | Normalised, deduplicated analytical records | No |
| `annotations/` | Human-reviewed labels | Only anonymised releases |
| `synthetic/` | Generated test fixtures | Yes |
| `manifests/` | Checksums, schemas and source provenance | Yes |

Every ingestion run should record its source, collection date, checksum,
parser version and record counts in a manifest. Never commit personal data.

The email pipeline uses versioned JSONL contracts:

- `email-alert/v1`: one privacy-reduced source email with provenance.
- `vacancy-candidate/v2`: one proposed vacancy segment with inclusive source
  line numbers, not yet a canonical demand observation.
- `quarantine-record/v1`: an excluded source reference and recovery action.
- `review-issue/v1`: an ambiguity that must be resolved or sampled during
  quality evaluation.

Human labels follow `alert-annotation/v1`; see
`data/annotations/README.md` for the review rubric and evaluation workflow.
