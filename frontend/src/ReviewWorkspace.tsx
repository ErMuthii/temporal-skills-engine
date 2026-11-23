import { Button } from "@/components/ui/button";
import { ReviewField } from "./components/ReviewField";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { Input } from "@/components/ui/input";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import {
  WorkspaceEmpty,
  WorkspaceLoading,
  WorkspaceNotice,
} from "./components/WorkspaceFeedback";
import { queueName, queueUrl, type ReviewQueue } from "./reviewQueue";
import { useApiFetch, type ApiFetch } from "./authApi";
import { ReviewProgress } from "./components/ReviewProgress";

type Decision = "job_alert" | "not_job" | "unclear";
type Scope = "fallback" | "explicit_multi" | "explicit_single" | "all";
type Boundary = "start_line" | "end_line";
type MarketBasis =
  "explicit_in_role" | "explicit_in_alert" | "source_curation" | "unknown" | "";

interface VacancyDraft {
  draft_id: number;
  start_line: string;
  end_line: string;
  title: string;
  tech_relevance: "yes" | "no" | "unclear";
  market_scope: "kenya" | "remote_eligible" | "outside_kenya" | "unclear";
  market_scope_basis: MarketBasis;
  posting_date: string;
}

interface SavedLabel {
  review_method?: "manual" | "assisted";
  boundary_proposal_version?: string | null;
  decision: Decision | "deferred";
  vacancies: Array<{
    start_line: number;
    end_line: number;
    title: string;
    tech_relevance: VacancyDraft["tech_relevance"];
    market_scope: VacancyDraft["market_scope"];
    market_scope_basis?: Exclude<MarketBasis, ""> | "legacy_unspecified";
    posting_date: string | null;
  }>;
}

interface ReviewItem {
  message_key: string;
  source_content_hash: string;
  source_message_index: number;
  source_year: string;
  stratum: Exclude<Scope, "all">;
  sent_at: string | null;
  subject: string;
  lines: string[];
  label: SavedLabel | null;
}

interface QueueCounts {
  total: number;
  pending: number;
  labelled: number;
  deferred: number;
}

interface ReviewStatus {
  total: number;
  by_stratum: Record<Exclude<Scope, "all">, QueueCounts>;
}

interface LabelledSummary {
  message_key: string;
  source_message_index: number;
  source_year: string;
  stratum: Exclude<Scope, "all">;
  decision: SavedLabel["decision"];
}

interface BoundaryProposals {
  source_content_hash: string;
  version: string;
  state: "fallback" | "proposed";
  proposals: Array<{ start_line: number; end_line: number; title: string }>;
}

let nextDraftId = 0;
const blankVacancy = (): VacancyDraft => ({
  draft_id: ++nextDraftId,
  start_line: "",
  end_line: "",
  title: "",
  tech_relevance: "unclear",
  market_scope: "unclear",
  market_scope_basis: "unknown",
  posting_date: "",
});

