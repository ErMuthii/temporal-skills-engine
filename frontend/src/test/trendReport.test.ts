import { expect, test, vi } from "vitest";
import { expandTrendReport, readTrendReport } from "../trendReport";
import type { ApiFetch } from "../authApi";

test("compact months preserve zeroes, nulls, counts and comparison state", () => {
  const months = [
    { period: "2026-01", total_postings: 40 },
    { period: "2026-02", total_postings: 50 },
  ];
  const wire = {
    format: "trend-columns/v1",
    batch_status: "completed",
    periods: months,
    skills: [
      {
        skill_id: "python",
        name: "Python",
        unique_postings: 10,
        periods: [
          [10, 15, 25, null, null, "insufficient_or_incomplete_data"],
          [0, 0, null, null, null, "insufficient_or_incomplete_data"],
        ],
      },
    ],
  };
  expect(expandTrendReport(wire)).toEqual({
    batch_status: "completed",
    periods: months,
    skills: [
      {
        skill_id: "python",
        name: "Python",
        unique_postings: 10,
        periods: [
          {
            period: "2026-01",
            total_postings: 40,
            postings_mentioning_skill: 10,
            mention_occurrences: 15,
            share_pct: 25,
            change_percentage_points: null,
            relative_change_pct: null,
            comparison_state: "insufficient_or_incomplete_data",
          },
          {
            period: "2026-02",
            total_postings: 50,
            postings_mentioning_skill: 0,
            mention_occurrences: 0,
            share_pct: null,
            change_percentage_points: null,
            relative_change_pct: null,
            comparison_state: "insufficient_or_incomplete_data",
          },
        ],
      },
    ],
  });
  const existing = { batch_status: "completed", skills: [] };
  expect(expandTrendReport(existing)).toBe(existing);
});

function fetcher(status = "completed") {
  return vi
    .fn<ApiFetch>()
    .mockResolvedValue({
      ok: true,
      json: async () => ({ batch_status: status, skills: [] }),
    } as Response);
}

test("deduplicates concurrent and repeated views, separating filters and fetchers", async () => {
  const api = fetcher();
  const first = readTrendReport(api, "/trends?role=data_ai");
  const second = readTrendReport(api, "/trends?role=data_ai");
  expect(second).toBe(first);
  await first;
  await readTrendReport(api, "/trends?role=data_ai");
  expect(api).toHaveBeenCalledTimes(1);
  expect(api).toHaveBeenCalledWith("/trends?role=data_ai&compact=true");
  await readTrendReport(api, "/trends?role=infrastructure");
  expect(api).toHaveBeenCalledTimes(2);
  const other = fetcher();
  await readTrendReport(other, "/trends?role=data_ai");
  expect(other).toHaveBeenCalledTimes(1);
});

test("does not retain failed or unfinished reports and bounds recent views", async () => {
  const api = fetcher("partial");
  await readTrendReport(api, "/trends");
  await readTrendReport(api, "/trends");
  expect(api).toHaveBeenCalledTimes(2);
  const failed = fetcher();
  failed.mockRejectedValueOnce(new Error("offline"));
  await expect(readTrendReport(failed, "/trends")).rejects.toThrow("offline");
  await readTrendReport(failed, "/trends");
  expect(failed).toHaveBeenCalledTimes(2);
  const bounded = fetcher();
  for (const view of ["one", "two", "three", "one"])
    await readTrendReport(bounded, `/trends?role=${view}`);
  expect(bounded).toHaveBeenCalledTimes(4);
});
