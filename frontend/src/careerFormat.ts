// One vocabulary for the student pages: "postings" (never "posts" or "mentions") and
// "points" for percentage-point changes, explained once under each page's filters.

export function formatMonth(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${value}-01T00:00:00Z`));
}

export function formatShortMonth(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    timeZone: "UTC",
  }).format(new Date(`${value}-01T00:00:00Z`));
}

export function formatShare(value: number): string {
  return `${new Intl.NumberFormat("en", { maximumFractionDigits: 1 }).format(value)}%`;
}

export function displayedChange(value: number | null): number | null {
  if (value === null) return null;
  const rounded = Math.round(value * 10) / 10;
  return rounded === 0 ? 0 : rounded;
}

/** "up 1.3 points", "down 0.4 points", "unchanged" or "No comparison". */
export function formatChange(value: number | null): string {
  const change = displayedChange(value);
  if (change === null) return "No comparison";
  if (change === 0) return "unchanged";
  return `${change > 0 ? "up" : "down"} ${Math.abs(change).toFixed(1)} points`;
}

/** Posting dates are stored in UTC; show them in UTC and never as day/month ambiguity. */
export function formatPostedDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date unknown";
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

export function postingsLabel(count: number): string {
  return `${count.toLocaleString()} ${count === 1 ? "posting" : "postings"}`;
}

export const POINTS_NOTE = "Changes are in percentage points versus the previous month.";

/** A change as a clause: "up 1.3 points from the prior month", "unchanged from…". */
export function formatChangeVersusPrior(value: number | null): string {
  const change = displayedChange(value);
  if (change === null) return "no prior month to compare";
  if (change === 0) return "unchanged from the prior month";
  return `${formatChange(value)} from the prior month`;
}

/** "Apr–Sep 2026", or "Nov 2025–Feb 2026" when the range crosses a year. */
export function formatMonthRange(start: string, end: string): string {
  if (start === end) return formatMonth(start);
  const year = (value: string) => value.slice(0, 4);
  const short = (value: string) => `${formatShortMonth(value)} ${year(value)}`;
  return year(start) === year(end)
    ? `${formatShortMonth(start)}–${formatShortMonth(end)} ${year(end)}`
    : `${short(start)}–${short(end)}`;
}

/** A compact change for dense rows: "▲ 1.3", "▼ 0.4", "0.0" or "—". Pair it with formatChange for screen readers. */
export function formatDelta(value: number | null): string {
  const change = displayedChange(value);
  if (change === null) return "—";
  if (change === 0) return "0.0";
  return `${change > 0 ? "▲" : "▼"} ${Math.abs(change).toFixed(1)}`;
}

export function deltaDirection(value: number | null): "up" | "down" | "flat" | "none" {
  const change = displayedChange(value);
  if (change === null) return "none";
  return change > 0 ? "up" : change < 0 ? "down" : "flat";
}
