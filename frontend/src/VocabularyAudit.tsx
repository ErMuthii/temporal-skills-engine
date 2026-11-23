import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { readApi, useApiFetch } from "./authApi";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import { KIND_SINGULAR, SKILL_KINDS, type SkillKind } from "./skillKinds";
import { WorkspaceLoading, WorkspaceNotice } from "./components/WorkspaceFeedback";

type Decision = "approve_new" | "merge_alias" | "reject";
type Stratum = "left_for_review" | "auto_accepted" | "auto_rejected";
type DecisionView = {
  decision: Decision;
  target_skill_id: string | null;
  approved_name: string | null;
  kind: SkillKind | null;
  category: string | null;
  note: string;
  reviewer_user_id: string;
  reviewed_at: string;
};
type AuditItem = {
  candidate_id: string;
  stratum: Stratum;
  example: string;
  variants: string[];
  unique_postings: number;
  evidence: Array<{ excerpt: string; surface: string; posting_key: string }>;
  candidate_sha256: string;
  wikidata: null | {
    qid: string | null;
    label: string | null;
    description: string | null;
    kind_hint: string | null;
    same_entity_as: string | null;
    denied: boolean;
  };
  automatic: DecisionView | null;
  audit: DecisionView | null;
};
type StratumOutcome = {
  sampled: number;
  reviewed: number;
  confirmed: number;
  overridden: number;
  precision: number | null;
  precision_wilson_95: [number, number] | null;
};
type Audit = {
  cycle_id: string;
  items: AuditItem[];
  outcomes: {
    auto_accepted: StratumOutcome;
    auto_rejected: StratumOutcome;
    left_for_review: { items: number; decided_by_a_person: number };
  };
  skill_targets: Array<{ id: string; name: string }>;
};
type Cycle = {
  cycle_id: string;
  base_taxonomy_version: string;
  stages: Record<string, { at: string }>;
  audit: null | { auto_accepted: number; auto_rejected: number; left_for_review: number };
};

const STRATUM_LABELS: Record<Stratum, string> = {
  left_for_review: "Left for a person",
  auto_accepted: "Accepted automatically",
  auto_rejected: "Rejected automatically",
};
const DECISION_LABELS: Record<Decision, string> = {
  approve_new: "New skill",
  merge_alias: "Alias of existing skill",
  reject: "Reject",
};

function describe(view: DecisionView, targets: Map<string, string>) {
  if (view.decision === "approve_new")
    return `New skill: ${view.approved_name}${view.kind ? ` (${view.kind})` : ""}`;
  if (view.decision === "merge_alias")
    return `Alias of ${targets.get(view.target_skill_id ?? "") ?? view.target_skill_id}`;
  return "Reject";
}

function percent(value: number) {
  return `${Math.round(value * 100)}%`;
}

function Outcome({ label, outcome }: { label: string; outcome: StratumOutcome }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        {outcome.reviewed} of {outcome.sampled} audited
        {outcome.precision !== null && outcome.precision_wilson_95 && (
          <>
            {" · "}
            {percent(outcome.precision)} confirmed (95% interval{" "}
            {percent(outcome.precision_wilson_95[0])}–{percent(outcome.precision_wilson_95[1])})
          </>
        )}
      </dd>
    </div>
  );
}

function status(item: AuditItem) {
  if (!item.audit) return "to audit";
  if (!item.automatic) return "decided";
  const same =
    item.audit.decision === item.automatic.decision &&
    item.audit.target_skill_id === item.automatic.target_skill_id &&
    item.audit.approved_name === item.automatic.approved_name;
  return same ? "confirmed" : "changed";
}

/**
 * Audit of an automated vocabulary cycle: every candidate Groq left for a person, plus a fixed
 * sample of its automatic decisions. Confirming or changing appends a decision; the promoted
 * vocabulary changes only when it is promoted again.
 */
