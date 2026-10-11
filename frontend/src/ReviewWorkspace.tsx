import { Button } from "@/components/ui/button";
import { ReviewField } from "./components/ReviewField";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { Input } from "@/components/ui/input";
import { useCallback, useEffect, useRef, useState } from "react";
import { useDraftProtection } from "./draftProtection";
import {
  WorkspaceEmpty,
  WorkspaceLoading,
  WorkspaceNotice,
} from "./components/WorkspaceFeedback";
import { queueName, queueUrl, type ReviewQueue } from "./reviewQueue";

type Decision = "job_alert" | "not_job" | "unclear";
type Scope = "fallback" | "explicit_multi" | "explicit_single" | "all";
type Boundary = "start_line" | "end_line";
type MarketBasis =
  "explicit_in_role" | "explicit_in_alert" | "source_curation" | "unknown" | "";

interface VacancyDraft {
  start_line: string;
  end_line: string;
  title: string;
  tech_relevance: "yes" | "no" | "unclear";
  market_scope: "kenya" | "remote_eligible" | "outside_kenya" | "unclear";
  market_scope_basis: MarketBasis;
  posting_date: string;
}

interface SavedLabel {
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

const blankVacancy = (): VacancyDraft => ({
  start_line: "",
  end_line: "",
  title: "",
  tech_relevance: "unclear",
  market_scope: "unclear",
  market_scope_basis: "unknown",
  posting_date: "",
});

async function apiRequest<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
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
  const [notice, setNotice] = useState<string | null>(null);
  const baseline = useRef(JSON.stringify({ decision: "", vacancies: [] }));
  const currentDraft = JSON.stringify({ decision, vacancies });
  const dirty = !!item && baseline.current !== currentDraft;
  useDraftProtection(dirty || saving);

  const displayItem = useCallback((next: ReviewItem | null) => {
    baseline.current = JSON.stringify({
      decision:
        next?.label?.decision === "deferred"
          ? ""
          : (next?.label?.decision ?? ""),
      vacancies:
        next?.label?.vacancies.map((role) => ({
          ...role,
          market_scope_basis:
            role.market_scope_basis === "legacy_unspecified"
              ? ""
              : (role.market_scope_basis ?? ""),
          start_line: String(role.start_line),
          end_line: String(role.end_line),
          posting_date: role.posting_date ?? "",
        })) ?? [],
    });
    setItem(next);
    setBoundaryTarget(null);
    setDecision(
      next?.label?.decision === "deferred" ? "" : (next?.label?.decision ?? ""),
    );
    setVacancies(
      next?.label?.vacancies.map((role) => ({
        ...role,
        market_scope_basis:
          role.market_scope_basis === "legacy_unspecified"
            ? ""
            : (role.market_scope_basis ?? ""),
        start_line: String(role.start_line),
        end_line: String(role.end_line),
        posting_date: role.posting_date ?? "",
      })) ?? [],
    );
  }, []);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextStatus, nextLabelled, nextItem] = await Promise.all([
        apiRequest<ReviewStatus>(
          queueUrl(`${apiBaseUrl}/annotations/status`, queue),
        ),
        apiRequest<LabelledSummary[]>(
          queueUrl(`${apiBaseUrl}/annotations/labelled`, queue),
        ),
        apiRequest<ReviewItem | null>(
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
  }, [apiBaseUrl, displayItem, scope, queue]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const openSaved = async (messageKey: string) => {
    if (!messageKey) return;
    if (
      dirty &&
      !window.confirm(
        "Discard unsaved email annotations and open another alert?",
      )
    )
      return;
    setError(null);
    setNotice(null);
    try {
      displayItem(
        await apiRequest<ReviewItem>(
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
    setVacancies((current) =>
      current.map((vacancy, position) =>
        position === index ? { ...vacancy, ...patch } : vacancy,
      ),
    );
  };

  const selectLine = (lineNumber: number) => {
    if (!boundaryTarget) return;
    changeVacancy(boundaryTarget.role, {
      [boundaryTarget.field]: String(lineNumber),
    });
    setBoundaryTarget(null);
  };

  const save = async (overrideDecision?: "deferred") => {
    if (!item || saving) return;
    const chosen = overrideDecision ?? decision;
    if (!chosen) {
      setError("Choose a decision before saving.");
      return;
    }
    if (chosen === "job_alert" && vacancies.length === 0) {
      setError("Add at least one role before saving a job alert.");
      return;
    }
    if (
      chosen === "job_alert" &&
      vacancies.some(
        (role) => role.market_scope !== "unclear" && !role.market_scope_basis,
      )
    ) {
      setError("Choose the evidence basis for each known market scope.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(
        queueUrl(
          `${apiBaseUrl}/annotations/items/${item.message_key}/label${item.label ? "?replace=true" : ""}`,
          queue,
        ),
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision: chosen,
            vacancies:
              chosen === "job_alert"
                ? vacancies.map((role) => ({
                    ...role,
                    start_line: Number(role.start_line),
                    end_line: Number(role.end_line),
                    title: role.title.trim(),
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
            Read the source independently. Proposed role titles and counts stay
            hidden while you label.
          </p>
        </div>
        <div className="review__progress" aria-live="polite">
          <strong>{labelledTotal}</strong> labelled ·{" "}
          <strong>{pendingTotal}</strong> pending
          {deferredTotal > 0 && (
            <>
              {" "}
              · <strong>{deferredTotal}</strong> deferred
            </>
          )}
          <span>of {status?.total ?? "–"} sampled alerts</span>
        </div>
      </header>

      <div className="review__toolbar">
        <ReviewField>
          Review queue
          <NativeSelect
            value={scope}
            onChange={(event) => {
              if (
                !dirty ||
                window.confirm(
                  "Discard unsaved email annotations and change queue?",
                )
              )
                setScope(event.target.value as Scope);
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
          onClick={() => {
            if (
              !dirty ||
              window.confirm(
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
                {vacancies.map((role, index) => (
                  <div className="role-card" key={index}>
                    <div className="role-card__title">
                      <strong>Role {index + 1}</strong>
                      <Button
                        variant="link"
                        size="sm"
                        onClick={() =>
                          setVacancies((current) =>
                            current.filter((_, position) => position !== index),
                          )
                        }
                        type="button"
                      >
                        Remove
                      </Button>
                    </div>
                    <ReviewField>
                      Role title
                      <Input
                        value={role.title}
                        onChange={(event) =>
                          changeVacancy(index, { title: event.target.value })
                        }
                        placeholder="As stated in the alert"
                      />
                    </ReviewField>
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
                  onClick={() =>
                    setVacancies((current) => [...current, blankVacancy()])
                  }
                  type="button"
                >
                  + Add another role
                </Button>
              </div>
            )}

            <div className="label-card__actions">
              <Button
                variant="default"
                disabled={saving || !decision}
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
                disabled={saving}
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
