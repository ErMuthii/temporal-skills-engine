import { expect, test } from "vitest";
import { computeMovers } from "../careerMovers";

function skill(
  name: string,
  postings: number,
  share: number,
  change: number | null,
  state = "comparable",
) {
  return {
    skill_id: name.toLowerCase(),
    name,
    periods: [
      {
        period: "2026-09",
        postings_mentioning_skill: postings,
        total_postings: 1000,
        share_pct: share,
        change_percentage_points: change,
        comparison_state: state,
      },
    ],
  };
}

const skills = [
  skill("Rust", 40, 4, 2.5),
  skill("Python", 600, 60, 0.4),
  skill("Go", 90, 9, 1.1),
  skill("Perl", 35, 3.5, -1.8),
  skill("Java", 300, 30, -0.6),
  skill("Tiny", 5, 0.5, 26), // huge jump, but only 5 postings: must not top the list
  skill("Stale", 80, 8, 3, "insufficient_or_incomplete_data"),
  skill("Pending", 50, 5, null),
];

test("movers need a valid comparison and enough postings", () => {
  const result = computeMovers(skills, "2026-09");
  expect(result.rising.map((item) => item.name)).toEqual(["Rust", "Go", "Python"]);
  expect(result.falling.map((item) => item.name)).toEqual(["Perl", "Java"]);
  const names = [...result.rising, ...result.falling].map((item) => item.name);
  expect(names).not.toContain("Tiny");
  expect(names).not.toContain("Stale");
  expect(names).not.toContain("Pending");
  expect(result.comparableCount).toBe(5);
});

test("the most common skills ignore comparability and are ranked by share", () => {
  const result = computeMovers(skills, "2026-09");
  expect(result.common.map((item) => item.name)).toEqual([
    "Python",
    "Java",
    "Go",
    "Stale",
    "Pending",
  ]);
});

test("the typical movement is the median size of change, once there are enough skills", () => {
  expect(computeMovers(skills, "2026-09").typicalMove).toBeCloseTo(1.1);
  expect(computeMovers(skills.slice(0, 3), "2026-09").typicalMove).toBeNull();
});

test("a change that rounds to nothing is not called rising or falling", () => {
  const flat = [skill("Flat", 100, 10, 0.04), ...skills.slice(0, 5)];
  const names = computeMovers(flat, "2026-09").rising.map((item) => item.name);
  expect(names).not.toContain("Flat");
});

test("a period with no rows gives empty lists", () => {
  const result = computeMovers(skills, "2030-01");
  expect(result.rising).toEqual([]);
  expect(result.common).toEqual([]);
  expect(result.typicalMove).toBeNull();
});
