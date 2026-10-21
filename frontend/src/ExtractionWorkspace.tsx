import { Button } from "@/components/ui/button";
import { ReviewField } from "./components/ReviewField";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { useEffect, useRef, useState } from "react";
import {
  WorkspaceEmpty,
  WorkspaceLoading,
  WorkspaceNotice,
} from "./components/WorkspaceFeedback";
import { useApiFetch, type ApiFetch } from "./authApi";

type Method = "dictionary" | "gliner" | "hybrid";
interface VacancySummary {
  vacancy_key: string;
  title: string;
  partition: string;
}
interface Vacancy extends VacancySummary {
  description_text: string;
  observed_at: string | null;
  posting_date: string | null;
  source_message_index: number;
  source_start_line: number;
  source_end_line: number;
  source_text_hash: string;
}
interface Mention {
  start_char: number;
  end_char: number;
  surface: string;
  skill_id: string | null;
  model_score: number | null;
  origin: string;
}
interface Run {
  run_id: string;
  vacancy_key: string;
  method: Method;
  created_at: string;
  taxonomy_version: string;
  model_id: string | null;
  model_revision: string | null;
  source_text_hash: string;
  latency_ms: number;
  mentions: Mention[];
}

async function read<T>(fetcher: ApiFetch, url: string, init: RequestInit): Promise<T> {
  const response = init ? await fetcher(url, init) : await fetcher(url);
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(
      typeof payload?.detail === "string"
        ? payload.detail
        : `Request failed (${response.status}). Check the local API and retry.`,
    );
  }
  return response.json() as Promise<T>;
}

