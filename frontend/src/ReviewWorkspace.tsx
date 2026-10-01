import { useCallback, useEffect, useState } from "react";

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
}: {
  apiBaseUrl: string;
}) {
  const [scope, setScope] = useState<Scope>("fallback");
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

  const displayItem = useCallback((next: ReviewItem | null) => {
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
        apiRequest<ReviewStatus>(`${apiBaseUrl}/annotations/status`),
        apiRequest<LabelledSummary[]>(`${apiBaseUrl}/annotations/labelled`),
        apiRequest<ReviewItem | null>(
          `${apiBaseUrl}/annotations/next?stratum=${scope}`,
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
  }, [apiBaseUrl, displayItem, scope]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const openSaved = async (messageKey: string) => {
    if (!messageKey) return;
    setError(null);
    setNotice(null);
    try {
      displayItem(
        await apiRequest<ReviewItem>(
          `${apiBaseUrl}/annotations/items/${messageKey}`,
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
        `${apiBaseUrl}/annotations/items/${item.message_key}/label${item.label ? "?replace=true" : ""}`,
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
          <p className="eyebrow">Local annotation workspace</p>
          <h2>Review job alerts</h2>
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
        <label>
          Review queue
          <select
            value={scope}
            onChange={(event) => setScope(event.target.value as Scope)}
          >
            <option value="fallback">Fallback first</option>
            <option value="explicit_multi">Explicit multi-role</option>
            <option value="explicit_single">Explicit single-role</option>
            <option value="all">All remaining</option>
          </select>
        </label>
        <label>
          Revise a saved label
          <select
            value={item?.label ? item.message_key : ""}
            onChange={(event) => void openSaved(event.target.value)}
          >
            <option value="">Choose an alert…</option>
            {labelled.map((row) => (
              <option key={row.message_key} value={row.message_key}>
                #{row.source_message_index} · {row.source_year} · {row.decision}
              </option>
            ))}
          </select>
        </label>
        <button
          className="button button--quiet"
          onClick={() => void loadQueue()}
          type="button"
        >
          Next unreviewed
        </button>
      </div>

      {notice && (
        <p className="review__notice" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="review__error" role="alert">
          {error}{" "}
          {error.includes("unavailable") &&
            "Start the local review backend to continue."}
        </p>
      )}
      {loading && <p className="review__empty">Loading review queue…</p>}
      {!loading && !error && !item && (
        <p className="review__empty">
          No unreviewed alerts remain in this queue. Choose another queue or
          revise a saved label.
        </p>
      )}

      {item && !loading && (
        <div className="review__columns">
          <article className="source-card">
            <div className="source-card__header">
              <p className="eyebrow">
                Source email #{item.source_message_index}
              </p>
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
              <p className="eyebrow">Your independent judgement</p>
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
                <label key={value} className="decision-option">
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
                </label>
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
                      <button
                        className="text-button"
                        onClick={() =>
                          setVacancies((current) =>
                            current.filter((_, position) => position !== index),
                          )
                        }
                        type="button"
                      >
                        Remove
                      </button>
                    </div>
                    <label>
                      Role title
                      <input
                        value={role.title}
                        onChange={(event) =>
                          changeVacancy(index, { title: event.target.value })
                        }
                        placeholder="As stated in the alert"
                      />
                    </label>
                    <p className="role-card__hint">
                      If no title is stated, use “Unknown role”.
                    </p>
                    <div className="role-card__range">
                      {(["start_line", "end_line"] as const).map((field) => (
                        <label key={field}>
                          {field === "start_line" ? "First line" : "Last line"}
                          <div className="line-picker">
                            <input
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
                        </label>
                      ))}
                    </div>
                    <label>
                      Tech relevance
                      <select
                        value={role.tech_relevance}
                        onChange={(event) =>
                          changeVacancy(index, {
                            tech_relevance: event.target
                              .value as VacancyDraft["tech_relevance"],
                          })
                        }
                      >
                        <option value="unclear">Unclear</option>
                        <option value="yes">Yes</option>
                        <option value="no">No</option>
                      </select>
                    </label>
                    <label>
                      Market scope
                      <select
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
                        <option value="unclear">Unclear</option>
                        <option value="kenya">Kenya</option>
                        <option value="remote_eligible">
                          Remote, open to Kenya
                        </option>
                        <option value="outside_kenya">Outside Kenya</option>
                      </select>
                    </label>
                    {role.market_scope !== "unclear" && (
                      <label>
                        Why is that scope assigned?
                        <select
                          value={role.market_scope_basis}
                          onChange={(event) =>
                            changeVacancy(index, {
                              market_scope_basis: event.target
                                .value as MarketBasis,
                            })
                          }
                        >
                          <option value="">Choose evidence…</option>
                          <option value="explicit_in_role">
                            Stated in this role
                          </option>
                          <option value="explicit_in_alert">
                            Stated elsewhere in the email
                          </option>
                          {role.market_scope === "kenya" && (
                            <option value="source_curation">
                              Inferred from university curation
                            </option>
                          )}
                        </select>
                      </label>
                    )}
                    {role.market_scope_basis === "source_curation" && (
                      <p className="role-card__hint">
                        This marks Kenyan relevance, not a verified work
                        location.
                      </p>
                    )}
                    <label>
                      Explicit posting date{" "}
                      <span className="optional">optional</span>
                      <input
                        type="date"
                        value={role.posting_date}
                        onChange={(event) =>
                          changeVacancy(index, {
                            posting_date: event.target.value,
                          })
                        }
                      />
                    </label>
                  </div>
                ))}
                <button
                  className="button button--outline"
                  onClick={() =>
                    setVacancies((current) => [...current, blankVacancy()])
                  }
                  type="button"
                >
                  + Add another role
                </button>
              </div>
            )}

            <div className="label-card__actions">
              <button
                className="button button--primary"
                disabled={saving || !decision}
                onClick={() => void save()}
                type="button"
              >
                {saving
                  ? "Saving…"
                  : item.label
                    ? "Save revision"
                    : "Save label & next"}
              </button>
              <button
                className="button button--quiet"
                disabled={saving}
                onClick={() => void save("deferred")}
                type="button"
              >
                Defer for later
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
