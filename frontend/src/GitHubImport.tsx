import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { GitBranch } from "lucide-react";

import { apiBaseUrl } from "./apiBaseUrl";
import { readApi, type ApiFetch } from "./authApi";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";

const MAX_REPOSITORIES = 5;
const MAX_SOURCE_LENGTH = 1500;

type Repository = { full_name: string; url: string; fork: boolean };
type Lookup = { repositories: Repository[]; unavailable: string[] };
type Suggestion = {
  name: string;
  skill_id: string | null;
  repositories: Repository[];
};
type Proposal = { suggestions: Suggestion[]; unavailable: string[] };
type PendingAction = "lookup" | "scan" | "save";

function toggleSelection(current: Set<string>, id: string, limit: number) {
  const next = new Set(current);
  if (next.has(id)) next.delete(id);
  else if (next.size < limit) next.add(id);
  return next;
}

function RepositoryLinks({ repositories }: { repositories: Repository[] }) {
  return (
    <ul className="career-github-evidence" aria-label="Source repositories">
      {repositories.map((repo) => (
        <li key={repo.full_name}>
          <a href={repo.url} target="_blank" rel="noreferrer">
            {repo.full_name}
          </a>
        </li>
      ))}
    </ul>
  );
}

function UnavailableRepositories({ names }: { names: string[] }) {
  if (names.length === 0) return null;
  return (
    <Alert>
      <AlertDescription>
        Couldn’t read {names.join(", ")}. Try again or choose other
        repositories.
      </AlertDescription>
    </Alert>
  );
}

