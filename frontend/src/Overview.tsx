import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, LockKeyhole, RefreshCw } from "lucide-react";
import { apiBaseUrl } from "./DashboardLayout";
import { queueUrl } from "./reviewQueue";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useApiFetch } from "./authApi";
import { ProgressMeter } from "./components/ReviewProgress";

type Counts = {
  total: number;
  complete: number;
  pending: number;
  deferred: number;
};
type Row = {
  name: string;
  detail: string;
  path: string;
  url: string;
  kind: "emails" | "skills";
  counts?: Counts;
  error?: string;
};
const rows: Row[] = [
  {
    name: "Development emails",
    detail: "Independent role-boundary review",
    path: "/development/emails",
    url: queueUrl(`${apiBaseUrl}/annotations/status`, "development"),
    kind: "emails",
  },
  {
    name: "Development skills",
    detail: "Verified technical-role annotations",
    path: "/development/skills",
    url: queueUrl(`${apiBaseUrl}/skill-annotations/status`, "development"),
    kind: "skills",
  },
  {
    name: "Training emails",
    detail: "Separate training-pool review",
    path: "/training/emails",
    url: queueUrl(`${apiBaseUrl}/annotations/status`, "train_pool"),
    kind: "emails",
  },
  {
    name: "Training skills",
    detail: "Labels for the first training experiment",
    path: "/training/skills",
    url: queueUrl(`${apiBaseUrl}/skill-annotations/status`, "train_pool"),
    kind: "skills",
  },
];

function parseCounts(payload: unknown, kind: Row["kind"]): Counts {
  if (!payload || typeof payload !== "object")
    throw new Error("Invalid queue response");
  const data = payload as Record<string, unknown>;
  const count = (value: unknown) => {
    if (typeof value !== "number" || !Number.isInteger(value) || value < 0)
      throw new Error("Invalid queue counts");
    return value;
  };
  if (kind === "skills")
    return {
      total: count(data.total),
      complete: count(data.annotated) + count(data.no_explicit_skills),
      pending: count(data.pending),
      deferred: count(data.deferred),
    };
  if (!data.by_stratum || typeof data.by_stratum !== "object")
    throw new Error("Invalid email counts");
  const strata = Object.values(
    data.by_stratum as Record<string, Record<string, unknown>>,
  );
  return {
    total: count(data.total),
    complete: strata.reduce((n, s) => n + count(s.labelled), 0),
    pending: strata.reduce((n, s) => n + count(s.pending), 0),
    deferred: strata.reduce((n, s) => n + count(s.deferred), 0),
  };
}

export default function Overview({ basePath = "/" }: { basePath?: string }) {
  const apiFetch = useApiFetch();
  const adminPath = (path: string) => `${basePath === "/" ? "" : basePath}${path}`;
  const [queues, setQueues] = useState<Row[]>(rows);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    void Promise.all(
      rows.map(async (row) => {
        try {
          const response = await apiFetch(row.url, { signal: controller.signal });
          if (!response.ok)
            throw new Error(
              `Queue unavailable (${response.status}). Check the local review API.`,
            );
          return {
            ...row,
            counts: parseCounts(await response.json(), row.kind),
          };
        } catch (error) {
          return {
            ...row,
            error: error instanceof Error ? error.message : "Queue unavailable",
          };
        }
      }),
    ).then((result) => {
      if (!controller.signal.aborted) {
        setQueues(result);
        setLoading(false);
      }
    });
    return () => controller.abort();
  }, [apiFetch, refresh]);
  const trainingEmails = queues[2]?.counts;
  const trainingSkills = queues[3]?.counts;
  const action = loading
    ? {
        title: "Checking your review queues…",
        description:
          "Loading live progress before recommending your next task.",
        path: null,
      }
    : !trainingEmails || !trainingSkills
      ? {
          title: "Review progress is unavailable",
          description:
            "Check the queue errors below and refresh progress when the local API is available.",
          path: null,
        }
      : trainingEmails &&
          (trainingEmails.pending > 0 || trainingEmails.deferred > 0)
        ? {
            title: "Continue training-email review",
            description:
              "Verify distinct role boundaries and technical relevance. These labels remain separate from development.",
            path: "/training/emails",
          }
        : !loading &&
            trainingSkills &&
            (trainingSkills.pending > 0 || trainingSkills.deferred > 0)
          ? {
              title: "Continue training-skill annotation",
              description:
                "Review exact skill phrases in verified training roles. Automatic suggestions are not ground truth.",
              path: "/training/skills",
            }
          : {
              title: "Prepare the next training batch",
              description:
                "Start with training-email review, then build the canonical dataset before annotating its technical skills.",
              path: "/training/emails",
            };
  return (
    <section aria-label="Development overview">
      <header className="overview-heading">
        <div>
          <h1>Development overview</h1>
          <p className="page-description">
            Prepare verified job data and inspect local skill extraction for the
            Kenyan technology labour market.
          </p>
        </div>
        <Button
          variant="outline"
          disabled={loading}
          onClick={() => setRefresh((value) => value + 1)}
        >
          <RefreshCw data-icon="inline-start" />
          {loading ? "Refreshing…" : "Refresh progress"}
        </Button>
      </header>
      <section className="overview-action" aria-label="Next recommended task">
        <div>
          <h2>{action.title}</h2>
          <p>{action.description}</p>
        </div>
        {action.path && (
          <Button
            render={<Link to={adminPath(action.path)} />}
            nativeButton={false}
            role="link"
          >
            Open training review
            <ArrowRight data-icon="inline-end" />
          </Button>
        )}
      </section>
      <section className="queue-section" aria-label="Live review progress">
        <h2>Review queues</h2>
        <table className="queue-table">
          <caption className="sr-only">
            Live email and skill annotation progress, with development and
            training kept separate
          </caption>
          <thead>
            <tr>
              <th scope="col">Queue</th>
              <th scope="col">Progress</th>
              <th scope="col">Remaining</th>
              <th scope="col">
                <span className="sr-only">Open queue</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {queues.map((row) => (
              <tr key={row.path}>
                <td>
                  <strong>{row.name}</strong>
                  <small>{row.detail}</small>
                </td>
                {loading ? (
                  <td colSpan={2}>
                    <Skeleton className="h-4 w-32" />
                    <span className="sr-only">Loading progress</span>
                  </td>
                ) : row.counts ? (
                  <>
                    <td className="queue-progress">
                      {row.counts.complete} / {row.counts.total} complete
                      <ProgressMeter
                        done={row.counts.complete}
                        total={row.counts.total}
                      />
                      <small>
                        {row.kind === "emails" ? "emails" : "technical roles"}
                      </small>
                    </td>
                    <td>
                      <Badge variant="secondary">
                        {row.counts.pending} pending
                      </Badge>
                      <small>{row.counts.deferred} deferred</small>
                    </td>
                  </>
                ) : (
                  <td colSpan={2} className="queue-error">
                    {row.error}
                  </td>
                )}
                <td>
                  <Button
                    variant="ghost"
                    render={<Link to={adminPath(row.path)} />}
                    nativeButton={false}
                    role="link"
                    aria-label={`Open ${row.name.toLowerCase()}`}
                  >
                    Review
                    <ArrowRight data-icon="inline-end" />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <p className="overview-footnote">
        <LockKeyhole aria-hidden="true" />
        <span>
          Holdout data stays outside these queues. Progress describes annotation
          completion, not model accuracy. Extraction predictions never modify
          verified labels.
        </span>
      </p>
    </section>
  );
}
