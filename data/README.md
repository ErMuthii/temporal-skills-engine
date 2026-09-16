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
