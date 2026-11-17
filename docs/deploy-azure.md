# Deploy Temporal Skills Analysis on an Azure VM

This guide deploys the student application with the existing 194,004-posting merged
cohort. It uses an Ubuntu VM, Docker Compose, PostgreSQL, FastAPI, Nginx and Caddy for
HTTPS. Commands marked **Mac** run in your local project; commands marked **VM** run
after SSH login. No VM has been created and no live data has been transferred by
preparing this guide.

## 1. What users access, and where the LLM results live

The deployed request path is:

```text
Student browser → HTTPS/Caddy → React/Nginx → FastAPI → PostgreSQL
                       Clerk authenticates the signed-in user
```

The offline preparation path has already run:

```text
Source postings → TF-IDF + logistic regression → LLM extraction
→ merge with baseline dictionary extraction → published PostgreSQL batch
```

Students do not open your Drive folders or `.jsonl.gz` files. The API reads the
published database records and returns skills, trends, recommendations and evidence.
The structured JSON for accepted LLM extractions is retained in
`market_posting_extractions.result.structured_extraction`. Normalized skill mentions
and original text offsets are in `market_skill_evidence`; source descriptions are in
`market_postings`. Vocabulary snapshots, stored pathway-model weights, role profiles,
co-occurrence counts and prepared reports are also in PostgreSQL.

The current interface presents the derived information; it does not expose every raw
LLM JSON object as a downloadable student-facing file. Preserving that JSON in the
database does not automatically create a JSON download screen.

Current published corpus: `51dec38abd1f2c99590ea1a139a788299c411d01c092b07e9638731b2e7152a3`.
Current reporting batch: `6de20ace61c748f0013def8d2db8b4fbdc5f0fdaccb641e477ab0f4c9da11ed8`.

- Total: **194,004** unique postings.
- LLM extractions used: **36,464** postings; dictionary extractions retained: **157,540**.
- Scope: January 2025–October 2026; latest source posting is 13 October 2026.
- Main compact reports already prepared: all pathways plus six selectable pathways.

A production GPU and a Qwen server are unnecessary for this serving path. The optional
fine-tuned GLiNER model reads uploaded CVs on the CPU. The stored pathway classifier
runs from its saved weights. Public explanations use deterministic templates in this
configuration, so a Groq/OpenAI key is not needed for normal student requests.

## 2. Choose the VM and domain

Start with **2–4 vCPUs, 8 GB RAM, an x86-64 Ubuntu 24.04 LTS image and approximately
100 GB of persistent SSD storage**. Four vCPUs give more headroom for simultaneous CV
uploads and database work. These are starting specifications for a small demonstration,
not a measured concurrency guarantee.

The local database currently occupies approximately **13 GB**, including historical
batches. The selected export below contains public market tables; allow additional
space for Docker images, the CV model, restored indexes, builds and backups. Do not
copy the 4.4-million-posting source archive onto the deployment VM.

In the Azure portal:

1. Select your Azure for Students subscription and inspect the remaining credit.
2. Create a resource group such as `temporal-skills-demo`.
3. Create a Linux VM with the specifications above, using an SSH public key.
4. Choose a region with subscription capacity and acceptable measured latency from
   your expected users. Compare the portal's quote before creating the VM.
5. Use a persistent public IP and note it down.
6. Permit inbound TCP **80 and 443** publicly. Limit TCP **22** to your own public IP.
   Leave PostgreSQL 5432, FastAPI 8000 and the internal frontend port 8080 closed.
7. Check the combined estimate for VM, disk, public IP and bandwidth. Credit duration
   depends on that quote; a $100 balance does not imply a year of hosting.

Use a domain or subdomain you control, for example `skills.yourdomain.com`. Create an
A record pointing to the VM's public IPv4 address. Remove a conflicting AAAA record
unless IPv6 is also configured. Clerk production setup will also request DNS records
under a domain you can manage. The domain is not supplied by this repository.

