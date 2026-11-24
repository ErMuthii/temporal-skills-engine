import { useRef, useState, type ChangeEvent } from "react";
import { Link } from "react-router-dom";
import { FileText } from "lucide-react";
import { apiBaseUrl } from "./apiBaseUrl";
import { readApi, type ApiFetch } from "./authApi";
import { KIND_SINGULAR, type SkillKind } from "./skillKinds";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

export const MAX_CV_BYTES = 5 * 1024 * 1024;

export type CvMention = {
  surface: string;
  section: string;
  excerpt: string;
};

export type CvDetection = {
  skill_id: string;
  name: string;
  kind: SkillKind | null;
  sections: string[];
  mention_count: number;
  mentions: CvMention[];
  already_known: boolean;
  suggested: boolean;
  found_by?: Array<"dictionary" | "model">;
};

export type CvUntracked = {
  name: string;
  section: string;
  score: number;
  excerpt: string;
};

type CvModelState = "ready" | "disabled" | "loading" | "failed" | "timeout" | "error";

export type CvProposal = {
  batch_id: string;
  taxonomy_version: string;
  sections_found: string[];
  detections: CvDetection[];
  selection_limit?: number;
  method: string;
  untracked?: CvUntracked[];
  model?: { state: CvModelState; elapsed_ms: number | null };
};

const MODEL_MISSING: Partial<Record<CvModelState, string>> = {
  loading: "the skill model is still starting up",
  failed: "the skill model could not be loaded",
  timeout: "the skill model took too long",
  error: "the skill model failed on this file",
};

const SECTION_LABELS: Record<string, string> = {
  other: "the opening lines",
  summary: "Summary",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  education: "Education",
  certifications: "Certifications",
  interests: "Interests",
};

function foundIn(sections: string[]): string {
  return sections
    .map((section) => SECTION_LABELS[section] ?? section)
    .join(", ");
}

function Excerpt({ mention }: { mention: CvMention }) {
  const at = mention.excerpt.indexOf(mention.surface);
  if (at < 0) return <q>{mention.excerpt}</q>;
  return (
    <q>
      {mention.excerpt.slice(0, at)}
      <mark>{mention.surface}</mark>
      {mention.excerpt.slice(at + mention.surface.length)}
    </q>
  );
}

/**
 * Proposes skills named in an uploaded CV for the student to confirm. The file goes to the
 * API for this one request and is not stored; only ticked skills are added to the profile.
 */
