import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { readApi, useApiFetch } from "./authApi";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import { WorkspaceLoading, WorkspaceNotice } from "./components/WorkspaceFeedback";

type Decision = "approve_new" | "merge_alias" | "reject";
type Evidence = {
  excerpt: string;
  surface: string;
  title: string;
  role_family: string;
  posted_at: string;
};
type Candidate = {
  candidate_id: string;
  candidate_sha256: string;
  example: string;
  unique_postings: number;
  hot_technology: boolean;
  in_demand_for_any_occupation: boolean;
  elements: Array<{ id: string; name: string }>;
  evidence: Evidence[];
  review: null | {
    decision: Decision;
    target_skill_id: string | null;
    approved_name: string | null;
    note: string;
    reviewed_at: string;
  };
  suggestion: null | {
    decision: Decision | "uncertain";
    target_skill_id: string | null;
    canonical_name: string | null;
    confidence: "high" | "medium" | "low";
    reason: string;
    plan_id: string;
    label?: string | null;
    version?: string;
  };
};
type BulkPreview = {
  preview_id: string;
  min_postings: number;
  limit: number;
  total: number;
  approve_new: number;
  merge_alias: number;
  reject: number;
  items: Array<{ candidate_id: string; example: string; decision: Decision; label: string }>;
};
type Queue = {
  discovery_id: string;
  scanned_postings: number;
  excluded_test_postings: number;
  total: number;
  offset: number;
  items: Candidate[];
  active_skill_targets: Array<{ id: string; name: string }>;
};
const pageSize = 30;

function Excerpt({ evidence }: { evidence: Evidence }) {
  const position = evidence.excerpt.toLowerCase().indexOf(evidence.surface.toLowerCase());
  return (
    <li>
      <div className="vocabulary-review__evidence-meta">
        <strong>{evidence.title}</strong>
        <span>{evidence.role_family.replaceAll("_", " ")} · {evidence.posted_at.slice(0, 10)}</span>
      </div>
      <p>
        <span aria-hidden="true">…</span>
        {position < 0 ? evidence.excerpt : <>
          {evidence.excerpt.slice(0, position)}
          <mark>{evidence.excerpt.slice(position, position + evidence.surface.length)}</mark>
          {evidence.excerpt.slice(position + evidence.surface.length)}
        </>}
        <span aria-hidden="true">…</span>
      </p>
    </li>
  );
}