async function apiRequest<T>(fetcher: ApiFetch, url: string, init?: RequestInit): Promise<T> {
  const response = init ? await fetcher(url, init) : await fetcher(url);
  if (!response.ok) {
    let detail = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      // Keep the status-based message if the response is not JSON.
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export default function ReviewWorkspace({
  apiBaseUrl,
  queue = "development",
}: {
  apiBaseUrl: string;
  queue?: ReviewQueue;
}) {
  const apiFetch = useApiFetch();
  const [scope, setScope] = useState<Scope>(
    queue === "train_pool" ? "all" : "fallback",
  );
  const [status, setStatus] = useState<ReviewStatus | null>(null);
  const [labelled, setLabelled] = useState<LabelledSummary[]>([]);
  const [item, setItem] = useState<ReviewItem | null>(null);
  const [decision, setDecision] = useState<Decision | "">("");
  const [vacancies, setVacancies] = useState<VacancyDraft[]>([]);
  const [boundaryTarget, setBoundaryTarget] = useState<{
    role: number;
    field: Boundary;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<{ id: string; message: string } | null>(null);
  useEffect(() => {
    if (fieldError) document.getElementById(fieldError.id)?.focus();
  }, [fieldError]);

  function validationProps(id: string) {
    const invalid = fieldError?.id === id;
    return { id, "aria-invalid": invalid || undefined, "aria-describedby": invalid ? "review-field-error" : undefined };
  }
  function fieldMessage(id: string) {
    return fieldError?.id === id && (
      <p id="review-field-error" className="review-field-error" role="alert">{fieldError.message}</p>
    );
  }
  const [notice, setNotice] = useState<string | null>(null);
  const [proposalVersion, setProposalVersion] = useState<string | null>(null);
  const [boundariesConfirmed, setBoundariesConfirmed] = useState(false);
  const [proposalLoading, setProposalLoading] = useState(false);
  const proposalRequest = useRef<AbortController | null>(null);
  const baseline = useRef(
    JSON.stringify({ decision: "", vacancies: [], proposalVersion: null }),
  );
  const currentDraft = JSON.stringify({ decision, vacancies, proposalVersion });
  const draftRef = useRef(currentDraft);
  useEffect(() => {
    draftRef.current = currentDraft;
  }, [currentDraft]);
  useEffect(() => () => proposalRequest.current?.abort(), []);
  const dirty = !!item && baseline.current !== currentDraft;
  const confirmReview = useReviewConfirmation();
  useDraftProtection(dirty || saving);

  const displayItem = useCallback((next: ReviewItem | null) => {
    setFieldError(null);
    const nextVacancies =
      next?.label?.vacancies.map((role) => ({
        ...blankVacancy(),
        ...role,
        market_scope_basis:
          role.market_scope_basis === "legacy_unspecified"
            ? ("" as const)
            : (role.market_scope_basis ?? ""),
        start_line: String(role.start_line),
        end_line: String(role.end_line),
        posting_date: role.posting_date ?? "",
      })) ?? [];
    proposalRequest.current?.abort();
    setProposalLoading(false);
    setBoundariesConfirmed(false);
    setProposalVersion(next?.label?.boundary_proposal_version ?? null);
    baseline.current = JSON.stringify({
      decision:
        next?.label?.decision === "deferred"
          ? ""
          : (next?.label?.decision ?? ""),
      vacancies: nextVacancies,
      proposalVersion: next?.label?.boundary_proposal_version ?? null,
    });
    setItem(next);
    setBoundaryTarget(null);
    setDecision(
      next?.label?.decision === "deferred" ? "" : (next?.label?.decision ?? ""),
    );
    setVacancies(nextVacancies);
  }, []);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextStatus, nextLabelled, nextItem] = await Promise.all([
        apiRequest<ReviewStatus>(apiFetch,
          queueUrl(`${apiBaseUrl}/annotations/status`, queue),
        ),
        apiRequest<LabelledSummary[]>(apiFetch,
          queueUrl(`${apiBaseUrl}/annotations/labelled`, queue),
        ),
        apiRequest<ReviewItem | null>(apiFetch,
          queueUrl(`${apiBaseUrl}/annotations/next?stratum=${scope}`, queue),
        ),
      ]);
      setStatus(nextStatus);
      setLabelled(nextLabelled);
      displayItem(nextItem);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load review data.",
      );
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, apiFetch, displayItem, scope, queue]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const openSaved = async (messageKey: string) => {
    if (!messageKey) return;
    if (
      dirty &&
      !await confirmReview(
        "Discard unsaved email annotations and open another alert?",
      )
    )
      return;
    setError(null);
    setNotice(null);
    try {
      displayItem(
        await apiRequest<ReviewItem>(apiFetch,
          queueUrl(`${apiBaseUrl}/annotations/items/${messageKey}`, queue),
        ),
      );
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load saved label.",
      );
    }
  };

  const changeVacancy = (index: number, patch: Partial<VacancyDraft>) => {
    setFieldError(null);
    setBoundariesConfirmed(false);
    setVacancies((current) =>
      current.map((vacancy, position) =>
        position === index ? { ...vacancy, ...patch } : vacancy,
      ),
    );
  };

  const moveVacancy = (index: number, direction: -1 | 1) => {
    const destination = index + direction;
    if (
      saving ||
      proposalLoading ||
      destination < 0 ||
      destination >= vacancies.length
    )
      return;
    setFieldError(null);
    setBoundariesConfirmed(false);
    setVacancies((current) => {
      const reordered = [...current];
      [reordered[index], reordered[destination]] = [
        reordered[destination],
        reordered[index],
      ];
      return reordered;
    });
    setBoundaryTarget((current) => {
      if (!current) return null;
      if (current.role === index) return { ...current, role: destination };
      if (current.role === destination) return { ...current, role: index };
      return current;
    });
    setNotice(
      `Role ${index + 1} moved to position ${destination + 1}. Line ranges are unchanged.`,
    );
    setError(null);
  };

  const removeVacancy = (index: number) => {
    if (saving || proposalLoading) return;
    setFieldError(null);
    setBoundariesConfirmed(false);
    setVacancies((current) =>
      current.filter((_, position) => position !== index),
    );
    setBoundaryTarget((current) => {
      if (!current || current.role === index) return null;
      return current.role > index
        ? { ...current, role: current.role - 1 }
        : current;
    });
  };

  const prefillBoundaries = async () => {
    if (!item || queue !== "train_pool" || saving || proposalLoading) return;
    if (
      vacancies.length > 0 &&
      !await confirmReview(
        "Replace the current draft roles with unverified boundary proposals? Saved labels will not change until you save.", "Replace draft roles",
      )
    )
      return;
    const controller = new AbortController();
    proposalRequest.current?.abort();
    proposalRequest.current = controller;
    const draftAtRequest = currentDraft;
    setProposalLoading(true);
    setError(null);
    setNotice(null);
    try {
      const result = await apiRequest<BoundaryProposals>(apiFetch,
        queueUrl(
          `${apiBaseUrl}/annotations/items/${item.message_key}/boundary-proposals`,
          queue,
        ),
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      if (draftRef.current !== draftAtRequest)
        throw new Error(
          "Your draft changed while proposals loaded. Nothing was replaced; try again when ready.",
        );
      if (result.source_content_hash !== item.source_content_hash)
        throw new Error(
          "Proposals refer to a different source version. Reload this alert.",
        );
      if (result.state === "fallback" || result.proposals.length === 0) {
        setNotice(
          "No reliable heading pattern found. Add the role boundaries manually; the whole email has not been accepted as one job.",
        );
        return;
      }
      let previousEnd = 0;
      for (const role of result.proposals) {
        if (
          !Number.isInteger(role.start_line) ||
          !Number.isInteger(role.end_line) ||
          role.start_line <= previousEnd ||
          role.end_line < role.start_line ||
          role.end_line > item.lines.length ||
          !role.title?.trim()
        )
          throw new Error(
            "Boundary proposals are invalid. Your draft was preserved; use manual boundaries.",
          );
        previousEnd = role.end_line;
      }
      if (!result.version)
        throw new Error(
          "Proposal version is missing. Your draft was preserved.",
        );
      setVacancies(
        result.proposals.map((role) => ({
          ...blankVacancy(),
          start_line: String(role.start_line),
          end_line: String(role.end_line),
          title: role.title,
        })),
      );
      setDecision("job_alert");
      setProposalVersion(result.version);
      setBoundariesConfirmed(false);
      setBoundaryTarget(null);
      setNotice(
        `${result.proposals.length} unverified role proposals loaded. Check every range, add missing roles, and choose technical relevance and scope before confirming.`,
      );
    } catch (caught) {
      if (!controller.signal.aborted)
        setError(
          caught instanceof Error
            ? caught.message
            : "Could not load proposals. Your draft was preserved.",
        );
    } finally {
      if (proposalRequest.current === controller) setProposalLoading(false);
    }
  };

  const selectLine = (lineNumber: number) => {
    if (!boundaryTarget) return;
    changeVacancy(boundaryTarget.role, {
      [boundaryTarget.field]: String(lineNumber),
    });
    setBoundaryTarget(null);
  };

  const save = async (overrideDecision?: "deferred") => {
    if (!item || saving || proposalLoading) return;
    setFieldError(null);
    setError(null);
    const chosen = overrideDecision ?? decision;
    if (!chosen) {
      setError("Choose a decision before saving.");
      return;
    }
    if (chosen === "job_alert" && vacancies.length === 0) {
      setError("Add at least one role before saving a job alert.");
      return;
    }
    if (chosen === "job_alert") {
      let previousEnd = 0;
      for (const [index, role] of vacancies.entries()) {
        const start = Number(role.start_line);
        const end = Number(role.end_line);
        if (!role.title.trim()) {
          setFieldError({ id: `title-${role.draft_id}`, message: `Role ${index + 1}: enter a title, or use “Unknown role”.` });
          return;
        }
        if (
          !Number.isInteger(start) ||
          !Number.isInteger(end) ||
          start < 1 ||
          end < start ||
          end > item.lines.length
        ) {
          const field = !Number.isInteger(start) || start < 1 || start > item.lines.length ? "start_line" : "end_line";
          setFieldError({ id: `${field}-${role.draft_id}`, message: `Role ${index + 1}: enter a valid first and last line between 1 and ${item.lines.length}.` });
          return;
        }
        if (start <= previousEnd) {
          setFieldError({ id: `start_line-${role.draft_id}`, message: `Role ${index + 1}: roles must follow the email’s line order without overlapping. Use Move up / Move down, or correct the line ranges.` });
          return;
        }
        previousEnd = end;
      }
    }
    if (chosen === "job_alert" && proposalVersion && !boundariesConfirmed) {
      setError(
        "Confirm all proposed boundaries and technical relevance before saving.",
      );
      return;
    }
    const missingBasis = chosen === "job_alert" && vacancies.find(
      (role) => role.market_scope !== "unclear" && !role.market_scope_basis,
    );
    if (missingBasis) {
      setFieldError({ id: `basis-${missingBasis.draft_id}`, message: "Choose the evidence basis for each known market scope." });
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(apiFetch,
        queueUrl(
          `${apiBaseUrl}/annotations/items/${item.message_key}/label${item.label ? "?replace=true" : ""}`,
          queue,
        ),
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision: chosen,
            review_method: proposalVersion ? "assisted" : "manual",
            boundary_proposal_version: proposalVersion,
            boundaries_confirmed: boundariesConfirmed,
            vacancies:
              chosen === "job_alert"
                ? vacancies.map((role) => ({
                    start_line: Number(role.start_line),
                    end_line: Number(role.end_line),
                    title: role.title.trim(),
                    tech_relevance: role.tech_relevance,
                    market_scope: role.market_scope,
                    market_scope_basis: role.market_scope_basis,
                    posting_date: role.posting_date || null,
                  }))
                : [],
          }),
        },
      );
      baseline.current = currentDraft;
      setNotice(chosen === "deferred" ? "Alert deferred." : "Label saved.");
      await loadQueue();
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not save label.",
      );
    } finally {
      setSaving(false);
    }
  };

  const pendingTotal = status
    ? Object.values(status.by_stratum).reduce(
        (sum, row) => sum + row.pending,
        0,
      )
    : 0;
  const labelledTotal = status
    ? Object.values(status.by_stratum).reduce(
        (sum, row) => sum + row.labelled,
        0,
      )
    : 0;
  const deferredTotal = status
    ? Object.values(status.by_stratum).reduce(
        (sum, row) => sum + row.deferred,
        0,
      )
    : 0;

  return (
    <section className="review" aria-label="Private alert review">
      <header className="review__header">
        <div>
          <h1>Review job alerts · {queueName(queue)}</h1>
          <p className="review__intro">
            {queue === "train_pool"
              ? "Load boundary proposals, correct their ranges, and confirm each role’s relevance. Nothing is saved automatically."
              : "Read the source independently. Proposed role titles and counts stay hidden while you label."}
          </p>
        </div>
        <ReviewProgress
          done={labelledTotal}
          total={status?.total}
          label="sampled alerts labelled"
          detail={
            <>
              {pendingTotal} pending
              {deferredTotal > 0 && <> · {deferredTotal} deferred</>}
            </>
          }
        />
      </header>

      <div className="review__toolbar">
        <ReviewField>
          Review queue
          <NativeSelect
            value={scope}
            onChange={async (event) => {
              const nextScope = event.target.value as Scope;
              if (
                !dirty ||
                await confirmReview(
                  "Discard unsaved email annotations and change queue?",
                )
              )
                setScope(nextScope);
            }}
          >
            <NativeSelectOption value="fallback">
              Fallback first
            </NativeSelectOption>
            <NativeSelectOption value="explicit_multi">
              Explicit multi-role
            </NativeSelectOption>
            <NativeSelectOption value="explicit_single">
              Explicit single-role
            </NativeSelectOption>
            <NativeSelectOption value="all">All remaining</NativeSelectOption>
          </NativeSelect>
        </ReviewField>
        <ReviewField>
          Revise a saved label
          <NativeSelect
            value={item?.label ? item.message_key : ""}
            onChange={(event) => void openSaved(event.target.value)}
          >
            <NativeSelectOption value="">Choose an alert…</NativeSelectOption>
            {labelled.map((row) => (
              <NativeSelectOption key={row.message_key} value={row.message_key}>
                #{row.source_message_index} · {row.source_year} · {row.decision}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </ReviewField>
        <Button
          variant="secondary"
          onClick={async () => {
            if (
              !dirty ||
              await confirmReview(
                "Discard unsaved email annotations and reload the queue?",
              )
            )
              void loadQueue();
          }}
          type="button"
        >
          Next unreviewed
        </Button>
      </div>

      {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
      {error && (
        <WorkspaceNotice error>
          {error}{" "}
          {error.includes("unavailable") &&
            "Start the local review backend to continue."}
        </WorkspaceNotice>
      )}
      {loading && <WorkspaceLoading>Loading review queue…</WorkspaceLoading>}
      {!loading && !error && !item && (
        <WorkspaceEmpty title="Queue review complete">
          No unreviewed alerts remain in this queue. Choose another queue or
          revise a saved label.
        </WorkspaceEmpty>
      )}

      {item && !loading && (
        <div className="review__columns">
          <article className="source-card">
            <div className="source-card__header">
              <h3>{item.subject || "Untitled alert"}</h3>
              <p>
                {item.sent_at
                  ? new Date(item.sent_at).toLocaleString()
                  : "Date unknown"}{" "}
                · {item.source_year}
              </p>
              {boundaryTarget && (
                <p className="source-card__hint">
                  Click a source line to set role {boundaryTarget.role + 1}{" "}
                  {boundaryTarget.field === "start_line" ? "start" : "end"}.
                </p>
              )}
            </div>
            <div
              className="source-card__lines"
              aria-label="Line-numbered source text"
            >
              {item.lines.map((line, index) => (
                <button
                  className={`source-line${boundaryTarget ? " source-line--selecting" : ""}`}
                  key={index}
                  onClick={() => selectLine(index + 1)}
                  type="button"
                  aria-label={`Source line ${index + 1}: ${line}`}
                >
                  <span className="source-line__number">{index + 1}</span>
                  <span className="source-line__text">{line || "\u00a0"}</span>
                </button>
              ))}
            </div>
          </article>

          <section className="label-card" aria-label="Your label">
            <div className="label-card__header">
              <h3>{item.label ? "Revise label" : "Label this alert"}</h3>
              <p>
                Mark distinct role blocks, not every repeated mention of a role.
              </p>
            </div>
            {queue === "train_pool" && (
              <div className="flex flex-col gap-3 p-5">
                <Button
                  variant="outline"
                  disabled={proposalLoading || saving}
                  onClick={() => void prefillBoundaries()}
                  type="button"
                >
                  {proposalLoading
                    ? "Loading boundary proposals…"
                    : "Prefill proposed boundaries"}
                </Button>
                <p className="role-card__hint">
                  Rule-based drafts may miss roles or include extra text.
                  Technical relevance, location evidence and dates remain your
                  decisions.
                </p>
              </div>
            )}
            <fieldset className="decision-fieldset">
              <legend>What does this email contain?</legend>
              {(
                [
                  ["job_alert", "One or more vacancies"],
                  ["not_job", "No actual vacancy"],
                  ["unclear", "Cannot determine"],
                ] as const
              ).map(([value, label]) => (
                <ReviewField key={value} className="decision-option">
                  <input
                    checked={decision === value}
                    name="decision"
                    onChange={() => {
                      setBoundariesConfirmed(false);
                      setDecision(value);
                      if (value === "job_alert" && vacancies.length === 0)
                        setVacancies([blankVacancy()]);
                    }}
                    type="radio"
                    value={value}
                  />
                  {label}
                </ReviewField>
              ))}
            </fieldset>

            {decision === "job_alert" && (
              <div className="roles">
                <div className="roles__heading">
                  <h4>Vacancies</h4>
                  <span>
                    {vacancies.length} role{vacancies.length === 1 ? "" : "s"}
                  </span>
                </div>
                <p className="role-card__hint">
                  Keep roles in the same order as the email. Add a missed role
                  below, then use Move up / Move down to place it correctly.
                </p>
                {vacancies.map((role, index) => (
                  <div className="role-card" key={role.draft_id}>
                    <div className="role-card__title">
                      <strong>Role {index + 1}</strong>
                      <div className="role-card__actions">
                        <Button
                          variant="outline"
                          size="sm"
                          type="button"
                          aria-label={`Move role ${index + 1} up`}
                          disabled={index === 0 || saving || proposalLoading}
                          onClick={() => moveVacancy(index, -1)}
                        >
                          <ArrowUpIcon data-icon="inline-start" />
                          Move up
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          type="button"
                          aria-label={`Move role ${index + 1} down`}
                          disabled={
                            index === vacancies.length - 1 ||
                            saving ||
                            proposalLoading
                          }
                          onClick={() => moveVacancy(index, 1)}
                        >
                          <ArrowDownIcon data-icon="inline-start" />
                          Move down
                        </Button>
                        <Button
                          variant="destructive"
                          size="sm"
                          onClick={() => removeVacancy(index)}
                          disabled={saving || proposalLoading}
                          type="button"
                        >
                          Remove
                        </Button>
                      </div>
                    </div>
                    <ReviewField>
                      Role title
                      <Input
                        {...validationProps(`title-${role.draft_id}`)}
                        value={role.title}
                        onChange={(event) =>
                          changeVacancy(index, { title: event.target.value })
                        }
                        placeholder="As stated in the alert"
                      />
                    </ReviewField>
                    {fieldMessage(`title-${role.draft_id}`)}
                    <p className="role-card__hint">
                      If no title is stated, use “Unknown role”.
                    </p>
                    <div className="role-card__range">
                      {(["start_line", "end_line"] as const).map((field) => (
                        <ReviewField key={field}>
                          {field === "start_line" ? "First line" : "Last line"}
                          <div className="line-picker">
                            <Input
                              min={1}
                              max={item.lines.length}
                              type="number"
                              {...validationProps(`${field}-${role.draft_id}`)}
                              value={role[field]}
                              onChange={(event) =>
                                changeVacancy(index, {
                                  [field]: event.target.value,
                                })
                              }
                            />
                            <button
                              className={
                                boundaryTarget?.role === index &&
                                boundaryTarget.field === field
                                  ? "line-picker__active"
                                  : ""
                              }
                              onClick={() =>
                                setBoundaryTarget({ role: index, field })
                              }
                              type="button"
                            >
                              Pick
                            </button>
                          </div>
                        </ReviewField>
                      ))}
                    </div>
                    {fieldMessage(`start_line-${role.draft_id}`)}
                    {fieldMessage(`end_line-${role.draft_id}`)}
                    <ReviewField>
                      Tech relevance
                      <NativeSelect
                        value={role.tech_relevance}
                        onChange={(event) =>
                          changeVacancy(index, {
                            tech_relevance: event.target
                              .value as VacancyDraft["tech_relevance"],
                          })
                        }
                      >
                        <NativeSelectOption value="unclear">
                          Unclear
                        </NativeSelectOption>
                        <NativeSelectOption value="yes">Yes</NativeSelectOption>
                        <NativeSelectOption value="no">No</NativeSelectOption>
                      </NativeSelect>
                    </ReviewField>
                    <ReviewField>
                      Market scope
                      <NativeSelect
                        value={role.market_scope}
                        onChange={(event) => {
                          const nextScope = event.target
                            .value as VacancyDraft["market_scope"];
                          changeVacancy(index, {
                            market_scope: nextScope,
                            market_scope_basis:
                              nextScope === "unclear" ? "unknown" : "",
                          });
                        }}
                      >
                        <NativeSelectOption value="unclear">
                          Unclear
                        </NativeSelectOption>
                        <NativeSelectOption value="kenya">
                          Kenya
                        </NativeSelectOption>
                        <NativeSelectOption value="remote_eligible">
                          Remote, open to Kenya
                        </NativeSelectOption>
                        <NativeSelectOption value="outside_kenya">
                          Outside Kenya
                        </NativeSelectOption>
                      </NativeSelect>
                    </ReviewField>
                    {role.market_scope !== "unclear" && (
                      <ReviewField>
                        Why is that scope assigned?
                        <NativeSelect
                          {...validationProps(`basis-${role.draft_id}`)}
                          value={role.market_scope_basis}
                          onChange={(event) =>
                            changeVacancy(index, {
                              market_scope_basis: event.target
                                .value as MarketBasis,
                            })
                          }
                        >
                          <NativeSelectOption value="">
                            Choose evidence…
                          </NativeSelectOption>
                          <NativeSelectOption value="explicit_in_role">
                            Stated in this role
                          </NativeSelectOption>
                          <NativeSelectOption value="explicit_in_alert">
                            Stated elsewhere in the email
                          </NativeSelectOption>
                          {role.market_scope === "kenya" && (
                            <NativeSelectOption value="source_curation">
                              Inferred from university curation
                            </NativeSelectOption>
                          )}
                        </NativeSelect>
                      </ReviewField>
                    )}
                    {fieldMessage(`basis-${role.draft_id}`)}
                    {role.market_scope_basis === "source_curation" && (
                      <p className="role-card__hint">
                        This marks Kenyan relevance, not a verified work
                        location.
                      </p>
                    )}
                    <ReviewField>
                      Explicit posting date{" "}
                      <span className="optional">optional</span>
                      <Input
                        type="date"
                        value={role.posting_date}
                        onChange={(event) =>
                          changeVacancy(index, {
                            posting_date: event.target.value,
                          })
                        }
                      />
                    </ReviewField>
                  </div>
                ))}
                <Button
                  variant="outline"
                  onClick={() => {
                    setBoundariesConfirmed(false);
                    setVacancies((current) => [...current, blankVacancy()]);
                  }}
                  type="button"
                >
                  + Add another role
                </Button>
              </div>
            )}

            {proposalVersion && decision === "job_alert" && (
              <div className="p-5">
                <ReviewField className="decision-option">
                  <input
                    type="checkbox"
                    checked={boundariesConfirmed}
                    onChange={(event) =>
                      setBoundariesConfirmed(event.target.checked)
                    }
                  />
                  I checked all boundaries, missing roles and technical
                  relevance.
                </ReviewField>
                <p className="role-card__hint">
                  Editing any role clears this confirmation. This label will be
                  recorded as assisted review.
                </p>
              </div>
            )}

            <div className="label-card__actions">
              <Button
                variant="default"
                disabled={
                  saving ||
                  proposalLoading ||
                  !decision ||
                  (!!proposalVersion &&
                    decision === "job_alert" &&
                    !boundariesConfirmed)
                }
                onClick={() => void save()}
                type="button"
              >
                {saving
                  ? "Saving…"
                  : item.label
                    ? "Save revision"
                    : "Save label & next"}
              </Button>
              <Button
                variant="secondary"
                disabled={saving || proposalLoading}
                onClick={() => void save("deferred")}
                type="button"
              >
                Defer for later
              </Button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
