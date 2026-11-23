import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { WorkspaceEmpty, WorkspaceLoading, WorkspaceNotice } from "./components/WorkspaceFeedback";
import { readApi, useApiFetch } from "./authApi";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import { ReviewProgress } from "./components/ReviewProgress";

type Mention = { start_char: number; end_char: number; skill_id: string | null };
type Label = { technical_role: boolean; gold_mentions: Mention[]; note: string; revision: number };
type Item = {
  posting_key: string; title: string; posted_at: string; description_text: string;
  source_text_sha256: string; label: Label | null;
};
type Status = { sample_id: string | null; total: number; labelled: number; pending: number };
type Skill = { id: string; name: string; aliases: string[] };
type Reviewed = { posting_key: string; title: string; technical_role: boolean; mention_count: number };
type Selection = { start_char: number; end_char: number; text: string };

function spanText(text: string, mention: Mention) {
  return Array.from(text).slice(mention.start_char, mention.end_char).join("");
}

function markedText(text: string, mentions: Mention[]) {
  const codepoints = Array.from(text);
  const ordered = [...mentions].sort((a, b) => a.start_char - b.start_char);
  const output: ReactNode[] = [];
  let cursor = 0;
  for (const mention of ordered) {
    if (mention.start_char < cursor) continue;
    output.push(codepoints.slice(cursor, mention.start_char).join(""));
    output.push(<mark key={`${mention.start_char}-${mention.end_char}`} className="test-skill-review__mark">
      {codepoints.slice(mention.start_char, mention.end_char).join("")}
    </mark>);
    cursor = mention.end_char;
  }
  output.push(codepoints.slice(cursor).join(""));
  return output;
}

