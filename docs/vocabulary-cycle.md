# Automated vocabulary cycle

One command finds skills, tools and other technical terms that the vocabulary does not track
yet. It decides on the clear cases automatically and puts the rest in front of a person. A
sample of the automatic decisions is audited, so their precision can be reported. The cycle
builds on the open-vocabulary pipeline (harvest, discover, triage, record, promote) and adds
four things:

- the fine-tuned extractor as the proposer;
- Wikidata as a second opinion;
- an audit sample with a precision figure;
- resumable stages.

## Stages (`vocabulary-cycle/v1`)

Each stage writes into `data/processed/vocabulary_cycles/<cycle_id>/` and is skipped on a
rerun. A cycle survives an interruption or Groq's daily token cap.

| Stage | What happens | Runs |
|---|---|---|
| harvest | The fine-tuned GLiNER (`models/artifacts/extractor-v1/.../final`) proposes "technical skill" spans in 2,000 sampled postings, read in windows of 120 words. Evaluation samples are excluded. | always |
| discover | Untracked spans are grouped and counted over the whole corpus, against the cycle's base vocabulary. Candidate IDs already held by earlier discovery runs are excluded, so the new run can be promoted together with them. | always |
| hints | Wikidata is queried for the shortlisted candidates' names only. The hints give the item, its description, the kind its type suggests, whether it is already a vocabulary skill (`same_entity_as`), and whether every match is a person, company, work or name (`denied`). | always |
| triage | Groq (`openai/gpt-oss-120b`) decides new, alias or reject for each candidate, using its excerpts, the closest existing skills and the Wikidata hint. | `SEND=1` |
| record | Confident decisions are stored as provisional, with reviewer `groq-auto:<model>`. | `WRITE=1` |
| audit | A sample for a person: every candidate left for review, plus a hash-ordered `max(30, 20%)` of the automatic accepts and 20 automatic rejects. | after triage |
| promote | A new vocabulary version is built from every recorded decision across the earlier discovery roots and this cycle. | `WRITE=1` |

The cycle ID hashes:

- the corpus;
- the base vocabulary file;
- the model weights;
- the sample count and seed;
- the earlier candidate IDs;
- the excluded evaluation samples.

## When a decision goes to a person

Groq's decision is recorded automatically only when all of these hold:

- the confidence is high, or medium for a named product (language, framework, tool or
  certification);
- an alias target exists, and the alias is not an ordinary English word;
- a new name does not collide with a tracked name;
- for a new skill, Wikidata does not disagree. A disagreement is any of these:
  - the matched item is already a vocabulary skill (`wikidata_same_entity`);
  - every match is a person, company or creative work (`wikidata_denied_type`);
  - the item's type suggests a different product kind (`wikidata_kind_conflict`).

Everything else is left for a person and appears in the audit queue.

## Commands

```sh
# Offline stages only: harvest, discover and Wikidata hints. No Groq calls, nothing recorded.
make vocab-cycle BASE=data/processed/vocabulary_versions/<id>/taxonomy.json \
  BASE_LINKS=data/processed/wikidata/links/<link-set>

# Triage with Groq (uses the free-tier quota; resumes the next day if capped).
make vocab-cycle BASE=... BASE_LINKS=... SEND=1

# Record the decisions, write the audit sample and promote a provisional vocabulary.
make vocab-cycle BASE=... BASE_LINKS=... SEND=1 WRITE=1

# Precision of the automatic decisions from the audit verdicts so far.
make vocab-audit-report CYCLE=data/processed/vocabulary_cycles/<cycle-id>
```

For the next cycle, add this cycle's `discovery` folder to `PRIOR_CYCLES`. Only promoted cycles
are accepted there.

## The audit page

**Global corpus → Vocabulary audit** (administrators only) lists the sample. Each candidate
shows its excerpts, the Wikidata hint and the automatic decision. **Confirm** repeats the
automatic decision under the administrator's ID. **Change** records a different decision; a new
skill then needs a kind and a category. Both append a row noted `audit:`, and the latest row
wins when the vocabulary is promoted again.

The page reports, for each stratum, how many sampled decisions a person confirmed, with a 95%
Wilson interval. This is the precision of the automatic decisions. Report it alongside any
vocabulary built from a cycle.

## What changes for students

Nothing changes until the following steps have happened:

1. a promoted vocabulary is registered (`make vocab-register`);
2. a full-corpus extraction runs with it;
3. the result is switched to the production batch.

These steps stay with the project owner and should run once, after the audit.
