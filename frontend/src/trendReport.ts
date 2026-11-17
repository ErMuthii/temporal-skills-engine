import { readApi, type ApiFetch } from "./authApi";

type Month = { period: string; total_postings: number };
type CompactPeriod = [
  number,
  number,
  number | null,
  number | null,
  number | null,
  string,
];
type CompactReport = {
  format: "trend-columns/v1";
  batch_status: string;
  periods: Month[];
  skills: Array<{ periods: CompactPeriod[]; [key: string]: unknown }>;
  [key: string]: unknown;
};

/** Restore the existing statistics contract; no rounding or client-side recalculation. */
export function expandTrendReport<T>(document: unknown): T {
  if (
    !document ||
    (document as { format?: string }).format !== "trend-columns/v1"
  )
    return document as T;
  const { format: _format, ...report } = document as CompactReport;
  return {
    ...report,
    skills: report.skills.map((skill) => ({
      ...skill,
      periods: skill.periods.map((row, index) => ({
        period: report.periods[index].period,
        total_postings: report.periods[index].total_postings,
        postings_mentioning_skill: row[0],
        mention_occurrences: row[1],
        share_pct: row[2],
        change_percentage_points: row[3],
        relative_change_pct: row[4],
        comparison_state: row[5],
      })),
    })),
  } as T;
}

// Keep two views per authenticated fetcher, including in-flight requests. A failed or
// unfinished report is not retained. Weak keys allow unused fetchers to be collected.
let reports = new WeakMap<ApiFetch, Map<string, Promise<unknown>>>();
const MAX_VIEWS = 2;

export function clearTrendReports() {
  reports = new WeakMap();
}

export function readTrendReport<T>(fetcher: ApiFetch, url: string): Promise<T> {
  let views = reports.get(fetcher);
  if (!views) {
    views = new Map();
    reports.set(fetcher, views);
  }
  const cached = views.get(url);
  if (cached) {
    views.delete(url);
    views.set(url, cached);
    return cached as Promise<T>;
  }
  const query = url.includes("?")
    ? `${url}&compact=true`
    : `${url}?compact=true`;
  const pending = readApi<unknown>(fetcher, query)
    .then((data) => {
      const report = expandTrendReport<T>(data);
      if ((report as { batch_status?: string }).batch_status !== "completed") {
        if (views.get(url) === pending) views.delete(url);
      }
      return report;
    })
    .catch((error: unknown) => {
      if (views.get(url) === pending) views.delete(url);
      throw error;
    });
  views.set(url, pending);
  while (views.size > MAX_VIEWS) views.delete(views.keys().next().value!);
  return pending;
}
