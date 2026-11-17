import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import VocabularyAudit from "../VocabularyAudit";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const automatic = {
  decision: "approve_new", target_skill_id: null, approved_name: "Dagster", kind: "tool",
  category: "Data and AI", note: "Groq auto-accepted, provisional (new, high): orchestration tool",
  reviewer_user_id: "groq-auto:model", reviewed_at: "2026-10-25T10:00:00Z",
};
const audit = {
  cycle_id: "a".repeat(24),
  items: [
    { candidate_id: "open:dagster", stratum: "auto_accepted", example: "Dagster", variants: [],
      unique_postings: 140, candidate_sha256: "d".repeat(64),
      evidence: [{ excerpt: "Build pipelines with Dagster and dbt.", surface: "Dagster",
        posting_key: "p1" }],
      wikidata: { qid: "Q100", label: "Dagster", description: "data orchestration software",
        kind_hint: "tool", same_entity_as: null, denied: false },
      automatic, audit: null },
    { candidate_id: "open:ray", stratum: "left_for_review", example: "Ray", variants: ["ray"],
      unique_postings: 60, candidate_sha256: "e".repeat(64), evidence: [], wikidata: null,
      automatic: null, audit: null },
  ],
  outcomes: {
    auto_accepted: { sampled: 1, reviewed: 0, confirmed: 0, overridden: 0, pending: 1,
      precision: null, precision_wilson_95: null },
    auto_rejected: { sampled: 0, reviewed: 0, confirmed: 0, overridden: 0, pending: 0,
      precision: null, precision_wilson_95: null },
    left_for_review: { items: 1, decided_by_a_person: 0 },
  },
  skill_targets: [{ id: "skill:airflow", name: "Apache Airflow" }],
};

function stub() {
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => ({
    ok: true,
    json: async () => {
      if (init?.method === "POST") return { candidate_id: "x", decision: "approve_new" };
      if (input.endsWith("/vocabulary/cycles")) return { items: [{
        cycle_id: audit.cycle_id, base_taxonomy_version: "local-skills/v5",
        stages: {}, audit: { auto_accepted: 1, auto_rejected: 0, left_for_review: 1 } }] };
      return audit;
    },
  }));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

test("an automatic decision can be confirmed in one step", async () => {
  const fetcher = stub();
  render(<VocabularyAudit apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("heading", { name: "Dagster" })).toBeInTheDocument();
  expect(screen.getByText(/Automatic decision: New skill: Dagster \(tool\)/)).toBeInTheDocument();
  expect(screen.getByText(/Wikidata Q100: Dagster/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Confirm automatic decision" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
  const [url, init] = fetcher.mock.calls.find(([, call]) => call?.method === "POST")!;
  expect(url).toBe(`/api/v1/vocabulary/cycles/${audit.cycle_id}/audit/open%3Adagster`);
  expect(JSON.parse(init!.body as string)).toEqual({ verdict: "confirm" });
  expect(await screen.findByText(/applies the next time this cycle is promoted/)).toBeInTheDocument();
});

test("a candidate left for a person needs a kind and category to become a skill", async () => {
  const fetcher = stub();
  render(<VocabularyAudit apiBaseUrl="/api/v1" />);
  await screen.findByRole("heading", { name: "Dagster" });
  fireEvent.click(screen.getByRole("button", { name: /^Ray/ }));
  expect(await screen.findByRole("heading", { name: "Ray" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Confirm automatic decision" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("New skill"));
  fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Distributed compute framework" } });
  const save = screen.getByRole("button", { name: "Save decision" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "framework" } });
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: "Data and AI" } });
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
  const [, init] = fetcher.mock.calls.find(([, call]) => call?.method === "POST")!;
  expect(JSON.parse(init!.body as string)).toEqual({
    verdict: "change",
    decision: { candidate_sha256: "e".repeat(64), decision: "approve_new", target_skill_id: null,
      approved_name: null, note: "Distributed compute framework" },
    kind: "framework", category: "Data and AI",
  });
});
