import { expect, test } from "vitest";
import {
  deltaDirection,
  formatChange,
  formatChangeVersusPrior,
  formatDelta,
  formatMonthRange,
  formatPostedDate,
  formatShare,
  postingsLabel,
} from "../careerFormat";

test("changes read as words, never as signed abbreviations", () => {
  expect(formatChange(1.34)).toBe("up 1.3 points");
  expect(formatChange(-0.44)).toBe("down 0.4 points");
  expect(formatChange(0.04)).toBe("unchanged");
  expect(formatChange(null)).toBe("No comparison");
  expect(formatChangeVersusPrior(-2.2)).toBe("down 2.2 points from the prior month");
  expect(formatChangeVersusPrior(0)).toBe("unchanged from the prior month");
  expect(formatChangeVersusPrior(null)).toBe("no prior month to compare");
});

test("a posting from late on 30 September UTC stays a September date", () => {
  expect(formatPostedDate("2026-09-30T21:30:00+00:00")).toBe("30 Sept 2026");
  expect(formatPostedDate("2026-10-01T00:05:00Z")).toBe("1 Oct 2026");
  expect(formatPostedDate("not a date")).toBe("Date unknown");
});

test("counts and shares use one vocabulary", () => {
  expect(postingsLabel(1)).toBe("1 posting");
  expect(postingsLabel(6124)).toBe("6,124 postings");
  expect(formatShare(61.33)).toBe("61.3%");
});

test("dense rows show a compact change that rounds the same way as the words", () => {
  expect(formatDelta(1.34)).toBe("▲ 1.3");
  expect(formatDelta(-0.44)).toBe("▼ 0.4");
  expect(formatDelta(0.04)).toBe("0.0");
  expect(formatDelta(null)).toBe("—");
  expect(deltaDirection(0.04)).toBe("flat");
  expect(deltaDirection(-2)).toBe("down");
  expect(deltaDirection(null)).toBe("none");
});

test("a month range names the year once unless it crosses one", () => {
  expect(formatMonthRange("2026-04", "2026-09")).toBe("Apr–Sep 2026");
  expect(formatMonthRange("2025-11", "2026-02")).toBe("Nov 2025–Feb 2026");
  expect(formatMonthRange("2026-09", "2026-09")).toBe("September 2026");
});
