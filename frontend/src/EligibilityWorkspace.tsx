import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { WorkspaceEmpty, WorkspaceLoading, WorkspaceNotice } from "./components/WorkspaceFeedback";
import { readApi, useApiFetch } from "./authApi";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import { ReviewProgress } from "./components/ReviewProgress";

type Status = { sample_id: string | null; total: number; labelled: number; pending: number };
type Label = { technical_role: boolean; note: string };
type Item = {
  posting_key: string;
  title: string;
  description_text: string;
  posted_at: string;
  source_row_sha256: string;
  label: Label | null;
};

export default function EligibilityWorkspace({ apiBaseUrl }: { apiBaseUrl: string }) {
  const apiFetch = useApiFetch();
  const endpoint = `${apiBaseUrl}/eligibility-review`;
  const [status, setStatus] = useState<Status | null>(null);
  const [item, setItem] = useState<Item | null>(null);
  const [labelled, setLabelled] = useState<Item[]>([]);
  const [decision, setDecision] = useState<boolean | null>(null);
  const [note, setNote] = useState("");
  const [manifestFile, setManifestFile] = useState<File | null>(null);
  const [sampleFile, setSampleFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const dirty = item !== null && (decision !== (item.label?.technical_role ?? null) || note !== (item.label?.note ?? ""));
  const confirmReview = useReviewConfirmation();
  useDraftProtection(dirty);

  const showItem = (next: Item | null) => {
    setItem(next);
    setDecision(next?.label?.technical_role ?? null);
    setNote(next?.label?.note ?? "");
  };
  const refresh = useCallback(async () => {
    const current = await readApi<Status>(apiFetch, `${endpoint}/status`);
    setStatus(current);
    if (current.sample_id) {
      const [next, reviewed] = await Promise.all([
        readApi<Item | null>(apiFetch, `${endpoint}/next`),
        readApi<Item[]>(apiFetch, `${endpoint}/labelled`),
      ]);
      setLabelled(reviewed);
      showItem(next);
    } else {
      setLabelled([]);
      showItem(null);
    }
  }, [apiFetch, endpoint]);

  useEffect(() => {
    let active = true;
    void refresh().catch((cause: Error) => {
      if (active) setError(cause.message);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [refresh]);

  async function importSample() {
    if (!manifestFile || !sampleFile) return;
    setBusy(true);
    setError("");
    try {
      const manifest = JSON.parse(await manifestFile.text()) as Record<string, unknown>;
      const sample_text = await sampleFile.text();
      await readApi<Status>(apiFetch, `${endpoint}/sample`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manifest, sample_text }),
      });
      await refresh();
      setNotice("Frozen sample imported. Predictions remain hidden during review.");
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!item || decision === null) return;
    setBusy(true);
    setError("");
    try {
      await readApi<Item>(apiFetch,
        `${endpoint}/items/${item.posting_key}/label${item.label ? "?replace=true" : ""}`,
        { method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source_row_sha256: item.source_row_sha256,
            technical_role: decision, note }) },
      );
      await refresh();
      setNotice("Decision saved. The next unreviewed posting is ready.");
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function openReviewed(key: string) {
    if (dirty && !await confirmReview("Discard unsaved changes to this decision?")) return;
    setError("");
    try {
      showItem(await readApi<Item>(apiFetch, `${endpoint}/items/${key}`));
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function downloadReviews() {
    setError("");
    try {
      const response = await apiFetch(`${endpoint}/export`);
      if (!response.ok) throw new Error(`Export failed (${response.status}).`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `eligibility-reviews-${status?.sample_id ?? "sample"}.jsonl`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <section className="review eligibility-review" aria-labelledby="eligibility-heading">
      <header className="review__header">
        <div>
          <Badge variant="secondary">Global corpus · blind audit</Badge>
          <h1 id="eligibility-heading">Role eligibility review</h1>
          <p>Judge whether each posting is a technology job using only its source title and description. Rule and model predictions are hidden until evaluation.</p>
        </div>
        {status?.sample_id && <ReviewProgress done={status.labelled} total={status.total} label="reviewed" />}
      </header>
      {error && <WorkspaceNotice error>{error}</WorkspaceNotice>}
      {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
      {loading ? <WorkspaceLoading>Loading eligibility sample…</WorkspaceLoading> : !status?.sample_id ? (
        <div className="eligibility-review__import">
          <WorkspaceEmpty title="Import a frozen review sample">Download manifest.json and sample.jsonl from the private Drive evaluation folder, then select both files below. The files stay in your ignored local data directory.</WorkspaceEmpty>
          <FieldGroup>
            <Field><FieldLabel htmlFor="eligibility-manifest">Manifest</FieldLabel><Input id="eligibility-manifest" type="file" accept=".json,application/json" onChange={(event) => setManifestFile(event.target.files?.[0] ?? null)} /></Field>
            <Field><FieldLabel htmlFor="eligibility-sample">Sample rows</FieldLabel><Input id="eligibility-sample" type="file" accept=".jsonl,.txt" onChange={(event) => setSampleFile(event.target.files?.[0] ?? null)} /></Field>
            <Button disabled={!manifestFile || !sampleFile || busy} onClick={() => void importSample()}>{busy ? "Importing…" : "Import sample"}</Button>
          </FieldGroup>
        </div>
      ) : (
        <div className="eligibility-review__grid">
          <article className="source-card eligibility-review__source">
            <div className="source-card__header"><div><Badge variant="outline">Source evidence</Badge><h2>{item?.title ?? "Review complete"}</h2><p>{item?.posted_at?.slice(0, 10) ?? "All sample rows labelled"}</p></div></div>
            {item ? <div className="eligibility-review__description">{item.description_text}</div> : <WorkspaceEmpty title="No pending postings">All rows have a decision. You can revisit a saved label or export the completed review.</WorkspaceEmpty>}
          </article>
          <aside className="label-card eligibility-review__decision">
            <div className="label-card__header"><div><h2>Independent decision</h2><p>Do not infer a tech role merely because a non-technical job mentions software.</p></div></div>
            {item && <div className="eligibility-review__form">
              <FieldSet disabled={busy}>
                <FieldLegend>Is this a technology role?</FieldLegend>
                <div className="eligibility-review__choices">
                  <label><input type="radio" name="technical-role" checked={decision === true} onChange={() => setDecision(true)} /> Yes, technical role</label>
                  <label><input type="radio" name="technical-role" checked={decision === false} onChange={() => setDecision(false)} /> No, not a technical role</label>
                </div>
              </FieldSet>
              <Field><FieldLabel htmlFor="eligibility-note">Evidence note (optional)</FieldLabel><Input id="eligibility-note" value={note} maxLength={1000} onChange={(event) => setNote(event.target.value)} placeholder="Why this decision?" /></Field>
              <Button disabled={decision === null || busy || !dirty} onClick={() => void save()}>{busy ? "Saving…" : item.label ? "Save revision" : "Save and continue"}</Button>
              <small>Source key: {item.posting_key.slice(0, 12)}…</small>
            </div>}
            <div className="eligibility-review__history">
              <h3>Reviewed postings</h3>
              {labelled.length === 0 ? <p>Saved decisions appear here.</p> : <div className="eligibility-review__history-list">{labelled.map((row) => <Button key={row.posting_key} variant="ghost" onClick={() => void openReviewed(row.posting_key)}>{row.title}</Button>)}</div>}
              {status.pending === 0 && <Button variant="outline" onClick={() => void downloadReviews()}>Export review labels</Button>}
            </div>
          </aside>
        </div>
      )}
    </section>
  );
}
