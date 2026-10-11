import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import ReviewWorkspace from "../ReviewWorkspace";
import SkillWorkspace from "../SkillWorkspace";
import SkillCuration from "../SkillCuration";

afterEach(() => vi.unstubAllGlobals());

test("training email review reads and saves only with the training queue parameter", async () => {
  const requests: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push(url);
      expect(url).toContain("queue=train_pool");
      const payload = url.includes("/status")
        ? {
            total: 1,
            by_stratum: {
              fallback: { total: 1, pending: 1, labelled: 0, deferred: 0 },
              explicit_single: {
                total: 0,
                pending: 0,
                labelled: 0,
                deferred: 0,
              },
              explicit_multi: {
                total: 0,
                pending: 0,
                labelled: 0,
                deferred: 0,
              },
            },
          }
        : url.includes("/labelled")
          ? []
          : url.includes("/next")
            ? {
                message_key: "train-email",
                source_message_index: 4,
                source_year: "2025",
                stratum: "fallback",
                sent_at: null,
                subject: "Synthetic training alert",
                lines: ["A career event."],
                label: null,
              }
            : init?.method === "PUT"
              ? { label: {} }
              : null;
      return { ok: true, json: async () => payload };
    }),
  );
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  expect(requests).toContain(
    "/api/v1/annotations/next?stratum=all&queue=train_pool",
  );
  fireEvent.click(screen.getByLabelText("No actual vacancy"));
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  await waitFor(() =>
    expect(requests).toContain(
      "/api/v1/annotations/items/train-email/label?queue=train_pool",
    ),
  );
});

test("empty training skill queue explains the email-to-role preparation step", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (!url.includes("/taxonomy")) expect(url).toContain("queue=train_pool");
      return {
        ok: true,
        json: async () =>
          url.includes("/status")
            ? {
                total: 0,
                annotated: 0,
                no_explicit_skills: 0,
                deferred: 0,
                pending: 0,
              }
            : url.includes("/taxonomy")
              ? { version: "local-skills/v3", terms: [] }
              : url.includes("/labelled")
                ? []
                : null,
      };
    }),
  );
  render(<SkillWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  expect(
    await screen.findByText("make build-training-dataset"),
  ).toBeInTheDocument();
});

test("curation is on demand, handles failure, and proposes mappings without saving", async () => {
  const review = vi.fn();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce({ ok: false, status: 503 })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        taxonomy_version: "local-skills/v3",
        boundary_whitespace_review: [],
        terms: [
          {
            term: "SPSS",
            mentions: 1,
            existing_alias_name: "SPSS",
            occurrences: [{ vacancy_key: "train-role", title: "Analyst" }],
          },
        ],
      }),
    });
  vi.stubGlobal("fetch", fetcher);
  render(<SkillCuration url="/curation?queue=train_pool" onReview={review} />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText(/Vocabulary curation/));
  fireEvent.click(screen.getByRole("button", { name: "Load curation queue" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("503");
  fireEvent.click(screen.getByRole("button", { name: "Load curation queue" }));
  expect(
    await screen.findByText(/Available mapping: SPSS/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Review Analyst" }));
  expect(review).toHaveBeenCalledWith("train-role");
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(fetcher.mock.calls.every((call) => call.length === 1)).toBe(true);
});
