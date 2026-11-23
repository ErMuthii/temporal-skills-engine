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
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  const title = screen.getByPlaceholderText("As stated in the alert");
  expect(title).toHaveFocus();
  expect(title).toHaveAttribute("aria-invalid", "true");
  expect(title).toHaveAccessibleDescription(/enter a title/);
  fireEvent.change(title, {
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

function mockTrainingReview(
  state: "fallback" | "proposed" = "proposed",
  multi = false,
) {
  const submissions: Record<string, unknown>[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      let data: unknown;
      if (init?.method === "PUT") {
        submissions.push(JSON.parse(String(init.body)));
        data = { label: {} };
      } else if (url.includes("/boundary-proposals")) {
        data = {
          source_content_hash: "synthetic-hash",
          version: "company-role/v2",
          state,
          proposals:
            state === "fallback"
              ? []
              : [
                  { start_line: 1, end_line: 2, title: "Backend Developer" },
                  ...(multi
                    ? [{ start_line: 5, end_line: 6, title: "Data Engineer" }]
                    : []),
                ],
        };
      } else if (url.includes("/status")) {
        const counts = { total: 1, pending: 1, labelled: 0, deferred: 0 };
        data = {
          total: 1,
          by_stratum: {
            fallback: counts,
            explicit_multi: counts,
            explicit_single: counts,
          },
        };
      } else if (url.includes("/labelled")) data = [];
      else if (url.includes("/next"))
        data = {
          message_key: "training-key",
          source_content_hash: "synthetic-hash",
          source_message_index: 1,
          source_year: "2026",
          stratum: "fallback",
          sent_at: null,
          subject: "Synthetic training alert",
          lines: multi
            ? [
                "Backend Developer",
                "Use Python.",
                "Frontend Developer",
                "Use React.",
                "Data Engineer",
                "Use SQL.",
              ]
            : ["Backend Developer", "Use Python."],
          label: null,
        };
      else throw new Error(`Unexpected URL: ${url}`);
      return { ok: true, json: async () => data };
    }),
  );
  return submissions;
}

test("prefills training drafts but requires confirmation, resets it on edits, and saves provenance", async () => {
  const submissions = mockTrainingReview();
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  fireEvent.click(
    screen.getByRole("button", { name: "Prefill proposed boundaries" }),
  );
  await screen.findByDisplayValue("Backend Developer");
  expect(screen.getByRole("button", { name: "Move role 1 up" })).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Move role 1 down" }),
  ).toBeDisabled();
  expect(submissions).toHaveLength(0);
  const saveButton = screen.getByRole("button", { name: "Save label & next" });
  expect(saveButton).toBeDisabled();
  expect(screen.getByLabelText("Tech relevance")).toHaveValue("unclear");
  const confirmation = screen.getByRole("checkbox", {
    name: /I checked all boundaries/,
  });
  fireEvent.click(confirmation);
  expect(saveButton).toBeEnabled();
  fireEvent.change(screen.getByLabelText("Tech relevance"), {
    target: { value: "yes" },
  });
  expect(confirmation).not.toBeChecked();
  expect(saveButton).toBeDisabled();
  fireEvent.click(confirmation);
  fireEvent.click(saveButton);
  await waitFor(() => expect(submissions).toHaveLength(1));
  expect(submissions[0]).toMatchObject({
    review_method: "assisted",
    boundary_proposal_version: "company-role/v2",
    boundaries_confirmed: true,
  });
});

