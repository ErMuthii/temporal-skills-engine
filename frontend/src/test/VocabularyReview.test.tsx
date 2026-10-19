import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import VocabularyReview from "../VocabularyReview";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a candidate decision saves its evidence hash without pretending to update trends", async () => {
  const candidate = {
    candidate_id: "onet31:synthetic", candidate_sha256: "a".repeat(64),
    example: "Gradle", unique_postings: 42, hot_technology: true,
    in_demand_for_any_occupation: false,
    elements: [{ id: "2.E", name: "Development environment software" }],
    evidence: [{ title: "Build Engineer", role_family: "software_engineering",
      posted_at: "2026-06-01T00:00:00Z", excerpt: "Experience with Gradle builds.",
      surface: "Gradle" }], review: null,
  };
  const fetcher = vi.fn(async (_input: string, init?: RequestInit) => ({
    ok: true,
    json: async () => init?.method === "POST" ? candidate : {
      discovery_id: "run", scanned_postings: 109614, excluded_test_postings: 200,
      total: 1, offset: 0, items: [candidate],
      active_skill_targets: [{ id: "python", name: "Python" }],
    },
  }));
  vi.stubGlobal("fetch", fetcher);
  render(<VocabularyReview apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("heading", { name: "Gradle" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Discard draft" })).not.toBeInTheDocument();
  expect(screen.getByText("Gradle", { selector: "mark" })).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("New skill"));
  fireEvent.change(screen.getByLabelText("Reason / context note"),
    { target: { value: "Build automation tool" } });
  fireEvent.click(screen.getByRole("button", { name: "Save decision" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
  const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST")!;
  expect(JSON.parse(post[1]!.body as string)).toMatchObject({
    candidate_sha256: "a".repeat(64), decision: "approve_new", note: "Build automation tool",
  });
  expect(await screen.findByText(/live taxonomy has not changed/)).toBeInTheDocument();
});

test("a committed decision is not offered for resubmission when refresh fails", async () => {
  const candidate = {
    candidate_id: "onet31:refresh", candidate_sha256: "b".repeat(64),
    example: "Gradle", unique_postings: 42, hot_technology: false,
    in_demand_for_any_occupation: false, elements: [], evidence: [], review: null,
  };
  const queue = {
    discovery_id: "run", scanned_postings: 109614, excluded_test_postings: 200,
    total: 1, offset: 0, items: [candidate], active_skill_targets: [],
  };
  let gets = 0;
  const fetcher = vi.fn(async (_input: string, init?: RequestInit) => {
    if (init?.method === "POST") return { ok: true, json: async () => ({
      ...candidate,
      review: { decision: "reject", target_skill_id: null, approved_name: null,
        note: "Generic wording", reviewed_at: "2026-10-18T00:00:00Z" },
    }) };
    gets += 1;
    if (gets > 1) throw new Error("Connection dropped");
    return { ok: true, json: async () => queue };
  });
  vi.stubGlobal("fetch", fetcher);
  render(<VocabularyReview apiBaseUrl="/api/v1" />);
  await screen.findByRole("heading", { name: "Gradle" });
  fireEvent.click(screen.getByLabelText("Reject"));
  fireEvent.change(screen.getByLabelText("Reason / context note"),
    { target: { value: "Generic wording" } });
  fireEvent.click(screen.getByRole("button", { name: "Save decision" }));
  expect(await screen.findByText(/Decision saved for Gradle/)).toBeInTheDocument();
  expect(await screen.findByText(/Do not resubmit it/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save revised decision" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Discard draft" })).not.toBeInTheDocument();
  expect(fetcher.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
});

test("a Groq proposal can prefill a draft but never saves itself", async () => {
  const candidate = {
    candidate_id: "onet31:model", candidate_sha256: "c".repeat(64),
    example: "Prometheus", unique_postings: 300, hot_technology: false,
    in_demand_for_any_occupation: false, elements: [], evidence: [], review: null,
    suggestion: { decision: "approve_new", target_skill_id: null,
      canonical_name: "Prometheus", confidence: "high", reason: "Monitoring tool in context.",
      plan_id: "calibration", version: "onet-candidate-triage/v3-name-only" },
  };
  const fetcher = vi.fn(async (_input: string, _init?: RequestInit) => ({ ok: true, json: async () => ({
    discovery_id: "run", scanned_postings: 109614, excluded_test_postings: 200,
    total: 1, offset: 0, items: [candidate], active_skill_targets: [],
  }) }));
  vi.stubGlobal("fetch", fetcher);
  render(<VocabularyReview apiBaseUrl="/api/v1" />);
  expect(await screen.findByText(/Groq name-only proposal · high confidence/)).toBeInTheDocument();
  expect(screen.getByLabelText("New skill")).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "Use as draft" }));
  expect(screen.getByLabelText("New skill")).toBeChecked();
  expect(screen.getByLabelText("Canonical name")).toHaveValue("Prometheus");
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});

test("bulk approval requires a preview and explicit confirmation", async () => {
  const queue = { discovery_id: "run", scanned_postings: 1000,
    excluded_test_postings: 200, total: 0, offset: 0, items: [], active_skill_targets: [] };
  const preview = { preview_id: "d".repeat(64), min_postings: 100,
    limit: 200, total: 2, approve_new: 1, merge_alias: 0, reject: 1,
    items: [{ candidate_id: "new", example: "Prometheus", decision: "approve_new", label: "technical_skill" },
      { candidate_id: "generic", example: "Analyze", decision: "reject", label: "not_technical" }] };
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => ({
    ok: true,
    json: async () => input.includes("bulk-preview") ? preview
      : init?.method === "POST" ? { saved: 2 } : queue,
  }));
  vi.stubGlobal("fetch", fetcher);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<VocabularyReview apiBaseUrl="/api/v1" />);
  await screen.findByText("No candidates match these filters.");
  fireEvent.click(screen.getByRole("button", { name: "Preview bulk decisions" }));
  expect(await screen.findByRole("region", { name: "Bulk decision preview" })).toHaveTextContent("2 pending suggestions");
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Confirm bulk decisions" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
  const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST")!;
  expect(JSON.parse(post[1]!.body as string)).toMatchObject({
    preview_id: "d".repeat(64), min_postings: 100, limit: 200, confirm: true,
  });
});
