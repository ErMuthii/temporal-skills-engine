import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import ExtractionWorkspace from "../ExtractionWorkspace";

const vacancy = {
  vacancy_key: "role-a",
  title: "Synthetic developer",
  partition: "development",
  description_text: "👩🏽‍💻 Python",
  source_text_hash: "source-hash",
  observed_at: null,
  posting_date: null,
  source_message_index: 1,
  source_start_line: 2,
  source_end_line: 4,
};
const run = {
  run_id: "run-a",
  vacancy_key: "role-a",
  method: "dictionary",
  created_at: "2026-10-11T10:00:00Z",
  source_text_hash: "source-hash",
  taxonomy_version: "local-skills/v3",
  model_id: null,
  model_revision: null,
  latency_ms: 20,
  mentions: [
    {
      start_char: 5,
      end_char: 11,
      surface: "Python",
      skill_id: "python",
      model_score: null,
      origin: "taxonomy_match",
    },
  ],
};

afterEach(() => vi.unstubAllGlobals());

test("runs extraction, reads history, and highlights exact Unicode evidence without label writes", async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => ({
    ok: true,
    json: async () =>
      url.includes("?limit=")
        ? { items: [vacancy], next_offset: null }
        : url.endsWith("/runs")
          ? init?.method === "POST"
            ? run
            : { items: [] }
          : vacancy,
  }));
  vi.stubGlobal("fetch", fetcher);
  render(<ExtractionWorkspace apiBaseUrl="/api/v1" />);
  const button = await screen.findByRole("button", { name: "Run extraction" });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  expect(await screen.findByText(/1 skill mentions saved/)).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Inspect Python source evidence" }),
  );
  expect(document.querySelector("mark")?.textContent).toBe("Python");
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(1);
  expect(fetcher.mock.calls.every(([url]) => url.includes("/workflow/"))).toBe(
    true,
  );
  expect(screen.getByText(/Unknown — not inferred/)).toBeInTheDocument();
});

test("empty database explains preparation commands", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: true,
      json: async () => ({ items: [], next_offset: null }),
    })),
  );
  render(<ExtractionWorkspace apiBaseUrl="/api/v1" />);
  expect(
    await screen.findByText("No imported tech vacancies yet"),
  ).toBeInTheDocument();
  expect(screen.getByText("make import-vacancies")).toBeInTheDocument();
});

test("API failure can be retried without losing the workspace", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 503,
        json: async () => ({
          detail: "Database unavailable; run make migrate.",
        }),
      })
      .mockResolvedValue({
        ok: true,
        json: async () => ({ items: [], next_offset: null }),
      }),
  );
  render(<ExtractionWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("make migrate");
  fireEvent.click(screen.getByRole("button", { name: "Reload data" }));
  expect(
    await screen.findByText("No imported tech vacancies yet"),
  ).toBeInTheDocument();
});

test("stale source version hides saved predictions", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: true,
      json: async () =>
        url.includes("?limit=")
          ? { items: [vacancy], next_offset: null }
          : url.endsWith("/runs")
            ? { items: [{ ...run, source_text_hash: "old-source" }] }
            : vacancy,
    })),
  );
  render(<ExtractionWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "different source version",
  );
  expect(
    screen.queryByRole("button", { name: "Inspect Python source evidence" }),
  ).not.toBeInTheDocument();
});

test("empty extraction is a saved result, not an error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: true,
      json: async () =>
        url.includes("?limit=")
          ? { items: [vacancy], next_offset: null }
          : url.endsWith("/runs")
            ? { items: [{ ...run, mentions: [] }] }
            : vacancy,
    })),
  );
  render(<ExtractionWorkspace apiBaseUrl="/api/v1" />);
  expect(
    await screen.findByText(/No explicit skills detected/),
  ).toBeInTheDocument();
});