test("inserts a missed role between prefilled roles and preserves its fields, focus, picker and saved order", async () => {
  const submissions = mockTrainingReview("proposed", true);
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  fireEvent.click(
    screen.getByRole("button", { name: "Prefill proposed boundaries" }),
  );
  await screen.findByDisplayValue("Data Engineer");
  fireEvent.click(screen.getByRole("button", { name: "+ Add another role" }));
  fireEvent.change(screen.getAllByLabelText("Role title")[2], {
    target: { value: "Frontend Developer" },
  });
  fireEvent.change(screen.getAllByLabelText("Last line")[2], {
    target: { value: "4" },
  });
  fireEvent.change(screen.getAllByLabelText("Tech relevance")[2], {
    target: { value: "yes" },
  });
  fireEvent.change(screen.getAllByLabelText("Market scope")[2], {
    target: { value: "kenya" },
  });
  fireEvent.change(screen.getByLabelText("Why is that scope assigned?"), {
    target: { value: "source_curation" },
  });
  fireEvent.change(screen.getAllByLabelText(/Explicit posting date/)[2], {
    target: { value: "2026-01-10" },
  });
  fireEvent.click(screen.getAllByRole("button", { name: "Pick" })[4]);
  const confirmation = screen.getByRole("checkbox", {
    name: /I checked all boundaries/,
  });
  fireEvent.click(confirmation);
  const moveButton = screen.getByRole("button", { name: "Move role 3 up" });
  moveButton.focus();
  fireEvent.click(moveButton);
  expect(document.activeElement).toBe(moveButton);
  expect(
    screen.getByText(/Click a source line to set role 2/),
  ).toBeInTheDocument();
  expect(confirmation).not.toBeChecked();
  expect(
    screen
      .getAllByLabelText("Role title")
      .map((input) => (input as HTMLInputElement).value),
  ).toEqual(["Backend Developer", "Frontend Developer", "Data Engineer"]);
  fireEvent.click(screen.getByRole("button", { name: /Source line 3:/ }));
  expect(screen.getAllByLabelText("First line")[1]).toHaveValue(3);
  expect(screen.getAllByLabelText("Last line")[1]).toHaveValue(4);
  expect(screen.getAllByLabelText("Tech relevance")[1]).toHaveValue("yes");
  expect(screen.getAllByLabelText(/Explicit posting date/)[1]).toHaveValue(
    "2026-01-10",
  );
  fireEvent.click(screen.getByRole("button", { name: "Move role 2 down" }));
  expect(screen.getAllByLabelText("Role title")[2]).toHaveValue(
    "Frontend Developer",
  );
  fireEvent.click(screen.getByRole("button", { name: "Move role 3 up" }));
  expect(submissions).toHaveLength(0);
  fireEvent.click(confirmation);
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  await waitFor(() => expect(submissions).toHaveLength(1));
  expect(submissions[0]).toMatchObject({
    review_method: "assisted",
    boundaries_confirmed: true,
    vacancies: [
      { title: "Backend Developer", start_line: 1, end_line: 2 },
      {
        title: "Frontend Developer",
        start_line: 3,
        end_line: 4,
        tech_relevance: "yes",
        market_scope: "kenya",
        market_scope_basis: "source_curation",
        posting_date: "2026-01-10",
      },
      { title: "Data Engineer", start_line: 5, end_line: 6 },
    ],
  });
  expect(JSON.stringify(submissions[0])).not.toContain("draft_id");
});

test("rejects out-of-order ranges locally and lets the reviewer correct the role order", async () => {
  const submissions = mockTrainingReview("proposed", true);
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  fireEvent.click(
    screen.getByRole("button", { name: "Prefill proposed boundaries" }),
  );
  await screen.findByDisplayValue("Data Engineer");
  fireEvent.click(screen.getByRole("button", { name: "Move role 1 down" }));
  fireEvent.click(
    screen.getByRole("checkbox", { name: /I checked all boundaries/ }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "roles must follow the email’s line order without overlapping",
  );
  expect(submissions).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Move role 2 up" }));
  fireEvent.click(
    screen.getByRole("checkbox", { name: /I checked all boundaries/ }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  await waitFor(() => expect(submissions).toHaveLength(1));
});

test("keeps the source picker with its role when an earlier role is removed", async () => {
  mockTrainingReview("proposed", true);
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  fireEvent.click(
    screen.getByRole("button", { name: "Prefill proposed boundaries" }),
  );
  await screen.findByDisplayValue("Data Engineer");
  fireEvent.click(screen.getAllByRole("button", { name: "Pick" })[2]);
  fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
  expect(
    screen.getByText(/Click a source line to set role 1/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Source line 5:/ }));
  expect(screen.getByLabelText("Role title")).toHaveValue("Data Engineer");
  expect(screen.getByLabelText("First line")).toHaveValue(5);
});

test("fallback does not silently turn a whole email into a job", async () => {
  const submissions = mockTrainingReview("fallback");
  render(<ReviewWorkspace apiBaseUrl="/api/v1" queue="train_pool" />);
  await screen.findByText("Synthetic training alert");
  fireEvent.click(
    screen.getByRole("button", { name: "Prefill proposed boundaries" }),
  );
  await screen.findByText(/No reliable heading pattern found/);
  expect(
    screen.queryByRole("textbox", { name: "Role title" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Save label & next" }),
  ).toBeDisabled();
  expect(submissions).toHaveLength(0);
});