export default function VocabularyReview({ apiBaseUrl }: { apiBaseUrl: string }) {
  const apiFetch = useApiFetch();
  const detailRef = useRef<HTMLElement>(null);
  const requestSequence = useRef(0);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [status, setStatus] = useState<"pending" | "reviewed" | "all">("pending");
  const [search, setSearch] = useState("");
  const [minPostings, setMinPostings] = useState(100);
  const [offset, setOffset] = useState(0);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [draftCandidateId, setDraftCandidateId] = useState<string | null>(null);
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [bulkPreview, setBulkPreview] = useState<BulkPreview | null>(null);
  const selected = queue?.items.find((item) => item.candidate_id === selectedId) ?? null;
  const dirty = Boolean(selected && draftCandidateId === selected.candidate_id &&
    (decision !== (selected.review?.decision ?? null) ||
    note !== (selected.review?.note ?? "") ||
    target !== (selected.review?.target_skill_id ?? "") ||
    name !== (selected.review?.approved_name ?? "")));
  const confirmReview = useReviewConfirmation();
  useDraftProtection(dirty);

  const load = useCallback(async () => {
    const requestId = ++requestSequence.current;
    const parameters = new URLSearchParams({
      status, offset: String(offset), limit: String(pageSize),
      min_postings: String(minPostings),
    });
    if (search.trim()) parameters.set("query", search.trim());
    const result = await readApi<Queue>(apiFetch, `${apiBaseUrl}/vocabulary/candidates?${parameters}`);
    if (requestId !== requestSequence.current) return;
    setQueue(result);
    setError("");
    setSelectedId((current) => result.items.some((item) => item.candidate_id === current)
      ? current : result.items[0]?.candidate_id ?? null);
  }, [apiFetch, apiBaseUrl, status, offset, minPostings, search]);

  useEffect(() => {
    let active = true;
    void load().catch((cause: Error) => {
      if (active) setError(cause.message);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; requestSequence.current += 1; };
  }, [load]);

  useLayoutEffect(() => {
    setDraftCandidateId(selected?.candidate_id ?? null);
    setDecision(selected?.review?.decision ?? null);
    setTarget(selected?.review?.target_skill_id ?? "");
    setName(selected?.review?.approved_name ?? "");
    setNote(selected?.review?.note ?? "");
  }, [selected]);

  async function choose(candidateId: string) {
    if (dirty && !await confirmReview("Discard the unsaved decision?")) return;
    setSelectedId(candidateId);
    setError("");
    setNotice("");
    if (window.matchMedia?.("(max-width: 900px)").matches) {
      window.requestAnimationFrame(() => {
        detailRef.current?.focus({ preventScroll: true });
        detailRef.current?.scrollIntoView({
          behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
            ? "instant" : "smooth",
          block: "start",
        });
      });
    }
  }

  function discardDraft() {
    setDecision(selected?.review?.decision ?? null);
    setTarget(selected?.review?.target_skill_id ?? "");
    setName(selected?.review?.approved_name ?? "");
    setNote(selected?.review?.note ?? "");
  }

  function useSuggestion() {
    const suggestion = selected?.suggestion;
    if (!suggestion || suggestion.decision === "uncertain") return;
    setDecision(suggestion.decision);
    setTarget(suggestion.target_skill_id ?? "");
    setName(suggestion.canonical_name ?? "");
    setNote(`Groq proposal: ${suggestion.reason}`.slice(0, 500));
    setNotice("Suggestion copied into the form. Check the excerpts and edit before saving; it has not been approved.");
  }

  async function save() {
    if (!selected || !decision || note.trim().length < 3) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await readApi<Candidate>(apiFetch,
        `${apiBaseUrl}/vocabulary/candidates/${encodeURIComponent(selected.candidate_id)}/decisions`,
        { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            candidate_sha256: selected.candidate_sha256,
            decision,
            target_skill_id: decision === "merge_alias" ? target : null,
            approved_name: decision === "approve_new" && name.trim() ? name.trim() : null,
            note: note.trim(),
          }) },
      );
      setQueue((current) => current ? {
        ...current,
        items: current.items.map((item) => item.candidate_id === saved.candidate_id
          ? saved : item),
      } : current);
      setBulkPreview(null);
      setNotice(`Decision saved for ${selected.example}. The live taxonomy has not changed.`);
      try {
        await load();
      } catch {
        setError("Decision saved, but the list could not refresh. Do not resubmit it; refresh the page when the connection returns.");
      }
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function previewBulk() {
    setBusy(true);
    setError("");
    setBulkPreview(null);
    try {
      const result = await readApi<BulkPreview>(apiFetch,
        `${apiBaseUrl}/vocabulary/bulk-preview?min_postings=${minPostings}&limit=200`);
      setBulkPreview(result);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function applyBulk() {
    if (!bulkPreview?.total || busy) return;
    if (!await confirmReview(`Save ${bulkPreview.total} Groq name-only decisions in bulk? ` +
      `${bulkPreview.approve_new} will be marked for later skill promotion and ` +
      `${bulkPreview.merge_alias} merged as aliases; ${bulkPreview.reject} marked rejected. ` +
      `Live trends will not change. ` +
      "The model has not verified job context. This action is audited; mistaken decisions " +
      "must be revised later.", "Save bulk decisions")) return;
    setBusy(true);
    setError("");
    try {
      const result = await readApi<{ saved: number }>(apiFetch,
        `${apiBaseUrl}/vocabulary/bulk-decisions`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ preview_id: bulkPreview.preview_id,
            min_postings: bulkPreview.min_postings, limit: bulkPreview.limit, confirm: true }),
        });
      setBulkPreview(null);
      setNotice(`${result.saved} model-assisted decisions saved. The live taxonomy has not changed.`);
      try { await load(); } catch {
        setError("Bulk decisions were saved, but the list could not refresh. Do not resubmit; refresh the page later.");
      }
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="review vocabulary-review" aria-labelledby="vocabulary-heading">
      <header className="review__header">
        <div>
          <h1 id="vocabulary-heading">Skill candidate review</h1>
          <p>Ranked literal matches from pinned O*NET 31.0. Inspect context before approving, merging, or rejecting. Decisions are audited; no trend changes until a separate full-corpus rerun.</p>
        </div>
        {queue && <Badge variant="secondary">{queue.scanned_postings.toLocaleString()} discovery postings · {queue.excluded_test_postings} test postings excluded</Badge>}
      </header>
      {error && <WorkspaceNotice error>{error}</WorkspaceNotice>}
      {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
      <div className="vocabulary-review__caution">
        <p>Groq name-only labels can speed up vocabulary selection, but they cannot tell whether a term in a posting is a requirement or footer text. Bulk review uses only high-confidence name-only proposals and skips uncertain, ambiguous, and known misleading terms.</p>
        <Button variant="secondary" disabled={busy || dirty} onClick={() => void previewBulk()}>{busy ? "Working…" : "Preview bulk decisions"}</Button>
        {bulkPreview && <div role="region" aria-label="Bulk decision preview">
          <p>{bulkPreview.total} pending suggestions at the {bulkPreview.min_postings}+ posting threshold: {bulkPreview.approve_new} proposed skills, {bulkPreview.merge_alias} aliases, {bulkPreview.reject} proposed rejections. This is a model-assisted approval, not independent job-context validation.</p>
          {bulkPreview.total > 0 && <>
            <details><summary>Inspect names in this batch</summary>
              <ol className="vocabulary-review__bulk-list">{bulkPreview.items.map((item) => <li key={item.candidate_id}>{item.example} — {item.decision === "approve_new" ? "add skill" : item.decision === "merge_alias" ? "merge alias" : "reject"} ({item.label.replaceAll("_", " ")})</li>)}</ol>
            </details>
            <Button disabled={busy || dirty} onClick={() => void applyBulk()}>Confirm bulk decisions</Button>
          </>}
        </div>}
      </div>
      <div className="vocabulary-review__filters">
        <label>Find candidate
          <Input value={search} disabled={dirty} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} placeholder="e.g. Gradle" />
        </label>
        <label>Status
          <select value={status} disabled={dirty} onChange={(event) => { setStatus(event.target.value as typeof status); setOffset(0); }}>
            <option value="pending">Needs review</option><option value="reviewed">Reviewed</option><option value="all">All</option>
          </select>
        </label>
        <label>Minimum postings
          <Input type="number" min={1} disabled={dirty} value={minPostings} onChange={(event) => { setMinPostings(Math.max(1, Number(event.target.value) || 1)); setOffset(0); setBulkPreview(null); }} />
        </label>
      </div>
      {loading && !queue ? <WorkspaceLoading>Loading candidate queue…</WorkspaceLoading> : queue && <>
        <div className="vocabulary-review__grid">
          <aside className="vocabulary-review__queue" aria-label="Candidate list">
            <div className="vocabulary-review__queue-head"><strong>{queue.total.toLocaleString()} candidates</strong><span>Unique postings</span></div>
            {queue.items.length === 0 && <p>No candidates match these filters.</p>}
            {queue.items.map((item) => <button key={item.candidate_id} type="button"
              className="vocabulary-review__candidate" data-active={item.candidate_id === selectedId}
              aria-pressed={item.candidate_id === selectedId}
              onClick={() => choose(item.candidate_id)}>
              <span>{item.example}{item.review && <small> · {item.review.decision.replaceAll("_", " ")}</small>}{!item.review && item.suggestion && <small> · AI proposal</small>}</span>
              <strong>{item.unique_postings.toLocaleString()}</strong>
            </button>)}
            <div className="vocabulary-review__pager">
              <Button variant="secondary" disabled={dirty || offset === 0} onClick={() => setOffset(Math.max(0, offset - pageSize))}>Previous</Button>
              <span>{queue.total ? `${offset + 1}–${Math.min(offset + pageSize, queue.total)}` : "0"} of {queue.total}</span>
              <Button variant="secondary" disabled={dirty || offset + pageSize >= queue.total} onClick={() => setOffset(offset + pageSize)}>Next</Button>
            </div>
          </aside>
          {selected && <article className="vocabulary-review__detail" ref={detailRef}
            tabIndex={-1} aria-labelledby="vocabulary-selected-heading">
            <div className="vocabulary-review__identity">
              <div><h2 id="vocabulary-selected-heading">{selected.example}</h2><p>{selected.unique_postings.toLocaleString()} postings matched · {selected.elements.map((element) => element.name).join(", ")}</p></div>
              <div>{selected.hot_technology && <Badge>O*NET hot</Badge>} {selected.in_demand_for_any_occupation && <Badge variant="secondary">In demand in O*NET</Badge>}</div>
            </div>
            <p className="vocabulary-review__caution">Frequency is a lead for review, not a verified count. Literal matches may be generic words, employer names, or unrelated meanings.</p>
            <h3>Source context</h3>
            <ul className="vocabulary-review__evidence">{selected.evidence.map((row, index) => <Excerpt key={`${row.title}-${index}`} evidence={row} />)}</ul>
            {selected.suggestion && <div className="vocabulary-review__caution" role="note">
              <strong>Groq {selected.suggestion.version?.includes("name-only") ? "name-only" : "context-assisted"} proposal · {selected.suggestion.confidence} confidence</strong>
              <p>{selected.suggestion.decision.replaceAll("_", " ")}{selected.suggestion.canonical_name && `: ${selected.suggestion.canonical_name}`} — {selected.suggestion.reason}</p>
              <p>Unverified model output. Inspect the excerpts; no taxonomy change occurs until you save a decision and run promotion.</p>
              {!selected.review && selected.suggestion.decision !== "uncertain" && <Button type="button" variant="secondary" onClick={useSuggestion}>Use as draft</Button>}
            </div>}
            <fieldset className="vocabulary-review__decision">
              <legend>Decision</legend>
              <div className="vocabulary-review__choices">
                {(["approve_new", "merge_alias", "reject"] as const).map((value) => <label key={value}>
                  <input type="radio" name="candidate-decision" checked={decision === value} onChange={() => setDecision(value)} />
                  {value === "approve_new" ? "New skill" : value === "merge_alias" ? "Alias of existing skill" : "Reject"}
                </label>)}
              </div>
              {decision === "approve_new" && <label>Canonical name
                <Input value={name} onChange={(event) => setName(event.target.value)} placeholder={selected.example} />
              </label>}
              {decision === "merge_alias" && <label>Merge into
                <select value={target} onChange={(event) => setTarget(event.target.value)}>
                  <option value="">Select a tracked skill</option>
                  {queue.active_skill_targets.map((skill) => <option key={skill.id} value={skill.id}>{skill.name}</option>)}
                </select>
              </label>}
              <label>Reason / context note
                <textarea value={note} onChange={(event) => setNote(event.target.value)} maxLength={500} rows={3} placeholder="Why is this a skill, alias, or false positive?" />
              </label>
              <div className="vocabulary-review__actions">
                <Button disabled={!decision || note.trim().length < 3 || (decision === "merge_alias" && !target) || busy} onClick={() => void save()}>{busy ? "Saving…" : selected.review ? "Save revised decision" : "Save decision"}</Button>
                {dirty && <Button variant="ghost" disabled={busy} onClick={discardDraft}>Discard draft</Button>}
              </div>
            </fieldset>
          </article>}
        </div>
      </>}
    </section>
  );
}
