import { expect, test } from "vitest";
import {
  formatChange,
  formatChangeVersusPrior,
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