export default function VocabularyAudit({ apiBaseUrl }: { apiBaseUrl: string }) {
  const apiFetch = useApiFetch();
  const [cycles, setCycles] = useState<Cycle[] | null>(null);
  const [cycleId, setCycleId] = useState<string | null>(null);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [stratum, setStratum] = useState<Stratum | "all">("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<SkillKind | "">("");
  const [category, setCategory] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const visible = audit?.items.filter((item) => stratum === "all" || item.stratum === stratum) ?? [];
  const selected = audit?.items.find((item) => item.candidate_id === selectedId) ?? null;
  const targets = new Map(audit?.skill_targets.map((skill) => [skill.id, skill.name]) ?? []);
  const dirty = decision !== null || note.trim() !== "";
  const confirmReview = useReviewConfirmation();
  useDraftProtection(dirty);

  useEffect(() => {
    let active = true;
    readApi<{ items: Cycle[] }>(apiFetch, `${apiBaseUrl}/vocabulary/cycles`)
      .then((body) => {
        if (!active) return;
        setCycles(body.items);
        setCycleId(body.items.find((cycle) => cycle.audit)?.cycle_id ?? null);
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, apiBaseUrl]);

  const load = useCallback(async () => {
    if (!cycleId) return;
    const body = await readApi<Audit>(apiFetch, `${apiBaseUrl}/vocabulary/cycles/${cycleId}/audit`);
    setAudit(body);
    setSelectedId((current) =>
      body.items.some((item) => item.candidate_id === current)
        ? current
        : (body.items.find((item) => !item.audit) ?? body.items[0])?.candidate_id ?? null,
    );
  }, [apiFetch, apiBaseUrl, cycleId]);

  useEffect(() => {
    void load().catch((cause: Error) => setError(cause.message));
  }, [load]);

  useLayoutEffect(() => {
    setDecision(null);
    setTarget("");
    setName("");
    setKind("");
    setCategory("");
    setNote("");
  }, [selectedId]);

  async function choose(candidateId: string) {
    if (dirty && !await confirmReview("Discard the unsaved audit?")) return;
    setSelectedId(candidateId);
    setError("");
    setNotice("");
  }

  async function submit(body: Record<string, unknown>) {
    if (!selected || !cycleId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await readApi(
        apiFetch,
        `${apiBaseUrl}/vocabulary/cycles/${cycleId}/audit/${encodeURIComponent(selected.candidate_id)}`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
      );
      setDecision(null);
      setNote("");
      setNotice(
        `Audit saved for ${selected.example}. It applies the next time this cycle is promoted.`,
      );
      try {
        await load();
      } catch {
        setError("Audit saved, but the list could not refresh. Do not resubmit it; refresh the page later.");
      }
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function saveChange() {
    if (!selected || !decision) return;
    void submit({
      verdict: "change",
      decision: {
        candidate_sha256: selected.candidate_sha256,
        decision,
        target_skill_id: decision === "merge_alias" ? target : null,
        approved_name: decision === "approve_new" && name.trim() ? name.trim() : null,
        note: note.trim(),
      },
      kind: decision === "approve_new" && kind ? kind : null,
      category: decision === "approve_new" && category.trim() ? category.trim() : null,
    });
  }

  const needsKind =
    decision === "approve_new" && !selected?.automatic?.kind && (!kind || category.trim().length < 2);
  const canChange =
    decision !== null &&
    note.trim().length >= 3 &&
    !(decision === "merge_alias" && !target) &&
    !needsKind &&
    !busy;

  return (
    <section className="review vocabulary-review" aria-labelledby="vocabulary-audit-heading">
      <header className="review__header">
        <div>
          <h1 id="vocabulary-audit-heading">Vocabulary audit</h1>
          <p>
            Check what the automated cycle decided. Every candidate it left for a person is here,
            with a fixed sample of its automatic decisions. Confirm or change each one; the
            figures students see change only after promotion and a full-corpus rerun.
          </p>
        </div>
        {audit && <Badge variant="secondary">Cycle {audit.cycle_id.slice(0, 8)}</Badge>}
      </header>
      {error && <WorkspaceNotice error>{error}</WorkspaceNotice>}
      {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
      {cycles === null && !error && <WorkspaceLoading>Loading vocabulary cycles…</WorkspaceLoading>}
      {cycles !== null && !cycles.some((cycle) => cycle.audit) && (
        <WorkspaceNotice>
          No vocabulary cycle has an audit sample yet. A cycle writes one after its Groq
          decisions are recorded (make vocab-cycle with SEND=1 and WRITE=1).
        </WorkspaceNotice>
      )}
      {cycles && cycles.filter((cycle) => cycle.audit).length > 1 && (
        <div className="vocabulary-review__filters">
          <label>
            Cycle
            <select
              value={cycleId ?? ""}
              disabled={dirty}
              onChange={(event) => setCycleId(event.target.value)}
            >
              {cycles.filter((cycle) => cycle.audit).map((cycle) => (
                <option key={cycle.cycle_id} value={cycle.cycle_id}>
                  {cycle.cycle_id.slice(0, 8)} · on {cycle.base_taxonomy_version}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {cycleId && !audit && !error && <WorkspaceLoading>Loading the audit sample…</WorkspaceLoading>}
      {audit && (
        <>
          <dl className="vocabulary-audit__outcomes">
            <Outcome label="Accepted automatically" outcome={audit.outcomes.auto_accepted} />
            <Outcome label="Rejected automatically" outcome={audit.outcomes.auto_rejected} />
            <div>
              <dt>Left for a person</dt>
              <dd>
                {audit.outcomes.left_for_review.decided_by_a_person} of{" "}
                {audit.outcomes.left_for_review.items} decided
              </dd>
            </div>
          </dl>
          <div className="vocabulary-review__filters">
            <label>
              Show
              <select
                value={stratum}
                disabled={dirty}
                onChange={(event) => setStratum(event.target.value as Stratum | "all")}
              >
                <option value="all">All sampled candidates</option>
                {(Object.keys(STRATUM_LABELS) as Stratum[]).map((value) => (
                  <option key={value} value={value}>
                    {STRATUM_LABELS[value]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="vocabulary-review__grid">
            <aside className="vocabulary-review__queue" aria-label="Audit sample">
              <div className="vocabulary-review__queue-head">
                <strong>{visible.length} candidates</strong>
                <span>Postings</span>
              </div>
              {visible.length === 0 && <p>Nothing in this group.</p>}
              {visible.map((item) => (
                <button
                  key={item.candidate_id}
                  type="button"
                  className="vocabulary-review__candidate"
                  data-active={item.candidate_id === selectedId}
                  aria-pressed={item.candidate_id === selectedId}
                  onClick={() => choose(item.candidate_id)}
                >
                  <span>
                    {item.example}
                    <small> · {status(item)}</small>
                  </span>
                  <strong>{item.unique_postings.toLocaleString()}</strong>
                </button>
              ))}
            </aside>
            {selected && (
              <article
                className="vocabulary-review__detail"
                aria-labelledby="vocabulary-audit-selected"
              >
                <div className="vocabulary-review__identity">
                  <div>
                    <h2 id="vocabulary-audit-selected">{selected.example}</h2>
                    <p>
                      {selected.unique_postings.toLocaleString()} postings
                      {selected.variants.length > 0 && ` · also written ${selected.variants.join(", ")}`}
                    </p>
                  </div>
                  <Badge variant="secondary">{STRATUM_LABELS[selected.stratum]}</Badge>
                </div>
                {selected.automatic && (
                  <div className="vocabulary-review__caution" role="note">
                    <strong>Automatic decision: {describe(selected.automatic, targets)}</strong>
                    <p>{selected.automatic.note}</p>
                  </div>
                )}
                {selected.wikidata && (
                  <p className="vocabulary-audit__wikidata">
                    Wikidata {selected.wikidata.qid}: {selected.wikidata.label}
                    {selected.wikidata.description && ` — ${selected.wikidata.description}`}
                    {selected.wikidata.kind_hint && ` · suggests ${selected.wikidata.kind_hint}`}
                    {selected.wikidata.same_entity_as &&
                      ` · same item as ${targets.get(selected.wikidata.same_entity_as) ?? selected.wikidata.same_entity_as}`}
                    {selected.wikidata.denied && " · a person, company or work, not a skill"}
                  </p>
                )}
                {selected.audit && (
                  <p className="vocabulary-audit__done">
                    Audited ({status(selected)}): {describe(selected.audit, targets)} —{" "}
                    {selected.audit.note.replace(/^audit:\s*/, "")}
                  </p>
                )}
                <h3>Source context</h3>
                <ul className="vocabulary-review__evidence">
                  {selected.evidence.map((row) => (
                    <li key={row.posting_key}>
                      <p>
                        <span aria-hidden="true">…</span>
                        {row.excerpt}
                        <span aria-hidden="true">…</span>
                      </p>
                    </li>
                  ))}
                </ul>
                {selected.automatic && status(selected) !== "confirmed" && (
                  <div className="vocabulary-review__actions">
                    <Button
                      disabled={busy || dirty}
                      onClick={() => void submit({ verdict: "confirm" })}
                    >
                      {busy ? "Saving…" : "Confirm automatic decision"}
                    </Button>
                  </div>
                )}
                <fieldset className="vocabulary-review__decision">
                  <legend>{selected.automatic ? "Or change it" : "Decision"}</legend>
                  <div className="vocabulary-review__choices">
                    {(Object.keys(DECISION_LABELS) as Decision[]).map((value) => (
                      <label key={value}>
                        <input
                          type="radio"
                          name="audit-decision"
                          checked={decision === value}
                          onChange={() => setDecision(value)}
                        />
                        {DECISION_LABELS[value]}
                      </label>
                    ))}
                  </div>
                  {decision === "approve_new" && (
                    <>
                      <label>
                        Canonical name
                        <Input
                          value={name}
                          onChange={(event) => setName(event.target.value)}
                          placeholder={selected.example}
                        />
                      </label>
                      <label>
                        Kind
                        <select
                          value={kind}
                          onChange={(event) => setKind(event.target.value as SkillKind | "")}
                        >
                          <option value="">
                            {selected.automatic?.kind
                              ? `Keep ${selected.automatic.kind}`
                              : "Select a kind"}
                          </option>
                          {SKILL_KINDS.map((value) => (
                            <option key={value} value={value}>
                              {KIND_SINGULAR[value]}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Category
                        <Input
                          value={category}
                          onChange={(event) => setCategory(event.target.value)}
                          placeholder={selected.automatic?.category ?? "e.g. Data and AI"}
                        />
                      </label>
                    </>
                  )}
                  {decision === "merge_alias" && (
                    <label>
                      Merge into
                      <select value={target} onChange={(event) => setTarget(event.target.value)}>
                        <option value="">Select a skill</option>
                        {audit.skill_targets.map((skill) => (
                          <option key={skill.id} value={skill.id}>
                            {skill.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <label>
                    Reason
                    <textarea
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      maxLength={480}
                      rows={3}
                      placeholder="What in the excerpts settles it?"
                    />
                  </label>
                  <div className="vocabulary-review__actions">
                    <Button disabled={!canChange} onClick={saveChange}>
                      {busy ? "Saving…" : selected.automatic ? "Save change" : "Save decision"}
                    </Button>
                    {dirty && (
                      <Button
                        variant="ghost"
                        disabled={busy}
                        onClick={() => {
                          setDecision(null);
                          setNote("");
                        }}
                      >
                        Discard draft
                      </Button>
                    )}
                  </div>
                </fieldset>
              </article>
            )}
          </div>
        </>
      )}
    </section>
  );
}