export default function ExtractionWorkspace({
  apiBaseUrl,
}: {
  apiBaseUrl: string;
}) {
  const apiFetch = useApiFetch();
  const [items, setItems] = useState<VacancySummary[]>([]);
  const [key, setKey] = useState("");
  const [vacancy, setVacancy] = useState<Vacancy | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [runId, setRunId] = useState("");
  const [method, setMethod] = useState<Method>("dictionary");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const running = useRef<AbortController | null>(null);
  const run = runs.find((row) => row.run_id === runId) ?? null;
  const safeRun =
    run?.source_text_hash === vacancy?.source_text_hash ? run : null;

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      setLoading(true);
      setError("");
      try {
        const collected: VacancySummary[] = [];
        let offset: number | null = 0;
        while (offset !== null) {
          const page: { items: VacancySummary[]; next_offset: number | null } =
            await read(apiFetch,
              `${apiBaseUrl}/workflow/vacancies?limit=100&offset=${offset}`,
              { signal: controller.signal },
            );
          collected.push(...page.items);
          offset = page.next_offset;
        }
        if (controller.signal.aborted) return;
        setItems(collected);
        setKey((previous) =>
          collected.some((item) => item.vacancy_key === previous)
            ? previous
            : (collected[0]?.vacancy_key ?? ""),
        );
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [apiBaseUrl, apiFetch, retry]);

  useEffect(() => {
    const controller = new AbortController();
    setVacancy(null);
    setRuns([]);
    setRunId("");
    setSelected(null);
    if (key)
      void (async () => {
        setError("");
        try {
          const [item, history] = await Promise.all([
            read<Vacancy>(apiFetch, `${apiBaseUrl}/workflow/vacancies/${key}`, {
              signal: controller.signal,
            }),
            read<{ items: Run[] }>(apiFetch,
              `${apiBaseUrl}/workflow/vacancies/${key}/runs`,
              { signal: controller.signal },
            ),
          ]);
          if (controller.signal.aborted) return;
          setVacancy(item);
          setRuns(history.items);
          setRunId(history.items[0]?.run_id ?? "");
        } catch (cause) {
          if (!controller.signal.aborted) setError((cause as Error).message);
        }
      })();
    return () => controller.abort();
  }, [apiBaseUrl, apiFetch, key, retry]);

  useEffect(() => () => running.current?.abort(), []);

  async function generate() {
    if (!vacancy || running.current) return;
    const controller = new AbortController();
    running.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = await read<Run>(apiFetch,
        `${apiBaseUrl}/workflow/vacancies/${key}/runs`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ method, threshold: 0.4 }),
          signal: controller.signal,
        },
      );
      if (controller.signal.aborted) return;
      setRuns((previous) => [result, ...previous]);
      setRunId(result.run_id);
      setSelected(null);
    } catch (cause) {
      if (!controller.signal.aborted) setError((cause as Error).message);
    } finally {
      running.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const source = Array.from(vacancy?.description_text ?? "");
  const focused = selected === null ? null : safeRun?.mentions[selected];

  return (
    <section className="review extraction-workspace">
      <header className="review__header">
        <h1>Vacancy skill extraction</h1>
        <p>
          Run local baselines on verified tech roles. Saved predictions never
          change your human labels.
        </p>
      </header>
      {error && (
        <WorkspaceNotice error>
          <p>{error}</p>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => setRetry((v) => v + 1)}
          >
            Reload data
          </Button>
        </WorkspaceNotice>
      )}
      {loading && (
        <WorkspaceLoading>Loading verified vacancies…</WorkspaceLoading>
      )}
      {!loading && !error && items.length === 0 && (
        <WorkspaceEmpty title="No imported tech vacancies yet">
          <p>
            Start the database, then run <code>make migrate</code> and{" "}
            <code>make import-vacancies</code>. Only verified, non-duplicate
            tech roles enter this workspace.
          </p>
        </WorkspaceEmpty>
      )}
      {items.length > 0 && (
        <>
          <div className="extraction-controls">
            <ReviewField>
              Verified vacancy
              <NativeSelect
                value={key}
                disabled={busy}
                onChange={(event) => setKey(event.target.value)}
              >
                {items.map((item) => (
                  <NativeSelectOption
                    key={item.vacancy_key}
                    value={item.vacancy_key}
                  >
                    {item.title} · {item.partition}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </ReviewField>
            <ReviewField>
              Extraction method
              <NativeSelect
                value={method}
                disabled={busy}
                onChange={(event) => setMethod(event.target.value as Method)}
              >
                <NativeSelectOption value="dictionary">
                  Dictionary baseline
                </NativeSelectOption>
                <NativeSelectOption value="gliner">
                  Pretrained GLiNER
                </NativeSelectOption>
                <NativeSelectOption value="hybrid">
                  Hybrid: GLiNER + dictionary
                </NativeSelectOption>
              </NativeSelect>
            </ReviewField>
            <Button
              variant="default"
              onClick={() => void generate()}
              disabled={busy || !vacancy}
            >
              {busy ? "Extracting skills…" : "Run extraction"}
            </Button>
          </div>
          {busy && (
            <p role="status">
              Running locally on CPU. The first model run also loads the
              checkpoint; this may take a few minutes.
            </p>
          )}
          {!vacancy && !error && (
            <p role="status">Loading source and saved runs…</p>
          )}
          {vacancy && (
            <div className="extraction-columns">
              <section className="source-card">
                <h2>Source evidence</h2>
                <p className="workflow-meta">
                  Email #{vacancy.source_message_index} · lines{" "}
                  {vacancy.source_start_line}–{vacancy.source_end_line}
                  <br />
                  Observed: {vacancy.observed_at ?? "Unknown"}
                  <br />
                  Posting date:{" "}
                  {vacancy.posting_date ??
                    "Unknown — not inferred from email date"}
                </p>
                <div
                  className="extraction-source"
                  tabIndex={0}
                  aria-label="Vacancy source text"
                >
                  {focused ? (
                    <>
                      {source.slice(0, focused.start_char).join("")}
                      <mark id="selected-evidence">
                        {source
                          .slice(focused.start_char, focused.end_char)
                          .join("")}
                      </mark>
                      {source.slice(focused.end_char).join("")}
                    </>
                  ) : (
                    vacancy.description_text
                  )}
                </div>
              </section>
              <section className="label-card extraction-results">
                <h2>Saved predictions</h2>
                <p className="workflow-note">
                  Unverified suggestions, not human labels. Scores are not
                  accuracy probabilities; requirement strength is not inferred.
                  Do not use this screen while collecting blind evaluation
                  labels.
                </p>
                {runs.length > 0 && (
                  <ReviewField>
                    Saved run (latest 20)
                    <NativeSelect
                      value={runId}
                      onChange={(event) => {
                        setRunId(event.target.value);
                        setSelected(null);
                      }}
                    >
                      {runs.map((row) => (
                        <NativeSelectOption key={row.run_id} value={row.run_id}>
                          {row.method} ·{" "}
                          {new Date(row.created_at).toLocaleString()}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </ReviewField>
                )}
                {run && !safeRun && (
                  <p role="alert">
                    This run belongs to a different source version. Its
                    predictions are hidden.
                  </p>
                )}
                {!run && (
                  <p>
                    Choose a method and run extraction. Results will be stored
                    with their source and model versions.
                  </p>
                )}
                {safeRun && (
                  <>
                    <dl className="extraction-details">
                      <dt>Taxonomy</dt>
                      <dd>{safeRun.taxonomy_version}</dd>
                      <dt>Model</dt>
                      <dd>{safeRun.model_id ?? "Local dictionary only"}</dd>
                      {safeRun.model_revision && (
                        <>
                          <dt>Revision</dt>
                          <dd>{safeRun.model_revision}</dd>
                        </>
                      )}
                      <dt>Run time</dt>
                      <dd>{(safeRun.latency_ms / 1000).toFixed(2)} s</dd>
                    </dl>
                    <p role="status">
                      {safeRun.mentions.length} skill mentions saved. Select a
                      mention to inspect its evidence.
                    </p>
                    {safeRun.mentions.length === 0 && (
                      <p>
                        No explicit skills detected by this method. This is a
                        valid result, not proof that the role needs no skills.
                      </p>
                    )}
                    <ul className="extraction-mentions">
                      {safeRun.mentions.map((mention, index) => (
                        <li key={`${mention.start_char}-${mention.end_char}`}>
                          <button
                            aria-label={`Inspect ${mention.surface} source evidence`}
                            aria-pressed={selected === index}
                            onClick={() => {
                              setSelected(index);
                              requestAnimationFrame(() =>
                                document
                                  .getElementById("selected-evidence")
                                  ?.scrollIntoView?.({
                                    block: "nearest",
                                    behavior: "auto",
                                  }),
                              );
                            }}
                          >
                            <strong>{mention.surface}</strong>
                            <span>
                              {mention.skill_id ??
                                "Unmapped — needs vocabulary review"}
                            </span>
                            <small>
                              {mention.origin === "taxonomy_match"
                                ? "Dictionary match"
                                : `Model score: ${mention.model_score?.toFixed(3)}`}{" "}
                              ·{" "}
                              <span className="data-offset">
                                [{mention.start_char}, {mention.end_char})
                              </span>
                            </small>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </section>
            </div>
          )}
        </>
      )}
    </section>
  );
}
