import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import CurriculumGap from "../CurriculumGap";

const skill = (
  name: string,
  share: number,
  status: "covered" | "gap" | "related",
  extra: Record<string, unknown> = {},
) => ({
  skill_id: `skill:${name.toLowerCase()}`,
  name,
  category: "tool",
  share_pct: share,
  postings: 100,
  total_postings: 400,
  change_percentage_points: 1.7,
  comparison_state: "comparable",
  status,
  courses: [] as Array<{ course_id: string; title: string }>,
  related: null,
  ...extra,
});

const report = (kind = "synthetic_example", id = "a".repeat(64)) => ({
  gap_id: id,
  source_kind: kind,
  programme: { institution: "Example University (invented)", programme: "Example BSc" },
  market: { period: "2026-09", role: "software_engineering", country: null, total_postings: 9352 },
  coverage: { top_n: 4, covered: 2, related: 1, gaps: 1, covered_pct: 50, share_weighted_pct: 61.3 },
  skills: [
    skill("Python", 36.9, "covered", { courses: [{ course_id: "c1", title: "CS1 Programming" }] }),
    skill("CI/CD", 34.6, "gap"),
    skill("SQL", 21.6, "covered", { courses: [{ course_id: "c2", title: "CS2 Databases" }] }),
    skill("Azure", 20, "related", {
      related: {
        course_title: "CS3 Networks",
        line: "Cloud computing concepts: virtual machines",
        similarity: 0.6,
      },
    }),
  ],
  taught_rarely_named: [
    { skill_id: "skill:cobol", name: "COBOL", share_pct: null, courses: [{ course_id: "c9", title: "CS9 Legacy" }] },
  ],
  rare_share_pct: 1,
  curriculum: {
    courses: [
      { course_id: "c1", title: "CS1 Programming", skills_named: 1, skills: [{ skill_id: "skill:python", name: "Python" }] },
      { course_id: "c4", title: "CS4 Ethics", skills_named: 0, skills: [] },
    ],
  },
  explanation: {
    sentences: [{ text: "Of the 4 skills most often named in software engineering job postings in September 2026, 2 are named in the Example BSc course outlines (50.00%)." }],
    caveats: ["An outline that does not name a skill may still teach it."],
  },
});

function mockApi(handlers: Record<string, () => { ok: boolean; status?: number; body: unknown }>) {
  const fetcher = vi.fn(async (url: string) => {
    for (const [fragment, handler] of Object.entries(handlers)) {
      if (url.includes(fragment)) {
        const { ok, status, body } = handler();
        return { ok, status: status ?? 200, json: async () => body };
      }
    }
    throw new Error("Unexpected request: " + url);
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the validated summary, coverage and the lists, with a loud synthetic banner", async () => {
  mockApi({
    "/curriculum/gaps": () => ({ ok: true, body: { items: [] } }),
    "/curriculum/gap": () => ({ ok: true, body: report() }),
  });
  render(<CurriculumGap />);
  expect(await screen.findByRole("heading", { name: "How a curriculum compares with job postings" })).toBeInTheDocument();
  expect(screen.getByText("Synthetic example")).toBeInTheDocument();
  expect(screen.getByText(/Nothing on this page describes a real curriculum/)).toBeInTheDocument();
  expect(screen.getByText(/2 are named in the Example BSc course outlines \(50\.00%\)/)).toBeInTheDocument();
  expect(screen.getByText(/software engineering postings in September 2026 \(9,352 postings\)/)).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "2 named in the outlines, 1 possibly covered, 1 not named" })).toBeInTheDocument();
  expect(screen.getByText("2 of 4 (50%)")).toBeInTheDocument();
  expect(screen.getByText("61.3%")).toBeInTheDocument();

  const gaps = screen.getByRole("region", { name: "Not named in the outlines" });
  expect(within(gaps).getByText("CI/CD")).toBeInTheDocument();
  expect(within(gaps).getAllByText("up 1.7 points")).toHaveLength(1);
  const named = screen.getByRole("region", { name: "Named in the outlines" });
  expect(within(named).getByText("Named in CS1 Programming")).toBeInTheDocument();
  const related = screen.getByRole("region", { name: "Possibly covered" });
  expect(within(related).getByText(/Close to a topic in CS3 Networks/)).toBeInTheDocument();
  expect(within(related).getByText(/not counted as\s+covered/)).toBeInTheDocument();
  expect(screen.getByText("Not seen in these postings")).toBeInTheDocument();
  expect(screen.getByText("Names no tracked skill")).toBeInTheDocument();
});

test("a real analysis carries no synthetic banner", async () => {
  mockApi({
    "/curriculum/gaps": () => ({ ok: true, body: { items: [] } }),
    "/curriculum/gap": () => ({ ok: true, body: report("real") }),
  });
  render(<CurriculumGap />);
  await screen.findByText("The short version");
  expect(screen.queryByText("Synthetic example")).not.toBeInTheDocument();
});

test("with nothing prepared it says so instead of showing an empty page", async () => {
  mockApi({
    "/curriculum/gaps": () => ({ ok: true, body: { items: [] } }),
    "/curriculum/gap": () => ({
      ok: false,
      status: 404,
      body: { detail: "No curriculum analysis has been prepared yet. Run make curriculum-analyze." },
    }),
  });
  render(<CurriculumGap />);
  expect(await screen.findByText("No analysis to show")).toBeInTheDocument();
  expect(screen.getByText(/Run make curriculum-analyze/)).toBeInTheDocument();
});

test("a failed curriculum request can be retried in place", async () => {
  let available = false;
  mockApi({
    "/curriculum/gaps": () => ({ ok: true, body: { items: [] } }),
    "/curriculum/gap": () => available
      ? { ok: true, body: report("real") }
      : { ok: false, status: 503, body: {} },
  });
  render(<CurriculumGap />);
  expect(await screen.findByText("Curriculum analysis unavailable")).toBeInTheDocument();
  available = true;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("The short version")).toBeInTheDocument();
});

test("several analyses can be switched between", async () => {
  const first = "a".repeat(64);
  const second = "b".repeat(64);
  const fetcher = mockApi({
    "/curriculum/gaps": () => ({
      ok: true,
      body: {
        items: [
          { gap_id: first, programme: { programme: "Example BSc" }, period: "2026-09" },
          { gap_id: second, programme: { programme: "Example BA" }, period: "2026-09" },
        ],
      },
    }),
    [`gap_id=${second}`]: () => ({ ok: true, body: report("real", second) }),
    "/curriculum/gap": () => ({ ok: true, body: report("synthetic_example", first) }),
  });
  render(<CurriculumGap />);
  const select = await screen.findByRole("combobox", { name: "Analysis" });
  fireEvent.change(select, { target: { value: second } });
  await waitFor(() =>
    expect(fetcher.mock.calls.some(([url]) => String(url).includes(`gap_id=${second}`))).toBe(true),
  );
  await waitFor(() => expect(screen.queryByText("Synthetic example")).not.toBeInTheDocument());
});
