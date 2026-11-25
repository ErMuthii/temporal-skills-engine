import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";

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
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";

const MAX_REPOSITORIES = 5;
const MAX_SOURCE_LENGTH = 1500;
const GITHUB_USERNAME = /^@?[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?$/i;

type Repository = {
  full_name: string;
  url: string;
  fork: boolean;
  primary_language?: string | null;
  pushed_at?: string | null;
};
type Profile = {
  username: string;
  display_name: string | null;
  url: string;
  avatar_url: string | null;
  public_repositories: number;
};
type Lookup = {
  repositories: Repository[];
  unavailable: string[];
  profile?: Profile | null;
  next_page?: number | null;
};
type Suggestion = {
  name: string;
  skill_id: string | null;
  repositories: Repository[];
};
type Proposal = { suggestions: Suggestion[]; unavailable: string[] };
type PendingAction = "lookup" | "more" | "scan" | "save";

const pushDate = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeZone: "UTC",
});

function ProfileSummary({ profile }: { profile: Profile }) {
  return (
    <div className="career-github-profile">
      {profile.avatar_url && (
        <img
          src={profile.avatar_url}
          alt=""
          width={42}
          height={42}
          referrerPolicy="no-referrer"
        />
      )}
      <div>
        <div className="career-github-identity">
          {profile.display_name && <strong>{profile.display_name}</strong>}
          <a href={profile.url} target="_blank" rel="noreferrer">
            @{profile.username} <ArrowUpRight aria-hidden="true" />
          </a>
        </div>
        <p className="career-github-note">
          {profile.public_repositories.toLocaleString()} public{" "}
          {profile.public_repositories === 1 ? "repository" : "repositories"} on
          GitHub
        </p>
      </div>
    </div>
  );
}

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
  const usernameRef = useRef<HTMLInputElement>(null);
  const linksRef = useRef<HTMLTextAreaElement>(null);
  const stepRef = useRef<HTMLLegendElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [usingLinks, setUsingLinks] = useState(false);
  const [username, setUsername] = useState("");
  const [repositoryLinks, setRepositoryLinks] = useState("");
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [repoSearch, setRepoSearch] = useState("");
  const [primaryLanguage, setPrimaryLanguage] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [repos, setRepos] = useState<Set<string>>(() => new Set());
  const [skills, setSkills] = useState<Set<string>>(() => new Set());
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState(0);
  const step = proposal ? "review" : lookup ? "repositories" : "source";
  const busy = saving || pending !== null;
  const source = (usingLinks ? repositoryLinks : username).trim();
  const toAdd = [...skills].filter(
    (skillId) => !knownSkillIds.includes(skillId),
  );
  const hasNewSkills = proposal?.suggestions.some(
    ({ skill_id }) => skill_id && !knownSkillIds.includes(skill_id),
  );
  const availableRepos = lookup?.repositories ?? [];
  const languageOptions = [
    ...new Set(
      availableRepos.flatMap(({ primary_language }) =>
        primary_language ? [primary_language] : [],
      ),
    ),
  ].sort((left, right) => left.localeCompare(right));
  const repoQuery = repoSearch.trim().toLowerCase();
  const visibleRepos = availableRepos.filter(
    (repo) =>
      repo.full_name.toLowerCase().includes(repoQuery) &&
      (!primaryLanguage || repo.primary_language === primaryLanguage),
  );

  useEffect(() => {
    if (!open) return;
    if (step === "source")
      (usingLinks ? linksRef : usernameRef).current?.focus();
    else stepRef.current?.focus();
  }, [open, step, usingLinks]);

  function close() {
    setOpen(false);
    setUsingLinks(false);
    setUsername("");
    setRepositoryLinks("");
    setLookup(null);
    setRepoSearch("");
    setPrimaryLanguage("");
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
    if (busy || !source) return;
    if (!usingLinks && !GITHUB_USERNAME.test(source)) {
      setError("Enter a GitHub username, such as octocat.");
      return;
    }
    setPending("lookup");
    setError(null);
    try {
      const result = await requestRepositories();
      setLookup(result);
      setRepos(new Set());
      setRepoSearch("");
      setPrimaryLanguage("");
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

  function requestRepositories(page?: number) {
    return readApi<Lookup>(
      apiFetch,
      `${apiBaseUrl}/market/github-repositories`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source, page }),
      },
    );
  }

  async function loadMoreRepositories() {
    if (busy || !lookup?.next_page) return;
    setPending("more");
    setError(null);
    try {
      const result = await requestRepositories(lookup.next_page);
      const names = new Set(
        lookup.repositories.map(({ full_name }) => full_name.toLowerCase()),
      );
      const more = result.repositories.filter(
        ({ full_name }) => !names.has(full_name.toLowerCase()),
      );
      setLookup({
        ...lookup,
        repositories: [...lookup.repositories, ...more],
        next_page: result.next_page,
      });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not load more repositories.",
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
            <img
              src="/brand/github-invertocat.svg"
              alt=""
              width={32}
              height={32}
              className="-mx-1 shrink-0"
              data-icon="inline-start"
            />
          )}
          {open
            ? "Close import"
            : compact
              ? "Import from GitHub"
              : "Choose repositories"}
        </Button>
      </div>

      <div className="career-github-panel" id={panelId} hidden={!open}>
        {open && !lookup && (
          <form
            className="career-github-step"
            onSubmit={(event) => void findRepositories(event)}
          >
            <div
              className="career-github-source-controls"
              data-username={!usingLinks}
            >
              <Field>
                <FieldLabel htmlFor={sourceId}>
                  {usingLinks ? "Public repository links" : "GitHub username"}
                </FieldLabel>
                {usingLinks ? (
                  <>
                    <textarea
                      id={sourceId}
                      ref={linksRef}
                      className="career-github-source"
                      rows={3}
                      maxLength={MAX_SOURCE_LENGTH}
                      aria-describedby={`${sourceId}-help`}
                      disabled={busy}
                      spellCheck={false}
                      value={repositoryLinks}
                      onChange={(event) => {
                        setRepositoryLinks(event.target.value);
                        setError(null);
                      }}
                    />
                    <FieldDescription id={`${sourceId}-help`}>
                      Paste up to {MAX_REPOSITORIES} links, one per line.
                    </FieldDescription>
                  </>
                ) : (
                  <Input
                    id={sourceId}
                    ref={usernameRef}
                    type="text"
                    placeholder="e.g. octocat"
                    maxLength={40}
                    autoCapitalize="none"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={busy}
                    value={username}
                    onChange={(event) => {
                      setUsername(event.target.value);
                      setError(null);
                    }}
                  />
                )}
              </Field>
              <Button type="submit" disabled={busy || !source}>
                {pending === "lookup"
                  ? "Finding repositories…"
                  : "Find repositories"}
              </Button>
            </div>
            <Button
              type="button"
              variant="link"
              size="sm"
              className="w-fit px-0"
              disabled={busy}
              onClick={() => {
                setUsingLinks(!usingLinks);
                setError(null);
              }}
            >
              {usingLinks ? "Use a GitHub username" : "Use repository links"}
            </Button>
          </form>
        )}

        {open && lookup && !proposal && (
          <div className="career-github-step">
            {lookup.profile && <ProfileSummary profile={lookup.profile} />}
            <FieldSet>
              <FieldLegend ref={stepRef} tabIndex={-1}>
                Repositories you worked on
              </FieldLegend>
              {(availableRepos.length > 0 || lookup.next_page) && (
                <FieldDescription>
                  <span role="status">
                    {repos.size} of {MAX_REPOSITORIES} selected
                  </span>{" "}
                  for this import.
                </FieldDescription>
              )}
              {lookup.profile && availableRepos.length > 0 && (
                <div className="career-github-filters">
                  <Field>
                    <FieldLabel htmlFor={`${id}-repo-search`}>
                      Search repositories
                    </FieldLabel>
                    <Input
                      id={`${id}-repo-search`}
                      type="search"
                      placeholder="Search loaded repositories"
                      value={repoSearch}
                      onChange={(event) => setRepoSearch(event.target.value)}
                    />
                  </Field>
                  {languageOptions.length > 0 && (
                    <Field>
                      <FieldLabel htmlFor={`${id}-repo-language`}>
                        Primary language
                      </FieldLabel>
                      <NativeSelect
                        id={`${id}-repo-language`}
                        value={primaryLanguage}
                        onChange={(event) =>
                          setPrimaryLanguage(event.target.value)
                        }
                      >
                        <NativeSelectOption value="">
                          All languages
                        </NativeSelectOption>
                        {languageOptions.map((language) => (
                          <NativeSelectOption key={language} value={language}>
                            {language}
                          </NativeSelectOption>
                        ))}
                      </NativeSelect>
                    </Field>
                  )}
                </div>
              )}
              {availableRepos.length === 0 || visibleRepos.length === 0 ? (
                <Empty className="career-github-empty">
                  <EmptyHeader>
                    <EmptyTitle>
                      {availableRepos.length
                        ? "No matching repositories"
                        : "No repositories to select"}
                    </EmptyTitle>
                    <EmptyDescription>
                      {lookup.next_page
                        ? "Load more repositories to check older projects."
                        : availableRepos.length
                          ? "Change your search or language filter."
                          : "Try pasting links to public projects you worked on."}
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <ul className="career-cv-list career-github-list career-github-repositories">
                  {visibleRepos.map((repo) => (
                    <li key={repo.full_name}>
                      <label>
                        <input
                          type="checkbox"
                          aria-label={repo.full_name}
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
                        <span className="career-github-repo-info">
                          <span className="career-cv-name">
                            {repo.full_name}
                          </span>
                          {(repo.primary_language ||
                            repo.pushed_at ||
                            repo.fork) && (
                            <span className="career-github-repo-meta">
                              {repo.primary_language && (
                                <span>{repo.primary_language}</span>
                              )}
                              {repo.pushed_at && (
                                <span>
                                  Pushed{" "}
                                  {pushDate.format(new Date(repo.pushed_at))}
                                </span>
                              )}
                              {repo.fork && <span>Fork</span>}
                            </span>
                          )}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
              {(lookup.profile || lookup.next_page) &&
                (availableRepos.length > 0 || lookup.next_page) && (
                  <div className="career-github-pagination">
                    <p className="career-github-note" role="status">
                      {visibleRepos.length === availableRepos.length
                        ? `${availableRepos.length} repositories loaded`
                        : `${visibleRepos.length} of ${availableRepos.length} loaded repositories`}
                    </p>
                    {lookup.next_page && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => void loadMoreRepositories()}
                      >
                        {pending === "more"
                          ? "Loading repositories…"
                          : "Load more repositories"}
                      </Button>
                    )}
                  </div>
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
                {usingLinks ? "Change repository links" : "Change username"}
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
                          <details className="career-github-support">
                            <summary>
                              Found in {row.repositories.length} selected{" "}
                              {row.repositories.length === 1
                                ? "repository"
                                : "repositories"}
                            </summary>
                            <RepositoryLinks repositories={row.repositories} />
                          </details>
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
