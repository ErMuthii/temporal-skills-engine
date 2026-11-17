# Colab + personal Google Drive setup

Google Drive is the persistent archive; Colab is the CPU processing environment.
Your Mac continues to run the frontend/backend/PostgreSQL development stack.
This setup does not mount/unmount Drive on your Mac, use a paid API, train a
model, require Hugging Face login, or connect the notebook to your local database.

## Prepare the two upload files

From the repository root:

```bash
make colab-package
```

The command prints the absolute paths of a matching `.ipynb` notebook and small
runtime ZIP under ignored `data/processed/colab_setup/<bundle-id>/`. The ZIP
contains only Python source, `skill_taxonomy.json`, `pyproject.toml` and `uv.lock`.
It excludes `.env`, email data, labels, database dumps, frontend dependencies and
model artifacts. Source and archive checksums are embedded in the matching notebook.
Regenerate both files after changing pipeline code; do not mix different bundles.

## Open and authorize Colab

1. Open <https://colab.research.google.com/> using the personal account with your
   Drive storage. The prepared notebook is already uploaded under
   [`My Drive/TemporalSkillsEngine/OpenJobData/openjobdata_colab_full_workflow.ipynb`](https://drive.google.com/file/d/1ds9waSZbWl5N2617LuWQVBbW4K9qAx4G/view?usp=drivesdk);
   open it with Google Colaboratory. It is matched to the saved
   `03a5b4ae1845` runtime archive. The earlier `openjobdata_colab.ipynb` is
   retained but does not include the full-corpus and evaluation cells. For a
   later code bundle, choose **File → Upload notebook** and select the newly
   generated matching `.ipynb`.
2. Use **Runtime → Change runtime type → CPU**. The initial dictionary baseline
   does not need a GPU or a paid Colab subscription.
3. Run the mount cell and authorize your account yourself. Mounting grants the
   notebook access to Drive; only use the supplied notebook and matching ZIP.
4. Run the setup cell. The matching runtime ZIP is already uploaded in the default
   `runtime/<bundle-id>/` path and should be reused without an upload prompt.
   For a new bundle, upload only the matching runtime ZIP when prompted. Never upload
   `.env`, MBOX files, CVs, annotation folders or the entire repository.
5. Run the environment cell. It installs pinned uv and the locked backend with
   the PyArrow extra in a separate Python 3.12 environment, independent of the
   notebook kernel's Python version. No GLiNER weights are downloaded in this setup.
6. Run the plan cell and inspect its file counts/bytes. It fetches metadata only.
   Check available Drive quota in your browser; 5 TB total capacity is not proof
   that all of it is currently unused.
7. Run the two-file smoke test, then the inspection cell. Send the summary output
   back for review before enabling the larger acquisition chunks.

## Optional Codex → Colab MCP connection

The official [Google Colab MCP server](https://github.com/googlecolab/colab-mcp)
bridges a local agent to a Colab browser tab. It is separate from the Google
Drive connector: configuring it does not select a Drive account, mount Drive,
or start the dataset download. The local launcher provides startup-visible
discovery and call controls for clients that do not refresh dynamic tool lists.

This machine's Codex user configuration registers `colab-mcp` with the absolute
uvx launcher, isolated Python 3.13, and server revision
`b9ab3899e0f1fa493390b1fd6d54aa2e464ecdf1` (package version 1.0.1).
It uses a 60-second startup timeout and 120-second tool timeout. The backend's
Python 3.12 environment is unchanged. These machine-local settings are not part
of the repository or the cloud runtime ZIP.

The configured launcher runs `scripts/colab_mcp_ipv4.py`. On this Mac, the
upstream `localhost` bind with port zero allocated one IPv6 port and a different
IPv4 port, but advertised only the IPv6 one. The launcher binds the local
WebSocket to `127.0.0.1` so its advertised port and IPv4 port match. A local
check confirmed MCP initialization and an authenticated Colab-origin WebSocket
handshake on that port. This verifies the server endpoint, not the actual browser
connection; that still needs a live Colab session.

After restarting the MCP connection in Codex, its initial tool is
`open_colab_browser_connection`. Calling it opens a Colab tab; approve the
connection yourself and select your personal account. Notebook tools become
available after the browser connects. If the chat still exposes only the initial
connection tool, use the launcher's `list_colab_tools` to fetch live tool names,
descriptions and input schemas, then `call_colab_tool` with those exact arguments.
These two controls are registered before connection. Restart the MCP server after
updating the launcher so Codex discovers them. A successful stdio handshake alone is not
proof that browser execution or dynamic tool refresh works in this Codex client.
Keep connection tokens out of screenshots, Git, and shared URLs.

If Colab shows **Local MCP disconnected**, close old MCP scratch tabs and use
only the new tab opened by the current connection request. Every server session
chooses a new local port, while an old tab keeps its previous port. This is
documented in [the upstream Colab MCP discussion](https://github.com/googlecolab/colab-mcp/discussions/84).
If Chrome asks whether Colab may access services on this device, review and
allow the prompt yourself to permit the browser-to-local-server connection.
Never share the scratch tab's full URL because its fragment carries a one-time
connection token.

Use the prepared notebook and authorize the personal Drive account with the
dataset storage before running its mount or acquisition cells. Do not substitute
the university account.
Check the connected Drive profile separately before connector uploads. Do not
run parallel acquisition writers or enable any paid compute for this setup.

The official [Codex MCP configuration guide](https://learn.chatgpt.com/docs/extend/mcp)
describes restart, configuration, and timeout settings.

Local verification on 2026-10-14: launcher help succeeded, a read-only stdio
initialization negotiated MCP protocol `2025-06-18`, and `tools/list` returned
`open_colab_browser_connection` with `listChanged: true`. The test did not open a
browser, run notebook code, or access Drive. `make compose-check` also passed.
After Codex restarted, the MCP connection tool became available, and the Drive
profile verified the intended personal account. The project folders, prepared
notebook (11,476 bytes), and matching runtime ZIP (193,110 bytes) were uploaded;
connector metadata readback verified names, MIME types, sizes, and parents.
The connector did not expose an uploaded-file checksum, so the notebook's archive
SHA256 check remains the content-integrity verification before cloud execution.
The first browser connection returned false; a resend timed out at 120 seconds.
Subsequent connection attempts also returned false, including an interactive test
of the corrected launcher. A later test using FastMCP's own client opened a fresh
tab, returned `connected: true`, and exposed `add_code_cell`, `add_text_cell`,
`delete_cell`, `get_cells`, `move_cell`, `run_code_cell`, and `update_cell`.
The temporary test client then exited, closing its Colab connection. Codex must
load the updated launcher configuration to use these tools in the chat.

A subsequent actual Codex connection returned `true`, but this chat's tool catalog
still contained only `open_colab_browser_connection`. The launcher now registers
`list_colab_tools` and `call_colab_tool` at startup to avoid that dependency.
Local tests verified discovery before connection, live schema retrieval, argument
forwarding, preservation of notebook error flags, and rejection of unknown tools
and disconnected calls. An actual stdio initialization confirmed all three
controls are visible before connecting; `make compose-check` passed. After the
Codex server was restarted, the live tool list and notebook execution worked.

On 2026-10-14, the personal Drive mount succeeded on retry. Colab verified the
matching runtime ZIP by SHA256, installed the locked worker, and wrote full plan
`46526b33af4939eac84321376e8dce7ad24e794dffe808516ce6b3729cf83be8`
(438 files, 52,023,093,588 bytes). The two-file smoke test committed both active
Parquet shards and their derived event files with checkpoints. Its counts were
54,148 source rows, 2,187 technical-title rows, 1,883 usable technical event
rows, 18,567 raw skill mentions, and 235 usable events with no skill mention.
The sample spans six role families and has source posting months ranging from
2013 to 2026. A following 20-file chunk completed successfully, bringing the
same run to 22 of 438 committed files: 596,710 source rows, 24,529 technical-title
rows, 20,972 usable technical event rows, 202,998 raw skill mentions, and 2,660
usable events with no mention. That chunk processed 2,154,403,648 source bytes.
The next bounded 20-file chunk also completed, bringing the checkpoint to 42 of
438 files: 1,140,804 source rows, 46,609 technical-title rows, 39,818 usable
technical event rows, 388,459 raw mentions, and 4,996 zero-mention usable events.
Its newly processed source input was 2,122,323,990 bytes. A further bounded
chunk then completed, bringing the checkpoint to **62 of 438 planned files**.
The Colab MCP browser connection subsequently dropped. After reconnecting, the
notebook kernel had restarted and Drive needed a fresh authorization. The
personal Drive mount was restored, the same 62 checkpoints and frozen plan were
read back, and a process-list check found no live acquisition writer. The
verified `0c7752a8daa2` worker bundle reproduced the same run ID, so a single
full-inventory resume was launched with `--max-files 438`, a 60 GB per-run
source-input cap, and the 60 GB total-source cap. The next checkpoint was
committed for file **63/438** (`shard_0062.parquet`, 975 technical event rows),
and the worker started file **64/438** (`shard_0063.parquet`). The full inventory
has **not** yet completed. The Colab
scratch log is temporary; the per-file Drive checkpoints remain the durable
resume record if this runtime ends.
Run ID: `8141f734182c4b2108aebc4243eeebb05821035d80914d295e17f1164c9d5aa9`.
These are technical *event* rows, not unique jobs. The current full inventory's
dated change and closure files cover May–October 2026; October is incomplete at
the time of this test. Acquisition continues from checkpoints.

A pilot consolidation of the first 28 committed active shards completed for
June–September 2026. It reduced 26,674 technical event rows to 13,376 posting
records, preserved 133,227 mention-level evidence spans, and identified 579
same-company exact-text duplicates. Its manifest has `source_complete: false`:
this is a pipeline test, **not** a valid market estimate. The 48-posting
independent-review sample generated from that pilot includes all six role families,
24 role/month strata, and eight postings with no predicted skill mentions. The
review template is intentionally blank. Precision, recall, and skill percentages
have not yet been established by human review.

A subsequent 49-file pilot tested conservative geography cleanup. It produced
22,827 unique observed posting lifecycles for June–September and retained
228,126 explicit mention spans. On **those same records**, 599 distinct raw
supplier `country` strings collapsed to 103 canonical country/Unknown categories.
The new Unknown bucket contains 2,356 records (10.3%), including 350 ambiguous
two-letter codes and 1,207 unrecognized values. `Hybrid` is no longer a country.
Original strings remain in `supplier_country_raw`; normalized values are based
only on exact ISO 3166-1 names/codes and reviewed aliases, using
[pycountry](https://pypi.org/project/pycountry/). This makes filters cleaner,
but supplier-reported geography is still not independently verified. This
49-file corpus remains `source_complete: false` and cannot support published
skill or country percentages.

## Persistent project layout

The default path is `My Drive/TemporalSkillsEngine/OpenJobData/`:

- `runtime/<bundle-id>/`: small allowlisted runtime archive.
- `metadata/<revision>/`: pinned repository metadata and active manifest.
- `plans/full-<plan-id>.json`: every selected full source file, byte size and SHA256.
- `raw/<revision>/data/...`: checksum-verified source Parquet copies.
- `runs/<run-id>/config.json`: worker/source/taxonomy fingerprints and counting contract.
- `runs/<run-id>/events/`: compressed technical event/snapshot rows with source text,
  dates, provenance, mapped skill IDs and exact source spans.
- `runs/<run-id>/checkpoints/`: input/output checksums, counts, exclusions and completion.
- `corpora/<corpus-id>/`: consolidated posting rows, evidence-rich extraction
  sidecar, checksums, geography-quality counts, and completeness/exclusion manifest.
- `evaluations/<sample-id>/`: frozen held-out descriptions and predictions,
  blank human-review template, and evaluation manifest.

Only Colab VM scratch directories are cleaned up. Drive archives, source data and
checkpoints remain. Keep this cloud-data folder out of a Mac desktop mirror/offline
download configuration if you want to avoid recreating the original disk problem.

## What the plan acquires

At revision `c364cb2b42f835da744e5bd4da32a9d66f06d605`, the full inventory contains:

| Kind | Files | Bytes |
| --- | ---: | ---: |
| Manifest-listed current active shards | 64 | 6,827,404,181 |
| All dated full changes, including all parts/runs | 187 | 27,072,326,637 |
| All dated full closures, including all parts/runs | 187 | 18,123,362,770 |
| Total | 438 | 52,023,093,588 |

Minimal duplicates and optional companies are excluded. A 60 GB source acquisition
budget is explicit. Processing starts with two files/2 GB maximum source input.
After bounded 20-file/15 GB chunks succeed, the updated notebook also offers
a single explicitly enabled resume invocation capped by the full 438-file/60 GB
source budget; it still checkpoints each file and can be rerun after interruption.
These byte budgets cover raw source sizes, not all runtime/dependency/output space.
The worker checks temporary free space before each file and never downloads all
52 GB to the VM at once.

## Processing and restart behaviour

For each file the worker downloads or reuses a raw archive, validates SHA256/size,
copies it to Drive, normalizes eligible technical descriptions, runs dictionary
extraction and alias mapping, then saves deterministic compressed output and a
completion checkpoint. Zero-skill records are retained. Missing text/dates and
unsupported input are reported separately rather than treated as zero skills.

After inspecting the smoke test, set `CONTINUE_FULL_ACQUISITION = True` in the
larger-run cell. Rerun it while working interactively until `complete: true`,
or use the updated notebook's `RESUME_REMAINING_INVENTORY` cell after successful
bounded chunks. Never run both acquisition cells or two notebooks at once.
After a runtime reset, rerun mount/setup/environment/plan before the run cell;
completed matching files are reused. Never run two writers on the same folder.

Resume checks checkpoint identity, output hash and archived source size. Pass
`--verify-raw` for a full raw checksum recheck (which reads archived source bytes
again). Missing artifacts are rebuilt deterministically. Corrupt or mismatched
existing artifacts stop the run; do not delete cloud folders to bypass the error.
Interrupted uncommitted files are not counted as complete.

Finish a stopped batch using the notebook's **flush and unmount** cell, then
verify the files in Drive's web interface. That cell affects Colab only. Do not
disconnect during processing or before pending Drive uploads complete.

## Limits and what is not completed yet

The event shards include repeated updates, closures and snapshots. The
`consolidate` command now chooses one observed version per lifecycle, flags
conflicting posting dates, shadows legacy IDs when an explicit lifecycle exists,
and deduplicates identical normalized text within a company. It verifies
provenance and exact mention spans, and conservatively normalizes supplier
country strings while preserving the raw value. By default it refuses to
consolidate until
**all 438 planned source files** have matching checkpoints. `--allow-partial`
is exclusively for pilot diagnosis; the PostgreSQL importer rejects such a
partial corpus so it cannot silently produce misleading percentages. Legacy
reopening histories remain ambiguous. The title classifier is conservative and
not exhaustive; taxonomy matching has finite vocabulary coverage.

After acquisition completes, consolidate a June–September 2026 cohort and
create a fresh independent sample. In the Colab runtime, use the same Drive root
and frozen plan already established by the notebook:

```bash
python -m skillgap.market.cloud_cli consolidate \
  --drive-root /content/drive/MyDrive/TemporalSkillsEngine/OpenJobData \
  --plan /content/drive/MyDrive/TemporalSkillsEngine/OpenJobData/plans/full-46526b33af4939eac84321376e8dce7ad24e794dffe808516ce6b3729cf83be8.json \
  --start 2026-06-01 --end 2026-10-01
```

Use the returned corpus directory for `sample --corpus <corpus-directory>`.
For each held-out description, independently mark whether it is a technical
role and every explicitly present skill/tool/methodology span, including
mentions the extractor missed; use `skill_id: null` where the taxonomy lacks
the term. Then run `evaluate --sample-dir <sample-directory> --review-file
<completed-review.jsonl>`. Do not tune the extractor on those held-out rows.
The evaluation rejects missing reviews and invalid source offsets, and reports
exact-span, normalized-span and per-posting canonical-ID precision/recall/F1.

This setup performs inference and normalization, not model training. Model-based
expansion/GLiNER and independent precision/recall evaluation remain separate steps.
Existing Kenyan annotations and Kaggle prototype results remain untouched.

The local codebase also has a separate, bounded **eligibility audit** for the
conservative title classifier. `sample-eligibility` checks a few verified raw
source files and proposes accepted roles, rejected rows with tech hints, and
random rejected rows for independent review; `evaluate-eligibility` reports
each stratum separately. A partial-inventory sample is explicitly pilot-only.
These commands are **not in the currently running Colab worker archive**; build
and use a matching new runtime bundle after acquisition before running them.
The stratified audit cannot be pooled into market-wide recall or prevalence.

Colab resources/runtime lifetimes and Drive I/O are limited. The workflow uses
checkpoints, not keep-alive tricks or unattended remote control. More Drive storage
does not increase VM disk or RAM. See [Colab's official FAQ](https://research.google.com/colaboratory/faq.html)
and [Google's Drive integration](https://github.com/googlecolab/colabtools/blob/main/google/colab/drive.py).

The notebook's cells are syntax-checked, the worker and consolidation/evaluation
machinery have local tests, and Colab installation, Drive authorization, archive
verification, smoke ingestion and pilot consolidation have been exercised. The
full source inventory and an independently labelled evaluation are still pending.
