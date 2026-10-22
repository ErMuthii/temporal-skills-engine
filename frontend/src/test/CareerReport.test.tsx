import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import CareerReport, { type SkillsReport } from "../CareerReport";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const skill = (id: string, name: string, kind: "tool" | "certification", share: number) => ({
  skill_id: id, name, kind, share_pct: share, postings: share, total_postings: 100,
  change_percentage_points: 1.5, known: false,
});

const report: SkillsReport = {
  report_id: "abc123",
  generated_at: "2026-10-22T10:00:00Z",
  period: "2026-09",
  previous_period: "2026-08",
  filters: { role: "cybersecurity", role_label: "cybersecurity", country: null, kind: "all" },
  summary: { total_postings: 100, sample_sufficient: true, skills_observed: 2,
             known_observed: 0, without_tracked_skills_pct: 5 },
  next_skills: [{
    ...skill("skill:nmap", "Nmap", "tool", 20),
    explanation: { sentences: [{ text: "In September 2026, Nmap was mentioned in 20 of 100 postings." }],
                   writer: { provider: "template", model: null } },
    evidence: [{ posting_key: "p1", title: "SOC Analyst", company: "Example",
                 source_url: "https://jobs.example.org/1", posted_at: "2026-09-02",
                 excerpt: "Run scans with Nmap." }],
  }],
  top_skills: [skill("skill:nmap", "Nmap", "tool", 20), skill("skill:ccna", "CCNA", "certification", 8)],
  kind_highlights: [{ kind: "certification", skills: [skill("skill:ccna", "CCNA", "certification", 8)] }],
  known_skills: [],
  definition: "100 × distinct posts mentioning the skill / eligible posts",
  caveats: ["A mention is not a requirement."],
  limitations: ["Sampled source."],
  provenance: { batch_id: "b".repeat(64), source_url: "https://example.org/dataset",
                source_version: "v1", taxonomy_version: "local-skills/v5",
                extraction_method: "dictionary", data_start: "2026-06-01",
                data_end_exclusive: "2026-10-01", writer: "template", writer_model: null },
};

test("the report shows what to learn next with evidence and prints as a PDF", async () => {
  const fetcher = vi.fn(async (url: string) => ({
    ok: true,
    json: async () =>
      url.endsWith("/market/batches")
        ? { items: [{ batch_id: "batch-1", status: "completed" }] }
        : report,
  }));
  vi.stubGlobal("fetch", fetcher);
  const print = vi.fn();
  vi.stubGlobal("print", print);
  render(
    <MemoryRouter initialEntries={["/report?role=cybersecurity&kind=tool"]}>
      <Routes>
        <Route path="/report" element={<CareerReport />} />
      </Routes>
    </MemoryRouter>,
  );
  expect(
    await screen.findByRole("heading", { name: "Cybersecurity, September 2026" }),
  ).toBeInTheDocument();
  const reportUrl = String(fetcher.mock.calls.at(-1)?.[0]);
  expect(reportUrl).toContain("/market/batches/batch-1/report?");
  expect(reportUrl).toContain("kind=tool");
  expect(reportUrl).toContain("role=cybersecurity");
  const next = screen.getByRole("region", { name: "Worth learning next" });
  expect(within(next).getByRole("heading", { name: "Nmap" })).toBeInTheDocument();
  expect(within(next).getByText("Run scans with Nmap.")).toBeInTheDocument();
  expect(within(next).getByRole("link", { name: /jobs\.example\.org/ })).toHaveAttribute(
    "href", "https://jobs.example.org/1");
  expect(screen.getByRole("region", { name: "By skill type" })).toHaveTextContent("CCNA");
  expect(screen.getByRole("region", { name: "About this report" })).toHaveTextContent(
    "local-skills/v5");
  fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
  expect(print).toHaveBeenCalled();
});
