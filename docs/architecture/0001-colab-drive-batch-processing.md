# ADR 0001: Colab batch processing with Drive artifact storage

Status: accepted for the public-data workflow.

## Context

The pinned OpenJobData full inventory is approximately 52 GB, while the developer
Mac had approximately 13.7 GB free. The user has a personal Google Drive account
with a stated 5 TB allowance and can access Colab. Local mirroring of all raw
files would exhaust storage. Notebook runtime disk/RAM and Drive capacity are
different resources, and Colab sessions are not durable compute workers.

## Decision

Use Drive as a persistent public-source/derived-artifact archive, with a dedicated
project subtree and immutable repository revision/checksum manifests. Run the
existing Python normalization and dictionary extraction modules in an interactive
Colab session. Use one bounded file-sized scratch directory at a time on the VM,
and persist compressed technical event records plus independently verified
completion checkpoints. Start with two files and allow explicit subsequent chunks.

PostgreSQL remains the application's canonical source of truth. No Drive-backed
live database, SQLite application store, new microservice, public tunnel or cloud
API deployment is introduced. Event shards are not directly imported or counted
as unique jobs; global lifecycle/version consolidation and a chosen corpus export
must precede market analysis.

Ship current allowlisted Python source, taxonomy and lockfile as a hash-bound ZIP
so uncommitted development code can be tested without uploading credentials,
private data, model weights or the whole working directory. The user authorizes
Drive mounting in Colab; Mac mounts and account settings are not changed.

## Consequences

- Runtime resets lose only scratch state; committed Drive checkpoints enable resume.
- Copies are checksum-checked; missing artifacts after an interruption can be rebuilt.
  Corrupt existing artifacts fail instead of being overwritten silently.
- Drive writes need synchronization before disconnecting. File-level readback on
  a mounted filesystem is not a separate remote-server durability guarantee.
- Only the worker's uniquely created temporary directories are removed automatically.
  Raw archives, existing application datasets and private annotation files are preserved.
- Free Colab runtime/Drive I/O limits can interrupt progress. No keep-alive, account
  rotation, background remote workers or service exposure is used to bypass limits.
- The current technical-title classifier and taxonomy are provisional. Full
  acquisition does not prove full eligibility/extraction recall or market representativeness.
- Geographic normalization and an independently labeled extraction evaluation
  remain necessary before public skill-demand claims.
