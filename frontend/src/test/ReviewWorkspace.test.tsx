import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import ReviewWorkspace from "../ReviewWorkspace.tsx";

afterEach(() => vi.unstubAllGlobals());

test("loads a fallback alert, picks source lines, and saves an independent label", async () => {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  let saved = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, init });
      if (url.endsWith("/status")) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            by_stratum: {
              fallback: {
                total: 1,
                pending: saved ? 0 : 1,
                labelled: saved ? 1 : 0,
                deferred: 0,
              },
              explicit_multi: {
                total: 0,
                pending: 0,
                labelled: 0,
                deferred: 0,
              },
              explicit_single: {
                total: 0,
                pending: 0,
                labelled: 0,
                deferred: 0,
              },
            },
          }),
        };
      }
      if (url.endsWith("/labelled")) return { ok: true, json: async () => [] };
      if (url.includes("/next")) {
        return {
          ok: true,
          json: async () =>
            saved
              ? null
              : {
                  message_key: "synthetic-key",
                  source_message_index: 7,
                  source_year: "2024",
                  stratum: "fallback",
                  sent_at: null,
                  subject: "Synthetic job alert",
                  lines: ["Backend Developer", "Build APIs in Kenya."],
                  label: null,
                },
        };
      }
      if (url.endsWith("/label")) {
        saved = true;
        return { ok: true, json: async () => ({ label: {} }) };
      }
      throw new Error(`Unexpected URL: ${url}`);
    }),
  );

  render(<ReviewWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByText("Synthetic job alert")).toBeInTheDocument();
  expect(screen.queryByText(/predicted/i)).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("One or more vacancies"));
  fireEvent.change(screen.getByPlaceholderText("As stated in the alert"), {
    target: { value: "Backend Developer" },
  });
  fireEvent.change(screen.getByLabelText("Market scope"), {
    target: { value: "kenya" },
  });
  fireEvent.change(screen.getByLabelText("Why is that scope assigned?"), {
    target: { value: "source_curation" },
  });
  fireEvent.click(screen.getAllByRole("button", { name: "Pick" })[0]);
  fireEvent.click(screen.getByRole("button", { name: /Source line 1:/ }));
  fireEvent.click(screen.getAllByRole("button", { name: "Pick" })[1]);
  fireEvent.click(screen.getByRole("button", { name: /Source line 2:/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));

  await waitFor(() => expect(saved).toBe(true));
  const submission = requests.find((request) => request.url.endsWith("/label"));
  expect(JSON.parse(String(submission?.init?.body))).toMatchObject({
    decision: "job_alert",
    vacancies: [
      {
        start_line: 1,
        end_line: 2,
        title: "Backend Developer",
        market_scope: "kenya",
        market_scope_basis: "source_curation",
      },
    ],
  });
  expect(
    await screen.findByText(/No unreviewed alerts remain/),
  ).toBeInTheDocument();
});

test("explains when the local review backend is disabled", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Local review is unavailable" }),
    })),
  );
  render(<ReviewWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Start the local review backend to continue.",
  );
});
