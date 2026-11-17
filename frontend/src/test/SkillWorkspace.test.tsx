import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import SkillWorkspace from "../SkillWorkspace.tsx";

afterEach(() => vi.unstubAllGlobals());

test("adds multiple mentions through selection and exact-phrase fallback without losing earlier mappings", async () => {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  let saved = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, init });
      if (url.endsWith("/status"))
        return {
          ok: true,
          json: async () => ({
            total: 1,
            annotated: saved ? 1 : 0,
            no_explicit_skills: 0,
            deferred: 0,
            pending: saved ? 0 : 1,
          }),
        };
      if (url.endsWith("/taxonomy"))
        return {
          ok: true,
          json: async () => ({
            version: "local-skills/v1",
            terms: [
              { id: "skill:python", name: "Python" },
              { id: "skill:sql", name: "SQL" },
            ],
          }),
        };
      if (url.endsWith("/labelled")) return { ok: true, json: async () => [] };
      if (url.endsWith("/next"))
        return {
          ok: true,
          json: async () =>
            saved
              ? null
              : {
                  vacancy_key: "synthetic-vacancy",
                  source_message_index: 3,
                  title: "Backend Developer",
                  description_text:
                    "🙂 Build APIs with Python and SQL. Python preferred.",
                  observed_at: null,
                  market_scope_basis: "source_curation",
                  partition: "development",
                  label: null,
                },
        };
      if (url.endsWith("/label")) {
        saved = true;
        return { ok: true, json: async () => ({ label: {} }) };
      }
      throw new Error(`Unexpected URL: ${url}`);
    }),
  );

  render(<SkillWorkspace apiBaseUrl="/api/v1" />);
  const source = await screen.findByLabelText("Verified vacancy text");
  expect(
    screen.getByRole("button", { name: "Show model suggestions" }),
  ).toBeDisabled();
  expect(
    screen.getByText(/No current proposals are loaded/),
  ).toBeInTheDocument();
  const node = source.firstChild;
  if (!node) throw new Error("Expected text node");
  const utf16Start = source.textContent!.indexOf("Python");
  const start = Array.from(source.textContent!.slice(0, utf16Start)).length;
  const range = document.createRange();
  range.setStart(node, utf16Start);
  range.setEnd(node, utf16Start + 6);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent(document, new Event("selectionchange"));
  expect(screen.getByText(/Selected: “Python”/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Add mention" }));
  fireEvent.change(screen.getByLabelText("Normalized skill"), {
    target: { value: "skill:python" },
  });
  fireEvent.change(screen.getByLabelText("How is it requested?"), {
    target: { value: "required" },
  });
  expect(screen.getByRole("button", { name: "Add mention" })).toBeDisabled();
  expect(
    screen.getByText(/Highlight the next skill phrase/),
  ).toBeInTheDocument();

  const sqlUtf16Start = source.textContent!.indexOf("SQL");
  const sqlStart = Array.from(
    source.textContent!.slice(0, sqlUtf16Start),
  ).length;
  range.setStart(node, sqlUtf16Start);
  range.setEnd(node, sqlUtf16Start + 3);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  // The pointer may finish outside the source panel.
  fireEvent.mouseUp(document);
  expect(screen.getByRole("button", { name: "Add mention" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Add mention" }));
  expect(screen.getAllByLabelText("Normalized skill")[0]).toHaveValue(
    "skill:python",
  );
  fireEvent.change(screen.getAllByLabelText("Normalized skill")[1], {
    target: { value: "skill:sql" },
  });
  fireEvent.change(screen.getAllByLabelText("How is it requested?")[1], {
    target: { value: "mentioned" },
  });

  const phrase = screen.getByLabelText("Find exact skill phrase");
  fireEvent.change(phrase, { target: { value: "Not in this vacancy" } });
  expect(
    screen.getByRole("button", { name: "Add exact phrase" }),
  ).toBeDisabled();
  fireEvent.change(phrase, { target: { value: "Python" } });
  fireEvent.click(screen.getByRole("button", { name: "Add exact phrase" }));
  expect(screen.getByRole("alert")).toHaveTextContent(
    "overlaps an existing skill mention",
  );
  expect(screen.getAllByLabelText("Normalized skill")).toHaveLength(2);
  fireEvent.change(screen.getByLabelText("Source occurrence"), {
    target: { value: "1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add exact phrase" }));
  expect(screen.getAllByLabelText("Normalized skill")).toHaveLength(3);
  fireEvent.change(screen.getAllByLabelText("Normalized skill")[2], {
    target: { value: "skill:python" },
  });
  fireEvent.change(screen.getAllByLabelText("How is it requested?")[2], {
    target: { value: "preferred" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save mentions & next" }));

  await waitFor(() => expect(saved).toBe(true));
  const submission = requests.find((request) => request.url.endsWith("/label"));
  expect(JSON.parse(String(submission?.init?.body))).toMatchObject({
    decision: "annotated",
    mentions: [
      {
        start_char: start,
        end_char: start + 6,
        surface: "Python",
        skill_id: "skill:python",
        unmapped_label: null,
        requirement: "required",
      },
      {
        start_char: sqlStart,
        end_char: sqlStart + 3,
        surface: "SQL",
        skill_id: "skill:sql",
        requirement: "mentioned",
      },
      {
        surface: "Python",
        skill_id: "skill:python",
        requirement: "preferred",
      },
    ],
  });
  expect(
    await screen.findByText(/No unreviewed tech roles remain/),
  ).toBeInTheDocument();
});

test("explains when the private skill review API is unavailable", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Local review is unavailable" }),
    })),
  );
  render(<SkillWorkspace apiBaseUrl="/api/v1" />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Start the local review backend",
  );
});

test.each(["model", "taxonomy_match"])(
  "reveals %s proposals only on request and records assisted review",
  async (origin) => {
    const requests: Array<{ url: string; init?: RequestInit }> = [];
    let saved = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        requests.push({ url, init });
        if (url.endsWith("/status"))
          return {
            ok: true,
            json: async () => ({
              total: 1,
              annotated: 0,
              no_explicit_skills: 0,
              deferred: 0,
              pending: 1,
            }),
          };
        if (url.endsWith("/taxonomy"))
          return {
            ok: true,
            json: async () => ({
              version: "local-skills/v1",
              terms: [{ id: "skill:python", name: "Python" }],
            }),
          };
        if (url.endsWith("/labelled"))
          return { ok: true, json: async () => [] };
        if (url.endsWith("/next"))
          return {
            ok: true,
            json: async () =>
              saved
                ? null
                : {
                    vacancy_key: "tech-role",
                    source_message_index: 3,
                    title: "Developer",
                    description_text: "Python required.",
                    observed_at: null,
                    partition: "development",
                    label: null,
                    suggestions_available: true,
                    blind_pilot: false,
                  },
          };
        if (url.endsWith("/suggestions"))
          return {
            ok: true,
            json: async () => ({
              state: "available",
              proposal: {
                vacancy_key: "tech-role",
                run_id: "run-1",
                model_id: "test-model",
                model_revision: "test-sha",
                suggestions: [
                  {
                    start_char: 0,
                    end_char: 6,
                    surface: "Python",
                    skill_id: "skill:python",
                    unmapped_label: null,
                    requirement: "unclear",
                    model_score: origin === "model" ? 0.8 : null,
                    origin,
                    entity_label: "skill",
                  },
                ],
              },
            }),
          };
        if (url.endsWith("/label")) {
          saved = true;
          return { ok: true, json: async () => ({ label: {} }) };
        }
        throw new Error(`Unexpected URL: ${url}`);
      }),
    );
    render(<SkillWorkspace apiBaseUrl="/api/v1" />);
    await screen.findByLabelText("Verified vacancy text");
    expect(requests.some((row) => row.url.endsWith("/suggestions"))).toBe(
      false,
    );
    expect(
      screen.queryByRole("button", { name: "Add suggestion" }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Show model suggestions" }),
    );
    const addSuggestion = await screen.findByRole("button", {
      name: "Add suggestion",
    });
    expect(
      screen.getByText(
        origin === "model"
          ? /Model span score 0.80/
          : /Vocabulary match · no model score/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(addSuggestion);
    expect(screen.getByLabelText("Normalized skill")).toHaveValue(
      "skill:python",
    );
    expect(screen.getByLabelText("How is it requested?")).toHaveValue(
      "unclear",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Save mentions & next" }),
    );
    await waitFor(() => expect(saved).toBe(true));
    const submission = requests.find((row) => row.url.endsWith("/label"));
    expect(JSON.parse(String(submission?.init?.body))).toMatchObject({
      review_method: "assisted",
      suggestion_run_id: "run-1",
      mentions: [{ surface: "Python", skill_id: "skill:python" }],
    });
  },
);