Official references: [Azure Linux VM creation](https://learn.microsoft.com/en-us/azure/virtual-machines/linux/quick-create-portal),
[Azure pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/).

## 3. Configure production Clerk authentication

In the Clerk dashboard, create/configure the production instance for your domain and
complete its DNS verification. Enable the sign-in methods you intend to demonstrate.
Collect its publishable key and secret key from the same production instance.

- The publishable key goes into the React build as `VITE_CLERK_PUBLISHABLE_KEY`.
- The secret key goes only into the backend environment as `CLERK_SECRET_KEY`.
- Set authorized parties and allowed origins to your exact HTTPS origin, with no
  trailing slash: `["https://skills.yourdomain.com"]`.
- Add any allowed redirect URLs requested by Clerk for that domain.

Development and production Clerk users have different identities. The export script
below deliberately excludes local user preferences and private email workspaces.
Students sign up in the production instance and save their skills there. Your local
accounts remain on your Mac. To grant yourself production admin access later, use
**your production Clerk user ID**, not your email or development user ID.

[Clerk production deployment guide](https://clerk.com/docs/guides/development/deployment/production).

## 4. Prepare the public market-data export — Mac

Start Docker Desktop and confirm the existing application/database are running.
From the project root:

```bash
cd "/Users/EricMuthii/Desktop/Final Year Project Workfile/temporal-analysis-engine"
bash deploy/export-market-data.sh backups/market-data.dump
shasum -a 256 backups/market-data.dump
```

The script exports an explicit allowlist: market postings, extraction JSON, evidence,
vocabularies, relations, stored models, role/skill profiles and caches. It exports all
versions in those tables to retain their dependencies and history. It excludes private
email training tables, local preferences and administrator candidate-review decisions.
This is a data-only archive, not a complete database schema backup.

Do not rerun the export using the same filename: the script refuses to overwrite it.
Use a new timestamped filename when producing another export. Keep the printed hash.
A successful `pg_dump` establishes a consistent database snapshot while your local
application continues running. Do not rerun classification or LLM extraction.

Package the current working code, including the uncommitted deployment fixes. This
avoids relying on a Git remote that may not contain your latest changes:

```bash
COPYFILE_DISABLE=1 tar \
  --exclude='.env*' \
  --exclude='backend/.venv' \
  --exclude='backend/.mypy_cache' \
  --exclude='backend/.pytest_cache' \
  --exclude='backend/.ruff_cache' \
  --exclude='*/__pycache__' \
  --exclude='frontend/node_modules' \
  --exclude='frontend/dist' \
  --exclude='*.log' \
  -czf /tmp/temporal-skills-code.tar.gz \
  compose.production.yaml deploy backend frontend scripts/check_deployment.py
```

This includes neither your root `.env` nor `data/` nor model artifacts. Store all dumps
in ignored `backups/`; never commit them or place them in frontend/public assets.

## 5. Install Docker on the VM

**Mac:** replace the example address with the real public IP:

```bash
ssh azureuser@YOUR_VM_PUBLIC_IP
```

**VM:** on a fresh Ubuntu VM, use Docker's official repository:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl rsync
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
exit
```

Reconnect to activate the Docker group membership:

```bash
ssh azureuser@YOUR_VM_PUBLIC_IP
```

**VM:**

```bash
docker --version
docker compose version
mkdir -p ~/temporal-analysis-engine/backups ~/temporal-analysis-engine/models/artifacts/cv-model
chmod 700 ~/temporal-analysis-engine/backups
```

[Official Docker Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/).
Docker-group membership grants host-level privileges; use your own deployment account.

## 6. Transfer the application and saved results — Mac

Open a second Mac terminal in the project root:

```bash
scp /tmp/temporal-skills-code.tar.gz azureuser@YOUR_VM_PUBLIC_IP:~/temporal-analysis-engine/
rsync -avP backups/market-data.dump azureuser@YOUR_VM_PUBLIC_IP:~/temporal-analysis-engine/backups/
rsync -avP \
  models/artifacts/extractor-v1/results/a0c77ccc362c/final/ \
  azureuser@YOUR_VM_PUBLIC_IP:~/temporal-analysis-engine/models/artifacts/cv-model/
```

The final slash copies the **contents** of the trained CV model folder. The recorded
model folder is approximately 593 MB. If you intentionally serve dictionary-only CV
reading, omit this transfer and set `CV_MODEL=false` and `CV_MODEL_PATH=` in step 7.
All job-market results still work in that mode.

**VM:**

```bash
cd ~/temporal-analysis-engine
tar -xzf temporal-skills-code.tar.gz
sha256sum backups/market-data.dump
chmod -R a+rX models/artifacts/cv-model
```

Compare the database archive checksum with step 4 before restoring it. Do not proceed
if they differ. The model's readable permissions let the backend's non-root container
user read the trained model; they do not expose CV uploads or credentials.

## 7. Set the production environment — VM

```bash
cp deploy/production.env.example .env.production
chmod 600 .env.production
openssl rand -hex 32
nano .env.production
```

Paste the generated hex password into `POSTGRES_PASSWORD`. Fill in your domain,
certificate contact email, production Clerk keys and authorized parties. The domain
value has no scheme; the authorized-party URL starts with `https://`.

Keep `CV_MODEL=true`, `CV_MODEL_PATH=/models/cv` and
`CV_MODEL_DIR=./models/artifacts/cv-model` if you copied the trained CV model.
`ADMIN_CLERK_USER_IDS=[]` is a valid initial setting. Never put `CLERK_SECRET_KEY` in a
`VITE_` variable: Vite variables are part of the browser bundle.

Define this helper **in each new VM terminal**:

```bash
dc() {
  docker compose --env-file .env.production \
    -f compose.production.yaml -f deploy/compose.https.yaml "$@"
}
```

Validate without printing credentials:

```bash
dc config --quiet
```

The base production Compose file is standalone. Do not combine it with development
`compose.yaml`. The HTTPS override adds Caddy on ports 80/443. The frontend's direct
8080 listener is bound only to localhost; PostgreSQL and FastAPI have no public port.

## 8. Build, migrate and restore — VM

Build for the VM's own CPU architecture:

```bash
dc build backend frontend
dc up -d db
dc exec -T db sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
dc run --rm backend uv run --no-sync alembic upgrade head
```

The first CV-enabled image build can take several minutes. Start with **one** API
worker: multiple workers each load another copy of the CV model and process caches.

The next command is for the new, empty production market tables only. Do not restore
a data-only archive over an already populated deployment:

```bash
dc exec -T db sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --data-only --no-owner --no-acl --single-transaction --exit-on-error' \
  < backups/market-data.dump
```

The schema was created by Alembic. The data archive restores market data and prepared
reports without replacing the migration version. Restore duration depends on the VM
and storage; it is not an LLM run. If it fails, stop and inspect the error; do not
start the application over a partial or mismatched dataset.

Refresh PostgreSQL query-planner statistics after the bulk restore:

```bash
dc exec -T -e 'PGOPTIONS=-c max_parallel_maintenance_workers=0' db sh -c \
  'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "ANALYZE;"'
```

Confirm the data before starting public access:

```bash
dc exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT count(*) AS merged_postings
FROM market_postings
WHERE corpus_id='51dec38abd1f2c99590ea1a139a788299c411d01c092b07e9638731b2e7152a3';
SELECT batch_id, status FROM market_extraction_batches ORDER BY created_at DESC LIMIT 1;
SELECT count(*) AS prepared_compact_reports
FROM market_trend_cache
WHERE batch_id='6de20ace61c748f0013def8d2db8b4fbdc5f0fdaccb641e477ab0f4c9da11ed8'
AND report->>'format'='trend-columns/v1';
SQL
```

Expected: **194004**, the reporting batch above with `completed`, and at least **7**
prepared compact reports. The export includes stored pathway weights, profiles and
pair counts. Do not train a new classifier or rebuild all profiles on first startup.

## 9. Start HTTPS and sign in — VM, then browser

Once DNS points to the server and Clerk DNS verification is complete:

```bash
dc up -d backend frontend edge
dc ps
dc logs --tail=80 backend edge
```

Caddy provisions and renews HTTPS certificates automatically for the configured
hostname when DNS and inbound access are correct. [Caddy HTTPS documentation](https://caddyserver.com/docs/automatic-https).

Check API/model health from inside the deployment:

```bash
dc exec -T backend python -c \
  'import json,urllib.request; print(json.load(urllib.request.urlopen("http://127.0.0.1:8000/health")))'
```

With the CV model enabled, wait for `cv_model.state` to become `ready`. Overall
`healthy` alone does not prove the database was restored or that the model is ready.

Open `https://skills.yourdomain.com`, sign up, select **All digital tech** and check
194,004 postings. Then choose a pathway, inspect a skill's source excerpt, confirm
skills from a synthetic CV and open My gap report. Download one PDF. Use a synthetic
CV for initial checks rather than sending another person's private document.

If granting yourself admin access, copy the new production `user_...` ID into the
JSON array `ADMIN_CLERK_USER_IDS`, then run `dc up -d backend`. Local annotation and
training workflows remain disabled; their private archives are not part of this
student-facing deployment package.

## 10. Check speed before sharing the URL

Existing improvements are included:

- Nginx serves a compiled React build, with cached hashed assets and compression.
- API compact reports preserve the statistics while avoiding repeated object keys.
- Prepared compressed reports are stored in PostgreSQL and survive application restart.
- A bounded server memory cache and two recent client views avoid repeated work.
- The offline job LLM is not invoked by students' page requests.

Local measurements before deployment: original all-pathways JSON approximately
134 MB; compact decoded JSON 23.8 MB; gzip transfer 2.14 MB. Prepared report retrieval
after clearing process memory was approximately 0.02–0.18 seconds across the seven
main views. These exclude browser rendering and do not guarantee cloud performance.

Use Chrome/Edge DevTools → Network while signed in:

1. Confirm trend requests include `compact=true`.
2. Check `Content-Encoding: gzip` and the transferred size. The all-pathways response
   should be about 2.1 MB; a protocol may show a different transport encoding at the edge.
3. Switch away and back. Recent completed views should be reused instead of regenerated.
4. Inspect a CV upload, gap request and PDF request separately; they have different work.

For a small authenticated concurrency check, **on your Mac** run:

```bash
python3 scripts/check_deployment.py \
  --url https://skills.yourdomain.com \
  --expected-postings 194004 --requests 10 --concurrency 5
```

While signed in, copy the short-lived Bearer session token from one API request in
DevTools → Network → Request Headers → Authorization. Paste it only into the script's
hidden prompt. This is **not** the Clerk secret API key. The script keeps it in process
memory and prints only counts/timings; do not share or save it. An expired token returns
401; sign in again and use a fresh one.

The script checks the seven main counts, prepares any missing compact reports and
measures ten software-pathway requests with up to five in flight. Download timing
excludes JSON parsing and browser rendering. It is a small demonstration workload,
not proof of capacity for an arbitrary number of students.

Suggested release targets, measured from a normal user connection:

| Interaction | Initial target |
|---|---|
| Previously loaded pathway switch | Under 1 second to update visibly |
| Prepared pathway report, new browser visit | Under 2–3 seconds end to end |
| All-pathways view, new browser visit | Under 3–5 seconds end to end |
| Gap report | Under 3–5 seconds |
| Warm CV extraction | Under 8 seconds, with model state checked |

Treat these as acceptance targets, not results we have already measured on Azure.
If they are missed, inspect the bottleneck before buying more resources:

- Large JSON download: confirm the compact frontend and prepared caches were deployed.
- Slow first filtered query: visit the expected geography/pathway combinations once;
  those combinations may not have a prepared report yet.
- Slow database queries: confirm `ANALYZE` ran and the profiles/model/cache tables exist.
- CPU saturation: inspect `dc stats --no-stream`; resize or limit simultaneous CV work.
- Growing memory/swap: keep one API worker; consider more RAM if memory is exhausted.
- Fast API but sluggish browser: measure client parsing/rendering; a larger VM does not
  directly fix browser work. Pagination/lazy loading would be the next improvement.

Do not run the archive classifier, new LLM extraction, model training or report rebuilds
on this small serving VM during a presentation.

## 11. Backups, updates and presentation day

After production users begin saving skills, back up the complete **production** database
so preferences are included. **VM**, with the `dc` helper defined:

```bash
umask 077
backup_path="backups/production-$(date -u +%Y%m%dT%H%M%SZ).dump"
dc exec -T db sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-acl' \
  > "$backup_path"
ls -lh "$backup_path"
```

Keep an off-VM copy through your private SSH connection. Verify restoration into a
separate empty database before relying on a backup. Backups can contain production
preferences: keep them private and out of Git/web directories. Schedule daily backups
using the same absolute-path command in cron once the deployment directory is fixed;
keep an off-VM copy and monitor retained backup size. Do not treat Docker restart
policies or a running VM as backups.

For a future code update: produce a new source archive, back up production, transfer
and extract it, run `dc build backend frontend`, run any new Alembic migration with
`dc run --rm backend uv run --no-sync alembic upgrade head`, then run
`dc up -d backend frontend edge`. Rebuilding the frontend is required after changing
its publishable key. Existing database/Caddy volumes remain in place. This simple
single-server workflow can have a brief restart interruption.

Before presentation: leave the VM running, confirm model readiness and authentication,
visit the seven main views plus the filters you intend to demonstrate, and open a gap
report and PDF once. Do not change keys, deploy code or rebuild datasets immediately
before the demonstration. Stop or resize the VM only when it is no longer needed;
Azure persistent disks/public IPs can still incur charges after compute is deallocated.
Never run `docker compose down -v` against this deployment: that removes persistent
volumes, including the database and certificate state.

## Prepared files

- `compose.production.yaml`: isolated production database/API/frontend.
- `deploy/compose.https.yaml` and `deploy/Caddyfile`: HTTPS edge.
- `deploy/production.env.example`: non-secret configuration template.
- `deploy/export-market-data.sh`: explicit public-market allowlist export.
- `scripts/check_deployment.py`: authenticated count/download/concurrency check.

The deployment files are prepared, but the cloud VM, domain, production credentials,
actual transfer/restore and performance results still need to be completed on your
chosen Azure subscription. No public endpoint has been launched by this guide.