export default function TestSkillReview({ apiBaseUrl, mode = "test" }: {
  apiBaseUrl: string; mode?: "test" | "development";
}) {
  const apiFetch = useApiFetch();
  const development = mode === "development";
  const endpoint = `${apiBaseUrl}/skill-${development ? "development" : "test"}-review`;
  const sourceRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [item, setItem] = useState<Item | null>(null);
  const [reviewed, setReviewed] = useState<Reviewed[]>([]);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [decision, setDecision] = useState<boolean | null>(null);
  const [mentions, setMentions] = useState<Mention[]>([]);
  const [note, setNote] = useState("");
  const [selection, setSelection] = useState<Selection | null>(null);
  const [selectedSkill, setSelectedSkill] = useState("");
  const [skillQuery, setSkillQuery] = useState("");
  const [checked, setChecked] = useState(false);
  const [manifestFile, setManifestFile] = useState<File | null>(null);
  const [sampleFile, setSampleFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const dirty = item !== null && (
    decision !== (item.label?.technical_role ?? null)
    || note !== (item.label?.note ?? "")
    || JSON.stringify(mentions) !== JSON.stringify(item.label?.gold_mentions ?? [])
  );
  const confirmReview = useReviewConfirmation();
  useDraftProtection(dirty);

  const showItem = useCallback((next: Item | null) => {
    setItem(next);
    setDecision(next?.label?.technical_role ?? null);
    setMentions(next?.label?.gold_mentions ?? []);
    setNote(next?.label?.note ?? "");
    setSelection(null);
    setSelectedSkill("");
    setSkillQuery("");
    setChecked(false);
  }, []);

  const refresh = useCallback(async (showNext = true) => {
    const progress = await readApi<Status>(apiFetch, `${endpoint}/status`);
    setStatus(progress);
    if (development && !progress.sample_id) {
      setReviewed([]);
      setSkills([]);
      if (showNext) showItem(null);
      return;
    }
    const [next, history, taxonomy] = await Promise.all([
      readApi<Item | null>(apiFetch, `${endpoint}/next`),
      readApi<Reviewed[]>(apiFetch, `${endpoint}/reviewed`),
      readApi<Skill[]>(apiFetch, `${endpoint}/skills`),
    ]);
    setReviewed(history);
    setSkills(taxonomy);
    if (showNext) showItem(next);
  }, [apiFetch, development, endpoint, showItem]);

  useEffect(() => {
    let active = true;
    void refresh().catch((cause: Error) => {
      if (active) setError(cause.message);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [refresh]);

  const filteredSkills = useMemo(() => {
    const query = skillQuery.trim().toLocaleLowerCase();
    return query
      ? skills.filter((skill) => skill.name.toLocaleLowerCase().includes(query)
        || skill.aliases.some((alias) => alias.toLocaleLowerCase().includes(query)))
      : skills;
  }, [skillQuery, skills]);

  const captureSelection = useCallback(() => {
    if (!item || decision !== true || !sourceRef.current) return;
    const browserSelection = window.getSelection();
    if (!browserSelection || browserSelection.isCollapsed || browserSelection.rangeCount === 0) return;
    const range = browserSelection.getRangeAt(0);
    if (!sourceRef.current.contains(range.startContainer)
      || !sourceRef.current.contains(range.endContainer)) return;
    const prefix = range.cloneRange();
    prefix.selectNodeContents(sourceRef.current);
    prefix.setEnd(range.startContainer, range.startOffset);
    const rawSelection = range.toString();
    const leadingSpace = Array.from(rawSelection.match(/^\s*/u)?.[0] ?? "").length;
    const start = Array.from(prefix.toString()).length + leadingSpace;
    const chosen = rawSelection.trim();
    const end = start + Array.from(chosen).length;
    if (!chosen.trim() || spanText(item.description_text,
      { start_char: start, end_char: end, skill_id: null }) !== chosen) {
      setError("Select exact skill words within the posting description.");
      return;
    }
    setSelection({ start_char: start, end_char: end, text: chosen });
    setSelectedSkill("");
    setSkillQuery(chosen);
    setError("");
  }, [item, decision]);

  useEffect(() => {
    if (!item || decision !== true) return;
    let timer: number | undefined;
    const onSelectionChange = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(captureSelection, 120);
    };
    document.addEventListener("selectionchange", onSelectionChange);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("selectionchange", onSelectionChange);
    };
  }, [captureSelection, item, decision]);

  function addMention() {
    if (!selection || !item) return;
    if (mentions.some((mention) => selection.start_char < mention.end_char
      && selection.end_char > mention.start_char)) {
      setError("That selection overlaps a saved span. Remove the existing span first.");
      return;
    }
    setMentions([...mentions, { start_char: selection.start_char,
      end_char: selection.end_char, skill_id: selectedSkill || null }]
      .sort((a, b) => a.start_char - b.start_char));
    setSelection(null);
    setChecked(false);
    window.getSelection()?.removeAllRanges();
  }

  async function chooseDecision(value: boolean) {
    if (!value && mentions.length > 0
      && !await confirmReview("Mark this as non-technical and clear its skill spans?", "Clear skill spans")) return;
    setDecision(value);
    if (!value) { setMentions([]); setSelection(null); }
    setChecked(false);
  }

  async function save() {
    if (!item || decision === null || !checked || busy) return;
    setBusy(true);
    setError("");
    try {
      await readApi<Item>(apiFetch, `${endpoint}/items/${item.posting_key}/label`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_text_sha256: item.source_text_sha256,
          technical_role: decision, gold_mentions: mentions, note,
          expected_revision: item.label?.revision ?? 0 }),
      });
      await refresh();
      setNotice("Review saved. The next unreviewed posting is ready.");
    } catch (cause) {
      setError((cause as Error).message);
    } finally { setBusy(false); }
  }

  async function openReviewed(key: string) {
    if (dirty && !await confirmReview("Discard unsaved changes to this posting?")) return;
    setError("");
    try { showItem(await readApi<Item>(apiFetch, `${endpoint}/items/${key}`)); }
    catch (cause) { setError((cause as Error).message); }
  }

  async function openNext() {
    if (dirty && !await confirmReview("Discard unsaved changes to this posting?")) return;
    setError("");
    try { showItem(await readApi<Item | null>(apiFetch, `${endpoint}/next`)); }
    catch (cause) { setError((cause as Error).message); }
  }

  async function downloadReviews() {
    setError("");
    try {
      const response = await apiFetch(`${endpoint}/export`);
      if (!response.ok) throw new Error(`Export failed (${response.status}).`);
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `skill-${development ? "development" : "test"}-human-reviews-${status?.sample_id ?? "sample"}.jsonl`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) { setError((cause as Error).message); }
  }

  async function importDevelopmentSample() {
    if (!development || !manifestFile || !sampleFile || busy) return;
    setBusy(true);
    setError("");
    try {
      const manifest = JSON.parse(await manifestFile.text()) as Record<string, unknown>;
      const sample_text = await sampleFile.text();
      await readApi<Status>(apiFetch, `${endpoint}/sample`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manifest, sample_text }),
      });
      await refresh();
      setNotice("The original development sample is ready for review.");
    } catch (cause) {
      setError((cause as Error).message);
    } finally { setBusy(false); }
  }

  return <section className="review test-skill-review" aria-labelledby="test-skill-heading">
    <header className="review__header">
      <div>
        <Badge variant="secondary">Global corpus · {development ? "development sample" : "independent test"}</Badge>
        <h1 id="test-skill-heading">{development ? "Skill extraction development review" : "Blind skill review"}</h1>
        <p>Read each posting, decide whether it is a digital tech role, then select every explicit technical skill mention. Extractor predictions are hidden while you label.</p>
      </div>
      {status?.sample_id && <ReviewProgress done={status.labelled} total={status.total} label="reviewed" />}
    </header>
    {error && <WorkspaceNotice error>{error}</WorkspaceNotice>}
    {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
    {loading ? <WorkspaceLoading>Loading frozen skill sample…</WorkspaceLoading> : !status ? (
      <WorkspaceEmpty title="Sample unavailable">The private sample and pinned taxonomy must be present on the review server.</WorkspaceEmpty>
    ) : development && !status.sample_id ? (
      <div className="eligibility-review__import">
        <WorkspaceEmpty title="Import the original 48-posting development sample">
          Download manifest.json and sample.jsonl from the private OpenJobData evaluations folder in Drive.
          This page accepts only sample 03a5c5e614… and stores its labels separately from the 200-posting test.
        </WorkspaceEmpty>
        <FieldGroup>
          <Field><FieldLabel htmlFor="development-manifest">Development manifest</FieldLabel>
            <Input id="development-manifest" type="file" accept=".json,application/json"
              onChange={(event) => setManifestFile(event.target.files?.[0] ?? null)} /></Field>
          <Field><FieldLabel htmlFor="development-sample">Development sample rows</FieldLabel>
            <Input id="development-sample" type="file" accept=".jsonl,.txt"
              onChange={(event) => setSampleFile(event.target.files?.[0] ?? null)} /></Field>
          <Button disabled={!manifestFile || !sampleFile || busy} onClick={() => void importDevelopmentSample()}>
            {busy ? "Importing…" : "Import development sample"}
          </Button>
        </FieldGroup>
      </div>
    ) : <div className="test-skill-review__grid">
      <article className="source-card test-skill-review__source">
        <div className="source-card__header">
          <div><Badge variant="outline">Source posting</Badge><h2>{item?.title ?? "Review complete"}</h2>
            <p>{item?.posted_at?.slice(0, 10) ?? "No pending postings"}</p></div>
        </div>
        {item ? <>
          <p className="test-skill-review__source-hint">Scroll within the description to read it all. Select exact skill words to add a span; the title is context, not skill evidence.</p>
          <div ref={sourceRef} className="test-skill-review__description" onMouseUp={captureSelection} onKeyUp={captureSelection} onTouchEnd={() => window.setTimeout(captureSelection, 120)} tabIndex={0} aria-label="Job description">
            {markedText(item.description_text, mentions)}
          </div>
        </> : <WorkspaceEmpty title="No pending postings">All frozen test postings have a saved label. Revisit a label below or export the review file.</WorkspaceEmpty>}
      </article>
      <aside className="label-card test-skill-review__panel">
        <div className="label-card__header"><div><h2>Human label</h2><p>No model spans or scores are shown in this workspace.</p></div></div>
        {item && <div className="test-skill-review__form">
          {item.label && <Badge variant="outline">Saved · revision {item.label.revision}</Badge>}
          <FieldSet disabled={busy}>
            <FieldLegend>Is this a digital tech role?</FieldLegend>
            <div className="eligibility-review__choices">
              <label><input type="radio" name="test-technical-role" checked={decision === true} onChange={() => chooseDecision(true)} />Yes</label>
              <label><input type="radio" name="test-technical-role" checked={decision === false} onChange={() => chooseDecision(false)} />No</label>
            </div>
          </FieldSet>
          {decision === true && <div className="test-skill-review__mentions">
            <h3>Explicit skill mentions <span>{mentions.length}</span></h3>
            {mentions.length === 0 ? <p>No spans added. A technical role may still have no explicitly named skills.</p> :
              <ol>{mentions.map((mention) => <li key={`${mention.start_char}-${mention.end_char}`}>
                <div><strong>{spanText(item.description_text, mention)}</strong><small>{skills.find((skill) => skill.id === mention.skill_id)?.name ?? "Unmapped"} · {mention.start_char}–{mention.end_char}</small></div>
                <Button variant="ghost" size="sm" aria-label={`Remove ${spanText(item.description_text, mention)}`} onClick={() => {
                  setMentions(mentions.filter((part) => part !== mention)); setChecked(false);
                }}>Remove</Button>
              </li>)}</ol>}
            {selection && <div className="test-skill-review__selection">
              <p>Selected: <strong>{selection.text}</strong></p>
              <Field><FieldLabel htmlFor="test-skill-search">Find taxonomy term (optional)</FieldLabel>
                <Input id="test-skill-search" value={skillQuery} onChange={(event) => { setSkillQuery(event.target.value); setSelectedSkill(""); }} placeholder="Search name or alias" /></Field>
              <Field><FieldLabel htmlFor="test-skill-term">Normalize as</FieldLabel>
                <NativeSelect id="test-skill-term" value={selectedSkill} onChange={(event) => setSelectedSkill(event.target.value)}>
                  <NativeSelectOption value="">Unmapped — exact span still counts</NativeSelectOption>
                  {filteredSkills.map((skill) => <NativeSelectOption key={skill.id} value={skill.id}>{skill.name}</NativeSelectOption>)}
                </NativeSelect></Field>
              <Button variant="secondary" onClick={addMention}>Add selected span</Button>
            </div>}
          </div>}
          <Field><FieldLabel htmlFor="test-skill-note">Review note (optional)</FieldLabel>
            <Input id="test-skill-note" value={note} maxLength={1000} onChange={(event) => setNote(event.target.value)} placeholder="Ambiguity or scope decision" /></Field>
          <label className="test-skill-review__confirm"><input type="checkbox" checked={checked} onChange={(event) => setChecked(event.target.checked)} />
            <span>I checked the full description, including any skills the extractor may have missed.</span></label>
          <Button disabled={decision === null || !checked || busy || !dirty} onClick={() => void save()}>{busy ? "Saving…" : item.label ? "Save revision" : "Save and continue"}</Button>
          <small className="test-skill-review__key">Posting {item.posting_key.slice(0, 12)}…</small>
        </div>}
        <div className="eligibility-review__history">
          <div className="test-skill-review__history-heading"><h3>Saved reviews</h3><Button variant="outline" size="sm" onClick={() => void downloadReviews()} disabled={status.labelled === 0}>Export labels</Button></div>
          {item?.label && status.pending > 0 && <Button variant="secondary" onClick={() => void openNext()}>Go to next unreviewed</Button>}
          {reviewed.length === 0 ? <p>Saved postings appear here.</p> : <div className="eligibility-review__history-list">
            {reviewed.map((row) => <Button key={row.posting_key} variant="ghost" onClick={() => void openReviewed(row.posting_key)}>
              <span>{row.title}</span><small>{row.technical_role ? `${row.mention_count} spans` : "Not technical"}</small>
            </Button>)}
          </div>}
        </div>
      </aside>
    </div>}
  </section>;
}
