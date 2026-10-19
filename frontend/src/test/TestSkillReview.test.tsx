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
