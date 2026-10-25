# Usage clusters: how postings use a skill

The Skills detail panel shows "How postings use this skill". It groups the sentences that name
a skill by how they are worded, so a student can see, for example, that Terraform appears in
postings about provisioning AWS infrastructure, alongside Kubernetes and Docker, and alongside
Ansible automation. The grouping comes from the same model pipeline as the rest of the batch.
It is descriptive and never feeds a demand figure.

## Method (`usage-clusters/v1`)

1. **Sentences.**
   - For each pathway and for all pathways together, take the 30 skills with the highest pooled
     share in the batch.
   - From each posting, take the first sentence that mentions the skill. Sentences end at a
     newline, a bullet, `;`, or `. ! ?` followed by whitespace, so "Node.js" and "e.g." stay
     whole.
2. **Sampling.**
   - Choose postings deterministically by hash, taking at most 3 sentences per company and
     dropping repeated sentences.
   - Use at most 400 sentences per skill. A skill with fewer than 30 is marked `too_few`.
3. **Masking.** Replace every alias of the skill with `[SKILL]`, so the groups follow the
   surrounding words, not the spelling of the skill.
4. **Embedding.** Encode with `sentence-transformers/all-MiniLM-L6-v2` at a pinned revision,
   from the local Hugging Face cache, running offline.
5. **Clustering.**
   - Run KMeans for k = 2 to 6 with seed 20261025, and keep the k with the best cosine
     silhouette.
   - Fall back to a single group when any of these holds:
     - the silhouette is below 0.08;
     - a group would hold fewer than 12 sentences, or less than 8% of them;
     - there are fewer than 60 sentences.
6. **Labels.**
   - Each group is labelled with its two most distinctive words or two-word phrases (class-based
     TF-IDF). The skill's own aliases and filler words are excluded.
   - A word labels only the group where it scores highest, so two groups never share a label.
7. **Shown with each group:**
   - its share of the sampled postings;
   - the tracked skills (kinds skill, concept or methodology) named in the same sentence in at
     least 10% of the group;
   - two example sentences from different postings, rebuilt from the posting text and checked
     against the stored offsets.

Results are written to `market_skill_usage` with a marker row in `market_skill_usage_builds`
(migration 0016), in one transaction. A batch is either fully built or not built.

## Commands

```sh
make usage-clusters BATCH_ID=<batch>          # FETCH=1 only for the first model download
```

The API is `GET /api/v1/market/batches/{batch}/skills/{skill}/usage?role=<pathway>`. It returns
one of these states: `not_built`, `not_in_top`, `too_few`, `single` or `clustered`. The panel
stays hidden for the first two.

## Results on the current batch (`5d10aaaf…`)

The build took about 10 minutes on a laptop CPU and wrote 210 rows: 206 clustered, 1 single and
3 too few. The 3 too-few rows are mobile-development skills.

| Scope | Clustered | Mean silhouette | Range | Mean k |
|---|---|---|---|---|
| All pathways | 29 | 0.151 | 0.086–0.311 | 2.7 |
| Cybersecurity | 30 | 0.163 | 0.113–0.291 | 2.4 |
| Data and AI | 30 | 0.157 | 0.099–0.420 | 2.7 |
| Infrastructure | 30 | 0.172 | 0.089–0.252 | 2.6 |
| Mobile development | 27 | 0.195 | 0.131–0.349 | 3.1 |
| Quality assurance | 30 | 0.190 | 0.101–0.313 | 2.7 |
| Software engineering | 30 | 0.162 | 0.099–0.340 | 2.7 |

Silhouettes between 0.1 and 0.2 mean the groups overlap. These are tendencies in wording, not
separate categories. The panel says so: "labels are frequent distinctive words, not categories
checked by a person."

Examples from the pooled view:

- **GCP:** "AWS · Azure" (multi-cloud wording, 75%) and "data · BigQuery" (25%).
- **Docker:** "Kubernetes · containerization" and "CI · CD".
- **Java:** "Spring · backend" and "Python · programming".
- **Terraform** has five groups:
  - "AWS · CloudFormation"
  - "code · infrastructure"
  - "Kubernetes · Docker"
  - "Ansible · automation"
  - "span · module", a small group of 8% made of short list items. This label is not
    meaningful.

## Limits

- Groups depend on wording, so two employers that describe the same work differently can land
  in different groups.
- The labels have not been checked by a person. A coherence check on a sample of groups is
  still to do.
- Only the 30 skills with the highest pooled share in each pathway are clustered.
