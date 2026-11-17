# Colab and Kaggle extraction lanes

The 433,215 high-score postings are assigned by
`blake2b(posting_key, digest_size=8) % 64`. Use one notebook per lane:

| Lane | Buckets | Postings | Notebook |
| --- | --- | ---: | --- |
| Existing Colab run | 00 | 6,704 | `notebooks/tech_extraction_colab_t4.ipynb` |
| Runpod A40 | 01–47 | 317,778 | `docs/runpod-a40-high075.md` |
| New Colab T4 | 48–55 | 54,439 | `notebooks/tech_extraction_colab_high075_48_55.ipynb` |
| Kaggle T4 | 56–63 | 54,294 | `notebooks/tech_extraction_kaggle_high075_56_63.ipynb` |

These are assignments, not completed extraction counts. The notebooks run
Qwen3.5-4B with the current grounded schema. They save distinct inputs and
outputs in `MyDrive/tech-extraction/`; rerunning their worker cells restores
sealed output parts and skips postings already extracted successfully.

## Colab

Import `notebooks/tech_extraction_colab_high075_48_55.ipynb`, select a T4 GPU,
and run cells in order. Sign in to the Google account that contains
`MyDrive/tech-extraction/input/retained.jsonl.gz` when the first cell mounts
Drive. The notebook saves the selected input to
`MyDrive/tech-extraction/input/high075-buckets-48-55.jsonl.gz` and results to
`MyDrive/tech-extraction/runs/colab-t4-high075-buckets-48-55-v1/first-run/`.

## Kaggle

Import `notebooks/tech_extraction_kaggle_high075_56_63.ipynb` into a **private**
Kaggle notebook. Select a T4 GPU and enable Internet. In its Secrets settings,
create `RCLONE_CONFIG_BASE64`. On the Mac, copy the existing rclone config as
base64, then paste that value **only into the Kaggle secret**, never a notebook
cell or chat:

```bash
base64 < "$HOME/.config/rclone/tech-extraction.conf" | tr -d '\n' | pbcopy
```

Give the notebook access to that secret. The config is decoded under `/tmp`,
while downloaded posting data and worker files live under `/kaggle/temp`, so
they are not included in saved Kaggle notebook outputs. The notebook saves the
selected input to `MyDrive/tech-extraction/input/high075-buckets-56-63.jsonl.gz`
and results to
`MyDrive/tech-extraction/runs/kaggle-t4-high075-buckets-56-63-v1/first-run/`.

If the first cell reports `Temporary failure resolving` for Ubuntu or other
package hosts, the runtime has no outbound Internet. In the notebook's
**Settings → Session options**, switch **Internet** to **On**, restart the
session, and rerun the first cell. The first cell now checks connectivity
before attempting `apt-get`; package installation and Drive backup both need
working Internet.

## Run and resume

Run each notebook's cells in order. The server cell can take several minutes
to load the model. The worker cell processes as many postings as it can in a
six-hour window; it has no 1,000-posting limit. Sealed parts are copied to
Drive about every two minutes and once when the worker exits. If a runtime
disconnects, reconnect and rerun the cells in the same notebook and folder.
`progress.json` distinguishes `ok`, `failed`, and `output_limit` records.
Only `ok` rows count as completed structured extractions.

The two notebooks can run concurrently with the A40. Their combined assignment
still represents much more inference work than one free session on each service
can finish. Budget and free-runtime limits do not change the shard allocation;
unfinished rows remain available for later sessions.