export default function CvImport({
  apiFetch,
  batchId,
  saving,
  compact = false,
  onAddSkills,
}: {
  apiFetch: ApiFetch;
  batchId: string;
  saving: boolean;
  compact?: boolean;
  onAddSkills: (skillIds: string[]) => Promise<boolean>;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposal, setProposal] = useState<CvProposal | null>(null);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [added, setAdded] = useState<number | null>(null);

  function reset() {
    setProposal(null);
    setFileName(null);
    setTicked(new Set());
    setError(null);
    if (input.current) input.current.value = "";
  }

  async function read(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setAdded(null);
    setError(null);
    setProposal(null);
    if (file.size > MAX_CV_BYTES) {
      setError(
        "CVs are limited to 5 MB. Try exporting a smaller PDF or a Word file.",
      );
      return;
    }
    setFileName(file.name);
    setReading(true);
    try {
      const result = await readApi<CvProposal>(
        apiFetch,
        `${apiBaseUrl}/market/batches/${encodeURIComponent(batchId)}/cv-skills`,
        {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: file,
        },
      );
      setProposal(result);
      setTicked(
        new Set(
          result.detections
            .filter((row) => row.suggested && !row.already_known)
            .slice(0, result.selection_limit)
            .map((row) => row.skill_id),
        ),
      );
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Your CV could not be read.",
      );
      setFileName(null);
    } finally {
      setReading(false);
      if (input.current) input.current.value = "";
    }
  }

  async function confirm() {
    const ids = [...ticked];
    if (await onAddSkills(ids)) {
      setAdded(ids.length);
      reset();
    }
  }

  function toggle(skillId: string) {
    setTicked((current) => {
      const next = new Set(current);
      if (next.has(skillId)) next.delete(skillId);
      else if (next.size < (proposal?.selection_limit ?? Infinity)) next.add(skillId);
      return next;
    });
  }

  const fresh = proposal?.detections.filter((row) => !row.already_known) ?? [];
  const known = proposal?.detections.filter((row) => row.already_known) ?? [];
  const needsReview = fresh.some((row) => !row.suggested);
  const selectionFull = ticked.size >= (proposal?.selection_limit ?? Infinity);

  return (
    <section
      className="career-cv"
      aria-label={compact && !proposal ? "CV upload" : undefined}
      aria-labelledby={compact && !proposal ? undefined : "career-cv-title"}
      data-expanded={Boolean(proposal || added !== null || error)}
    >
      <input
        ref={input}
        id="career-cv-file"
        className="sr-only"
        type="file"
        accept=".pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
        onChange={(event) => void read(event)}
        tabIndex={-1}
        aria-hidden="true"
      />
      {!proposal && compact ? (
        <Button
          type="button"
          variant="outline"
          disabled={reading || saving}
          onClick={() => input.current?.click()}
        >
          <FileText data-icon="inline-start" aria-hidden="true" />
          {reading ? "Reading your CV…" : "Upload a CV"}
        </Button>
      ) : !proposal ? (
        <div className="career-cv-start">
          <FileText aria-hidden="true" />
          <div>
            <span className="career-eyebrow">Start from your CV</span>
            <h2 id="career-cv-title">Find the skills your CV already names</h2>
            <p>
              We match exact skill names in your file and save only the ones you
              confirm. The file is read for this request and is not stored.
            </p>
            <p className="career-cv-limits">PDF, Word or text, up to 5 MB.</p>
          </div>
          <Button
            type="button"
            variant="outline"
            disabled={reading || saving}
            onClick={() => input.current?.click()}
          >
            {reading ? "Reading your CV…" : "Choose a CV"}
          </Button>
        </div>
      ) : (
        <div className="career-cv-review">
          <span className="career-eyebrow">From {fileName ?? "your CV"}</span>
          <h2 id="career-cv-title">
            {proposal.detections.length === 0
              ? "No tracked skills were named in this CV"
              : `${proposal.detections.length} ${proposal.detections.length === 1 ? "skill" : "skills"} named in your CV`}
          </h2>
          {proposal.detections.length === 0 ? (
            <p>
              Only skills in our vocabulary can be matched, and only when they
              are written out. You can still add skills by hand on{" "}
              <Link to="/my-skills">My skills</Link>.
            </p>
          ) : (
            <p>
              Untick anything you can&rsquo;t use today.
              {needsReview && " Select any additional skills you can use today."}
            </p>
          )}
          {fresh.some((row) => !ticked.has(row.skill_id)) && selectionFull && (
            <p>
              {proposal.selection_limit === 0 ? (
                <>Your profile is full. Remove a skill on <Link to="/my-skills">My skills</Link> to make room.</>
              ) : (
                <>You’ve selected as many skills as your profile can hold. Untick one to select another.</>
              )}
            </p>
          )}
          {fresh.length > 0 && (
            <ul className="career-cv-list">
              {fresh.map((row) => (
                <li key={row.skill_id}>
                  <label>
                    <input
                      type="checkbox"
                      checked={ticked.has(row.skill_id)}
                      disabled={saving || (selectionFull && !ticked.has(row.skill_id))}
                      onChange={() => toggle(row.skill_id)}
                    />
                    <span className="career-cv-name">{row.name}</span>
                    {row.kind && (
                      <span className="career-cv-kind">
                        {KIND_SINGULAR[row.kind]}
                      </span>
                    )}
                    {row.found_by?.length === 1 && row.found_by[0] === "model" && (
                      <span className="career-cv-model">Found by the skill model</span>
                    )}
                  </label>
                  <p className="career-cv-where">
                    Found under {foundIn(row.sections)}
                    {row.mention_count > 1 && ` · ${row.mention_count} times`}
                  </p>
                  {row.mentions[0] && (
                    <p className="career-cv-excerpt">
                      <Excerpt mention={row.mentions[0]} />
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
          {(proposal.untracked?.length ?? 0) > 0 && (
            <div className="career-cv-untracked" role="note">
              <h3>Skills without a profile match</h3>
              <p>
                These names need a reviewed match before they can count toward your gap report.
              </p>
              <ul>
                {proposal.untracked!.map((row) => (
                  <li key={row.name}>
                    <strong>{row.name}</strong>
                    <span> · found under {foundIn([row.section])}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {known.length > 0 && (
            <p className="career-cv-known">
              Already in your skills: {known.map((row) => row.name).join(", ")}.
            </p>
          )}
          <div className="career-cv-actions">
            {fresh.length > 0 && (
              <Button
                type="button"
                disabled={saving || ticked.size === 0}
                onClick={() => void confirm()}
              >
                {ticked.size === 0
                  ? "Tick skills to add"
                  : `Add ${ticked.size} ${ticked.size === 1 ? "skill" : "skills"} to my profile`}
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              disabled={reading || saving}
              onClick={() => input.current?.click()}
            >
              Choose another file
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={saving}
              onClick={reset}
            >
              Cancel
            </Button>
          </div>
          <p className="career-cv-method">
            {proposal.method}. Vocabulary {proposal.taxonomy_version}.
            {proposal.model && MODEL_MISSING[proposal.model.state] &&
              ` Only exact names were matched this time, because ${MODEL_MISSING[proposal.model.state]}.`}
          </p>
        </div>
      )}
      {added !== null && (
        <p className="career-cv-added" role="status">
          Added {added} {added === 1 ? "skill" : "skills"} to your profile.{" "}
          <Link to="/my-skills">Review them on My skills</Link>
        </p>
      )}
      {error && (
        <Alert variant="destructive">
          <AlertTitle>Your CV could not be read</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </section>
  );
}