export default function GitHubImport({
  apiFetch,
  batchId,
  knownSkillIds,
  selectionLimit,
  saving,
  compact = false,
  onAddSkills,
}: {
  apiFetch: ApiFetch;
  batchId: string;
  knownSkillIds: string[];
  selectionLimit: number;
  saving: boolean;
  compact?: boolean;
  onAddSkills: (skillIds: string[]) => Promise<boolean>;
}) {
  const id = useId();
  const titleId = `${id}-title`;
  const panelId = `${id}-panel`;
  const sourceId = `${id}-source`;
  const sourceRef = useRef<HTMLTextAreaElement>(null);
  const stepRef = useRef<HTMLLegendElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState("");
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [repos, setRepos] = useState<Set<string>>(() => new Set());
  const [skills, setSkills] = useState<Set<string>>(() => new Set());
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState(0);
  const step = proposal ? "review" : lookup ? "repositories" : "source";
  const busy = saving || pending !== null;
  const toAdd = [...skills].filter(
    (skillId) => !knownSkillIds.includes(skillId),
  );
  const hasNewSkills = proposal?.suggestions.some(
    ({ skill_id }) => skill_id && !knownSkillIds.includes(skill_id),
  );

  useEffect(() => {
    if (!open) return;
    if (step === "source") sourceRef.current?.focus();
    else stepRef.current?.focus();
  }, [open, step]);

  function close() {
    setOpen(false);
    setSource("");
    setLookup(null);
    setProposal(null);
    setRepos(new Set());
    setSkills(new Set());
    setError(null);
    triggerRef.current?.focus();
  }

  function goBack() {
    setError(null);
    if (proposal) setProposal(null);
    else setLookup(null);
  }

  async function findRepositories(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !source.trim()) return;
    setPending("lookup");
    setError(null);
    try {
      const result = await readApi<Lookup>(
        apiFetch,
        `${apiBaseUrl}/market/github-repositories`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source: source.trim() }),
        },
      );
      setLookup(result);
      setRepos(new Set());
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not find GitHub repositories.",
      );
    } finally {
      setPending(null);
    }
  }

  async function scanRepositories() {
    if (busy || repos.size === 0) return;
    setPending("scan");
    setError(null);
    try {
      const result = await readApi<Proposal>(
        apiFetch,
        `${apiBaseUrl}/market/batches/${encodeURIComponent(batchId)}/github-skills`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ repositories: [...repos] }),
        },
      );
      setProposal(result);
      setSkills(new Set());
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not read repository languages.",
      );
    } finally {
      setPending(null);
    }
  }

  async function addSkills() {
    if (busy || toAdd.length === 0 || toAdd.length > selectionLimit) return;
    setPending("save");
    setError(null);
    try {
      if (await onAddSkills(toAdd)) {
        setAdded(toAdd.length);
        close();
      } else {
        setError("Couldn’t add your skills. Try again.");
      }
    } catch {
      setError("Couldn’t add your skills. Try again.");
    } finally {
      setPending(null);
    }
  }

  return (
    <section
      className="career-cv career-github"
      aria-label={compact ? "Import from GitHub" : undefined}
      aria-labelledby={compact ? undefined : titleId}
      data-expanded={open || added > 0}
    >
      <div className="career-github-summary">
        {compact && open && <h3>Import from GitHub</h3>}
        {!compact && (
          <div>
            <h2 id={titleId}>Import from GitHub</h2>
            <p>Find languages in public repositories you’ve worked on.</p>
          </div>
        )}
        <Button
          type="button"
          ref={triggerRef}
          variant="outline"
          aria-expanded={open}
          aria-controls={panelId}
          disabled={busy}
          onClick={() => {
            if (open) close();
            else {
              setAdded(0);
              setOpen(true);
            }
          }}
        >
          {compact && !open && (
            <GitBranch data-icon="inline-start" aria-hidden="true" />
          )}
          {open ? "Close import" : compact ? "Import from GitHub" : "Choose repositories"}
        </Button>
      </div>

      <div className="career-github-panel" id={panelId} hidden={!open}>
        {open && !lookup && (
          <form
            className="career-github-step"
            onSubmit={(event) => void findRepositories(event)}
          >
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor={sourceId}>
                  GitHub username or repository links
                </FieldLabel>
                <textarea
                  id={sourceId}
                  ref={sourceRef}
                  className="career-github-source"
                  rows={3}
                  maxLength={MAX_SOURCE_LENGTH}
                  aria-describedby={`${sourceId}-help`}
                  disabled={busy}
                  spellCheck={false}
                  value={source}
                  onChange={(event) => {
                    setSource(event.target.value);
                    setError(null);
                  }}
                />
                <FieldDescription id={`${sourceId}-help`}>
                  Enter one username or paste up to {MAX_REPOSITORIES} public
                  repository links, one per line.
                </FieldDescription>
              </Field>
            </FieldGroup>
            <div className="career-cv-actions">
              <Button type="submit" disabled={busy || !source.trim()}>
                {pending === "lookup"
                  ? "Finding repositories…"
                  : "Find repositories"}
              </Button>
            </div>
          </form>
        )}

        {open && lookup && !proposal && (
          <div className="career-github-step">
            <FieldSet>
              <FieldLegend ref={stepRef} tabIndex={-1}>
                Repositories you worked on
              </FieldLegend>
              {lookup.repositories.length === 0 ? (
                <Empty className="career-github-empty">
                  <EmptyHeader>
                    <EmptyTitle>No repositories to select</EmptyTitle>
                    <EmptyDescription>
                      Try pasting links to public projects you worked on.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <>
                  <FieldDescription>
                    Select up to {MAX_REPOSITORIES} repositories.
                  </FieldDescription>
                  <ul className="career-cv-list career-github-list career-github-repositories">
                    {lookup.repositories.map((repo) => (
                      <li key={repo.full_name}>
                        <label>
                          <input
                            type="checkbox"
                            checked={repos.has(repo.full_name)}
                            disabled={
                              busy ||
                              (!repos.has(repo.full_name) &&
                                repos.size >= MAX_REPOSITORIES)
                            }
                            onChange={() =>
                              setRepos((current) =>
                                toggleSelection(
                                  current,
                                  repo.full_name,
                                  MAX_REPOSITORIES,
                                ),
                              )
                            }
                          />
                          <span className="career-cv-name">
                            {repo.full_name}
                          </span>
                          {repo.fork && (
                            <span className="career-github-note">Fork</span>
                          )}
                        </label>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </FieldSet>
            <UnavailableRepositories names={lookup.unavailable} />
            <div className="career-cv-actions">
              {lookup.repositories.length > 0 && (
                <Button
                  type="button"
                  disabled={busy || repos.size === 0}
                  onClick={() => void scanRepositories()}
                >
                  {pending === "scan"
                    ? "Checking languages…"
                    : "Check selected repositories"}
                </Button>
              )}
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={goBack}
              >
                Change username or links
              </Button>
            </div>
          </div>
        )}

        {open && proposal && (
          <div className="career-github-step">
            <FieldSet>
              <FieldLegend ref={stepRef} tabIndex={-1}>
                Review detected languages
              </FieldLegend>
              {proposal.suggestions.length === 0 ? (
                <Empty className="career-github-empty">
                  <EmptyHeader>
                    <EmptyTitle>No languages found</EmptyTitle>
                    <EmptyDescription>
                      Try a repository that contains source code.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <>
                  {hasNewSkills && (
                    <FieldDescription>
                      Select languages you can use today.
                    </FieldDescription>
                  )}
                  <ul className="career-cv-list career-github-list">
                    {proposal.suggestions.map((row) => {
                      const skillId = row.skill_id;
                      const alreadyKnown =
                        skillId !== null && knownSkillIds.includes(skillId);
                      return (
                        <li key={skillId ?? row.name}>
                          {skillId && !alreadyKnown ? (
                            <label>
                              <input
                                type="checkbox"
                                checked={skills.has(skillId)}
                                disabled={
                                  busy ||
                                  (!skills.has(skillId) &&
                                    toAdd.length >= selectionLimit)
                                }
                                onChange={() =>
                                  setSkills((current) =>
                                    toggleSelection(
                                      new Set(
                                        [...current].filter(
                                          (id) => !knownSkillIds.includes(id),
                                        ),
                                      ),
                                      skillId,
                                      selectionLimit,
                                    ),
                                  )
                                }
                              />
                              <span className="career-cv-name">{row.name}</span>
                            </label>
                          ) : (
                            <p>
                              <strong>{row.name}</strong>
                              <span className="career-github-note">
                                {alreadyKnown
                                  ? "Already in My skills"
                                  : "No profile match"}
                              </span>
                            </p>
                          )}
                          <RepositoryLinks repositories={row.repositories} />
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </FieldSet>
            <UnavailableRepositories names={proposal.unavailable} />
            {hasNewSkills && toAdd.length >= selectionLimit && (
              <p className="career-github-note">
                {selectionLimit === 0 ? (
                  <>
                    Your profile is full. Remove a skill on{" "}
                    <Link to="/my-skills">My skills</Link> to make room.
                  </>
                ) : (
                  "Your selection fills the remaining space in your profile."
                )}
              </p>
            )}
            <div className="career-cv-actions">
              {hasNewSkills && (
                <Button
                  type="button"
                  disabled={
                    busy || toAdd.length === 0 || toAdd.length > selectionLimit
                  }
                  onClick={() => void addSkills()}
                >
                  {pending === "save"
                    ? "Adding skills…"
                    : toAdd.length === 0
                      ? "Add skills to my profile"
                      : `Add ${toAdd.length} ${toAdd.length === 1 ? "skill" : "skills"} to my profile`}
                </Button>
              )}
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={goBack}
              >
                Back to repositories
              </Button>
            </div>
          </div>
        )}

        {error && (
          <Alert variant="destructive" role="alert">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </div>
      {added > 0 && (
        <p className="career-cv-added" role="status">
          Added {added} {added === 1 ? "skill" : "skills"} from GitHub.
        </p>
      )}
    </section>
  );
}
