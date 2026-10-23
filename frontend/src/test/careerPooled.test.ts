import { expect, test } from "vitest";
import {
  latestCompletePeriod,
  pooledSkills,
  POOLED_MIN_POSTINGS,
} from "../careerPooled";

const row = (
  period: string,
  postings: number,
  change: number | null = null,
) => ({
  period,
  postings_mentioning_skill: postings,
  change_percentage_points: change,
  comparison_state:
    change === null ? "insufficient_or_incomplete_data" : "comparable",
});

const report = (
  states: Array<"complete" | "partial"> = ["complete", "complete"],
) => ({
  periods: [
    { period: "2026-07", total_postings: 0, state: "no_data" as const },
    { period: "2026-08", total_postings: 40, state: states[0] },
    { period: "2026-09", total_postings: 60, state: states[1] },
  ],
  skills: [
    {
      skill_id: "python",
      periods: [row("2026-08", 10), row("2026-09", 30, 25)],
    },
    { skill_id: "cobol", periods: [row("2026-08", 0), row("2026-09", 0)] },
  ],
});

test("pooled shares divide summed postings by every month's postings", () => {
  const pooled = pooledSkills(report());
  expect(pooled).toMatchObject({
    state: "complete",
    total: 100,
    start: "2026-08",
    end: "2026-09",
  });
  expect(pooled.skills.get("python")).toEqual({
    postings: 40,
    share: 40,
    latestChange: { period: "2026-09", points: 25 },
  });
  // A skill with no postings in the window is left out rather than shown at 0%.
  expect(pooled.skills.has("cobol")).toBe(false);
});

test("shares are withheld for partial or small windows", () => {
  const partial = pooledSkills(report(["complete", "partial"]));
  expect(partial.state).toBe("partial");
  expect(partial.skills.get("python")?.share).toBeNull();
  const small = pooledSkills({
    periods: [
      {
        period: "2026-09",
        total_postings: POOLED_MIN_POSTINGS - 1,
        state: "complete",
      },
    ],
    skills: [{ skill_id: "python", periods: [row("2026-09", 5)] }],
  });
  expect(small.state).toBe("insufficient_sample");
  expect(small.skills.get("python")?.share).toBeNull();
});

test("summaries use the latest complete month", () => {
  expect(latestCompletePeriod(report().periods)).toBe("2026-09");
  expect(latestCompletePeriod(report(["complete", "partial"]).periods)).toBe(
    "2026-08",
  );
});
