import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import TestSkillReview from "../TestSkillReview";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("blind review captures Unicode code-point offsets and excludes predictions", async () => {
  const item = {
    posting_key: "1".repeat(64), title: "Platform engineer", posted_at: "2026-06-01",
    description_text: "Build 🚀 with Python.", source_text_sha256: "2".repeat(64),
    predictions: [{ skill: "PRIVATE MODEL ANSWER" }], label: null,
  };
  let saved = false;
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
    if (init?.method === "PUT") saved = true;
    const payload = input.endsWith("/status")
      ? { sample_id: "a".repeat(64), total: 2, labelled: saved ? 1 : 0,
        pending: saved ? 1 : 2 }
      : input.endsWith("/next") ? saved ? null : item
      : input.endsWith("/reviewed") ? []
      : input.endsWith("/skills")
        ? [{ id: "skill:python", name: "Python", aliases: [] }]
        : { ...item, label: { technical_role: true, gold_mentions: [], revision: 1 } };
    return { ok: true, json: async () => payload };
  });
  vi.stubGlobal("fetch", fetcher);
  render(<TestSkillReview apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("heading", { name: "Platform engineer" })).toBeInTheDocument();
  expect(screen.queryByText("PRIVATE MODEL ANSWER")).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Yes"));
  const description = screen.getByLabelText("Job description");
  const textNode = description.firstChild!;
  const range = document.createRange();
  const start = item.description_text.indexOf("Python");
  range.setStart(textNode, start);
  range.setEnd(textNode, start + 6);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent.touchEnd(description);
  expect(await screen.findByText("Selected:")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Normalize as"),
    { target: { value: "skill:python" } });
  fireEvent.click(screen.getByRole("button", { name: "Add selected span" }));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(true));
  const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT")!;
  expect(JSON.parse(put[1]!.body as string)).toMatchObject({
    technical_role: true, expected_revision: 0,
    gold_mentions: [{ start_char: 13, end_char: 19, skill_id: "skill:python" }],
  });
});

test("empty test view explains missing private files", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 503,
    json: async () => ({ detail: "Frozen skill-test sample or taxonomy is unavailable" }) })));
  render(<TestSkillReview apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Frozen skill-test sample");
  expect(screen.getByText(/must be present on the review server/)).toBeInTheDocument();
});

test("development review imports its own 48-posting sample without opening the test route", async () => {
  let imported = false;
  const item = {
    posting_key: "1".repeat(64), title: "Developer", posted_at: "2026-06-01",
    description_text: "Use Python.", source_text_sha256: "2".repeat(64), label: null,
  };
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
    if (init?.method === "POST") imported = true;
    const payload = input.endsWith("/status")
      ? { sample_id: imported ? "a".repeat(64) : null,
        total: imported ? 48 : 0, labelled: 0, pending: imported ? 48 : 0 }
      : input.endsWith("/next") ? item
      : input.endsWith("/reviewed") ? []
      : input.endsWith("/skills") ? [] : null;
    return { ok: true, json: async () => payload };
  });
  vi.stubGlobal("fetch", fetcher);
  render(<TestSkillReview apiBaseUrl="/api/v1" mode="development" />);
  expect(await screen.findByText("Import the original 48-posting development sample"))
    .toBeInTheDocument();
  expect(fetcher.mock.calls.every(([input]) => input.includes("/skill-development-review/")))
    .toBe(true);
  const manifest = new File(['{"sample_id":"a"}'], "manifest.json", {
    type: "application/json",
  });
  const sample = new File(['{"posting_key":"1"}\n'], "sample.jsonl", {
    type: "text/plain",
  });
  fireEvent.change(screen.getByLabelText("Development manifest"),
    { target: { files: [manifest] } });
  fireEvent.change(screen.getByLabelText("Development sample rows"),
    { target: { files: [sample] } });
  fireEvent.click(screen.getByRole("button", { name: "Import development sample" }));
  expect(await screen.findByRole("heading", { name: "Developer" })).toBeInTheDocument();
  const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST")!;
  expect(post[0]).toBe("/api/v1/skill-development-review/sample");
  expect(JSON.parse(post[1]!.body as string).sample_text).toContain("posting_key");
  expect(screen.getByText("0 / 48")).toBeInTheDocument();
});
