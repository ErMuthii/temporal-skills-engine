import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import EligibilityWorkspace from "../EligibilityWorkspace";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("blind review displays source evidence and saves a decision", async () => {
  const item = {
    posting_key: "1".repeat(64), source_row_sha256: "2".repeat(64),
    title: "Python Developer", description_text: "Build APIs in Python.",
    posted_at: "2026-05-01T00:00:00Z", label: null,
  };
  const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
    const payload = input.endsWith("/status")
      ? { sample_id: "a".repeat(64), total: 3, labelled: 0, pending: 3 }
      : input.endsWith("/next") ? item
      : input.endsWith("/labelled") ? []
      : init?.method === "PUT" ? { ...item, label: { technical_role: true, note: "Code role" } }
      : null;
    return { ok: true, json: async () => payload };
  });
  vi.stubGlobal("fetch", fetcher);
  render(<EligibilityWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("heading", { name: "Python Developer" })).toBeInTheDocument();
  expect(screen.getByText("Build APIs in Python.")).toBeInTheDocument();
  expect(screen.queryByText(/software_engineering/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Yes, technical role"));
  fireEvent.change(screen.getByLabelText("Evidence note (optional)"),
    { target: { value: "Code role" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(true));
  const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT")!;
  expect(JSON.parse(put[1]!.body as string)).toMatchObject({ technical_role: true, note: "Code role" });
});

test("empty workspace explains how to import the private sample", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () =>
    ({ sample_id: null, total: 0, labelled: 0, pending: 0 }) })));
  render(<EligibilityWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByText(/Download manifest.json and sample.jsonl/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Import sample" })).toBeDisabled();
});
