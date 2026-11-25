import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { CareerDashboard, SharedFiltersProvider } from "../CareerApp";
import { clearTrendReports } from "../trendReport";

const report = {
  batch_id: "batch-1",
  batch_status: "completed",
  source_url: "https://example.org/dataset",
  source_version: "v1",
  data_start: "2026-08-01",
  data_end_exclusive: "2026-10-01",
  periods: ["2026-08", "2026-09"].map((period) => ({
    period,
    total_postings: 40,
    processed_postings: 40,
    coverage_pct: 100,
    state: "complete",
    sample_sufficient: true,
  })),
  skills: [
    {
      skill_id: "python",
      name: "Python",
      unique_postings: 20,
      periods: [
        {
          period: "2026-08",
          postings_mentioning_skill: 8,
          total_postings: 40,
          share_pct: 20,
          change_percentage_points: null,
        },
        {
          period: "2026-09",
          postings_mentioning_skill: 12,
          total_postings: 40,
          share_pct: 30,
          change_percentage_points: 10,
        },
      ],
    },
    {
      skill_id: "react",
      name: "React",
      unique_postings: 10,
      periods: [
        {
          period: "2026-08",
          postings_mentioning_skill: 3,
          total_postings: 40,
          share_pct: 7.5,
          change_percentage_points: null,
        },
        {
          period: "2026-09",
          postings_mentioning_skill: 6,
          total_postings: 40,
          share_pct: 15,
          change_percentage_points: 7.5,
        },
      ],
    },
  ],
  percentage_definition:
    "100 × distinct posts mentioning the skill / eligible posts",
  limitations: ["Sampled source."],
};

const usageSentence =
  "Automate data pipelines in Python for reporting.";
const pythonUsage = {
  state: "clustered",
  sentences_used: 380,
  clusters: [
    {
      index: 0,
      size: 220,
      share_pct: 57.9,
      label_terms: ["data pipelines", "reporting"],
      co_skills: [{ skill_id: "etl", name: "ETL", share_pct: 21 }],
      examples: [
        {
          posting_key: "u1",
          title: "Data Engineer",
          company: "Sample Works",
          source_url: "https://jobs.example.org/u1",
          posted_at: "2026-07-14T00:00:00Z",
          country: null,
          surface: "Python",
          start_char: 1027,
          end_char: 1033,
          excerpt: usageSentence,
          excerpt_start_char: 1000,
          excerpt_has_more_before: true,
          excerpt_has_more_after: true,
        },
      ],
    },
    {
      index: 1,
      size: 160,
      share_pct: 42.1,
      label_terms: ["machine learning"],
      co_skills: [],
      examples: [],
    },
  ],
};

function mockApi(
  initial = {
    role_family: null as string | null,
    known_skill_ids: [] as string[],
  },
  options: { roleReport?: unknown; report?: unknown; usage?: unknown; learningTasks?: unknown } = {},
) {
  let preferences = initial;
  const fetcher = vi.fn(
    async (
      url: string,
      init?: RequestInit,
    ): Promise<{
      ok: boolean;
      status?: number;
      json: () => Promise<unknown>;
    }> => {
      if (url.endsWith("/account/preferences")) {
        if (init?.method === "PUT") preferences = JSON.parse(String(init.body));
        return { ok: true, json: async () => preferences };
      }
      if (url.endsWith("/market/github-repositories")) {
        const lookup = JSON.parse(String(init?.body));
        if (lookup.source === "rate-limited") {
          return { ok: false, status: 429, json: async () => ({ detail: "GitHub’s request limit was reached." }) };
        }
        return {
          ok: true,
          json: async () => ({
            repositories: lookup.page === 2 ? [
              { full_name: "example/older-project", url: "https://github.com/example/older-project", fork: false, primary_language: "Python" },
            ] : [
              { full_name: "example/portfolio", url: "https://github.com/example/portfolio", fork: false, primary_language: "TypeScript", pushed_at: "2026-10-01T07:00:00Z" },
              { full_name: "example/tutorial", url: "https://github.com/example/tutorial", fork: true },
            ],
            profile: lookup.source === "example" && !lookup.page ? {
              username: "Example", display_name: "Example Dev", public_repositories: 248,
              url: "https://github.com/Example", avatar_url: "https://avatars.githubusercontent.com/u/123?v=4",
            } : null,
            next_page: lookup.source === "example" && !lookup.page ? 2 : null,
            unavailable: [],
          }),
        };
      }
      if (url.endsWith("/market/batches/batch-1/github-skills")) {
        const repositories = [
          { full_name: "example/portfolio", url: "https://github.com/example/portfolio", fork: false },
        ];
        return {
          ok: true,
          json: async () => ({
            suggestions: [
              { skill_id: "python", name: "Python", repositories },
              { skill_id: "typescript", name: "TypeScript", repositories },
              { skill_id: "css", name: "CSS", repositories },
              { skill_id: null, name: "Jupyter Notebook", repositories },
            ],
            unavailable: [],
          }),
        };
      }
      if (url.endsWith("/market/batches"))
        return {
          ok: true,
          json: async () => ({
            items: [
              {
                batch_id: "batch-1",
                corpus_id: "corpus-1",
                status: "completed",
              },
            ],
          }),
        };
      if (url.includes("/facets"))
        return {
          ok: true,
          json: async () => ({
            countries: [
              {
                country: "United States",
                postings: 40,
                known_geography: true,
                minimum_total_sample_met: true,
              },
              {
                country: "Kenya",
                postings: 18,
                known_geography: true,
                minimum_total_sample_met: false,
              },
            ],
          }),
        };
      if (url.includes("/learning-tasks?") && options.learningTasks)
        return { ok: true, json: async () => options.learningTasks };
      if (url.includes("/trends?"))
        return {
          ok: true,
          json: async () =>
            options.roleReport && url.includes("role=")
              ? options.roleReport
              : (options.report ?? report),
        };
      if (url.includes("/skills/python/explanation?"))
        return {
          ok: true,
          json: async () => ({
            skill_id: "python",
            period: "2026-09",
            validated: true,
            sentences: [
              {
                text: "In September 2026, Python was mentioned in 12 of 40 tech postings (30.00%).",
                facts: [],
              },
            ],
            caveats: ["A mention is not a requirement."],
            definition:
              "100 × distinct posts mentioning the skill / eligible posts",
            writer: { provider: "groq", model: "test-writer" },
          }),
        };
      if (url.includes("/skills/react/explanation?"))
        throw new Error("Explanation service down");
      if (url.includes("/skills/python/evidence?"))
        return {
          ok: true,
          json: async () => ({
            items: [
              {
                posting_key: "post-1",
                title: "Developer",
                company: "Example",
                source_url: "https://example.org/post-1",
                posted_at: "2026-09-01",
                country: "United States",
                excerpt: "Experience with Python",
                surface: "Python",
                start_char: 116,
                end_char: 122,
                excerpt_start_char: 100,
                excerpt_has_more_before: false,
                excerpt_has_more_after: true,
              },
            ],
          }),
        };
      if (url.includes("/skills/react/evidence?"))
        return { ok: true, json: async () => ({ items: [] }) };
      if (url.includes("/skills/python/usage"))
        return { ok: true, json: async () => options.usage ?? pythonUsage };
      if (/\/skills\/[^/]+\/usage/.test(url))
        return { ok: true, json: async () => ({ state: "not_built" }) };
      if (url.endsWith("/market/batches/batch-1/cv-skills"))
        return {
          ok: true,
          json: async () => ({
            batch_id: "batch-1",
            taxonomy_version: "local-skills/v5-test",
            sections_found: ["skills"],
            method: "Exact names and listed aliases",
            detections: [
              {
                skill_id: "python",
                name: "Python",
                kind: "language",
                sections: ["skills"],
                mention_count: 1,
                already_known: true,
                suggested: true,
                mentions: [
                  {
                    surface: "Python",
                    section: "skills",
                    excerpt: "Python and React",
                  },
                ],
              },
              {
                skill_id: "react",
                name: "React",
                kind: "framework",
                sections: ["skills"],
                mention_count: 1,
                already_known: false,
                suggested: true,
                mentions: [
                  {
                    surface: "React",
                    section: "skills",
                    excerpt: "Python and React",
                  },
                ],
              },
            ],
          }),
        };
      throw new Error("Unexpected request: " + url);
    },
  );
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

// The skill is highlighted inside its excerpt, so the sentence is split across elements.
function findExcerpt() {
  return screen.findByText(
    (_, element) =>
      element?.tagName === "BLOCKQUOTE" &&
      element.textContent === "Experience with Python…",
  );
}

function renderPages(initialEntry = "/") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/" element={<CareerDashboard page="explore" />} />
        <Route path="/skills" element={<CareerDashboard page="skills" />} />
        <Route
          path="/my-skills"
          element={<CareerDashboard page="my-skills" />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  clearTrendReports();
  cleanup();
  vi.unstubAllGlobals();
});

// Five skills with enough postings to count as movers: three rose, two fell.
const moversReport = {
  ...report,
  skills: [
    ["Alpha", 30, 36],
    ["Bravo", 31, 34],
    ["Charlie", 36, 32],
    ["Delta", 35, 31],
    ["Echo", 32, 33],
  ].map(([name, before, after]) => ({
    skill_id: String(name).toLowerCase(),
    name,
    unique_postings: Number(before) + Number(after),
    periods: [
      {
        period: "2026-08",
        postings_mentioning_skill: before,
        total_postings: 40,
        share_pct: Number(before) * 2.5,
        change_percentage_points: null,
        comparison_state: "insufficient_or_incomplete_data",
      },
      {
        period: "2026-09",
        postings_mentioning_skill: after,
        total_postings: 40,
        share_pct: Number(after) * 2.5,
        change_percentage_points: (Number(after) - Number(before)) * 2.5,
        comparison_state: "comparable",
      },
    ],
  })),
};

test("Explore puts skill entry before the pathway and pooled market evidence", async () => {
  const fetcher = mockApi(undefined, { roleReport: moversReport });
  renderPages();
  expect(
    await screen.findByRole("heading", {
      level: 1,
      name: "Explore",
    }),
  ).toBeInTheDocument();
  const entry = await screen.findByRole("region", { name: "Your skills" });
  expect(await within(entry).findByRole("button", { name: "Upload a CV" })).toBeEnabled();
  expect(within(entry).getByRole("button", { name: "Import from GitHub" })).toBeEnabled();
  expect(within(entry).getByRole("link", { name: "Add manually" })).toHaveAttribute(
    "href",
    "/my-skills#career-known-search",
  );
  expect(within(entry).queryByRole("link", { name: "View my gap report" })).toBeNull();
  const target = screen.getByRole("region", { name: "Target pathway" });
  const market = screen.getByRole("region", { name: "What employers ask for" });
  const top = await within(market).findByRole("region", {
    name: "Most named in digital tech postings",
  });
  expect(
    entry.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    target.compareDocumentPosition(market) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(within(target).getByRole("link", { name: "Choose a specific role" })).toHaveAttribute(
    "href",
    "/gap#career-mygap-target",
  );
  expect(top).toHaveTextContent("Aug–Sep 2026 combined, from 80 postings.");
  expect(
    within(top)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Python25% of postings", "React11.3% of postings"]);
  expect(within(top).getByRole("link", { name: "Python" })).toHaveAttribute(
    "href",
    "/skills?skill=python",
  );
  expect(
    screen.getByText("Postings combined").closest("div"),
  ).toHaveTextContent("80");
  // Month-on-month movement is secondary, and says so when it cannot compare.
  expect(
    await screen.findByText(/not enough data yet to compare skills/),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Data & AI" }));
  const put = await waitFor(() => {
    const call = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(call).toBeDefined();
    return call;
  });
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({
    role_family: "data_ai",
    known_skill_ids: [],
  });
  expect(screen.getByRole("button", { name: "Data & AI" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  expect(
    await screen.findByRole("region", {
      name: "Most named in Data & AI postings",
    }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "Movement in September 2026" }),
  ).toBeInTheDocument();
  const rising = await screen.findByRole("region", { name: "Rising" });
  expect(
    within(rising)
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual(["Alpha", "Bravo", "Echo"]);
  expect(within(rising).getByRole("link", { name: "Alpha" })).toHaveAttribute(
    "href",
    expect.stringContaining("skill=alpha"),
  );
  expect(within(rising).getByRole("link", { name: "Alpha" })).toHaveAttribute(
    "href",
    expect.stringContaining("role=data_ai"),
  );
  const falling = screen.getByRole("region", { name: "Falling" });
  expect(
    within(falling)
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual(["Charlie", "Delta"]);
  expect(within(falling).getAllByText("down 10.0 points")).toHaveLength(2);
  expect(
    screen.getByText(
      /a typical skill moved about 10\.0 points, so changes near that size are small/,
    ),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: /Explore every skill/ }),
  ).toHaveAttribute("href", "/skills");
});

test("Add manually opens and focuses the skill search", async () => {
  mockApi();
  renderPages();
  fireEvent.click(await screen.findByRole("link", { name: "Add manually" }));
  expect(await screen.findByRole("searchbox", { name: "Add an observed skill" })).toHaveFocus();
});

test("Explore shows saved skills and links to the gap report", async () => {
  mockApi({ role_family: "data_ai", known_skill_ids: ["python"] });
  renderPages();
  const entry = within(await screen.findByRole("region", { name: "Your skills" }));
  expect(entry.getByText("1 skill saved")).toBeInTheDocument();
  expect(entry.getByRole("link", { name: "View my gap report" })).toHaveAttribute("href", "/gap");
  const top = await screen.findByRole("region", {
    name: "Most named in Data & AI postings",
  });
  const [python, react] = within(top).getAllByRole("listitem");
  expect(python).toHaveTextContent("On your list");
  expect(react).not.toHaveTextContent("On your list");
  expect(top).toHaveTextContent(
    "1 of these 2 are on your list. Your gap report compares you with the 30 most named.",
  );
});

test.each(["/", "/my-skills"])("GitHub skills are reviewed and saved from %s", async (page) => {
  const fetcher = mockApi({ role_family: null, known_skill_ids: ["python"] });
  renderPages(page);
  const panel = within(await screen.findByRole("region", { name: "Import from GitHub" }));
  fireEvent.click(panel.getByRole("button", {
    name: page === "/" ? "Import from GitHub" : "Choose repositories",
  }));
  const usernameInput = panel.getByRole("textbox", { name: "GitHub username" });
  expect(usernameInput.tagName).toBe("INPUT");
  expect(usernameInput).toHaveFocus();
  expect(panel.queryByRole("textbox", { name: "Public repository links" })).not.toBeInTheDocument();
  const githubSource = page === "/" ? "example" : "https://github.com/example/portfolio";
  if (page === "/my-skills") {
    fireEvent.click(panel.getByRole("button", { name: "Use repository links" }));
    expect(panel.getByRole("textbox", { name: "Public repository links" })).toHaveFocus();
  }
  fireEvent.change(panel.getByRole("textbox", {
    name: page === "/" ? "GitHub username" : "Public repository links",
  }), {
    target: { value: githubSource },
  });
  fireEvent.click(panel.getByRole("button", { name: "Find repositories" }));
  const repo = await panel.findByRole("checkbox", { name: "example/portfolio" });
  expect(repo).not.toBeChecked();
  fireEvent.click(repo);
  fireEvent.click(panel.getByRole("button", { name: "Check selected repositories" }));

  const typescript = await panel.findByRole("checkbox", { name: "TypeScript" });
  expect(typescript).not.toBeChecked();
  expect(panel.getByRole("checkbox", { name: "CSS" })).not.toBeChecked();
  expect(panel.queryByRole("checkbox", { name: "Python" })).not.toBeInTheDocument();
  expect(panel.queryByRole("checkbox", { name: "Jupyter Notebook" })).not.toBeInTheDocument();
  const evidence = within(typescript.closest("li")!);
  fireEvent.click(evidence.getByText("Found in 1 selected repository"));
  expect(evidence.getByRole("link", { name: "example/portfolio" }))
    .toHaveAttribute("href", "https://github.com/example/portfolio");
  expect(panel.getByRole("button", { name: "Add skills to my profile" })).toBeDisabled();
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);

  fireEvent.click(typescript);
  fireEvent.click(panel.getByRole("button", { name: "Add 1 skill to my profile" }));
  expect(await panel.findByText("Added 1 skill from GitHub.")).toBeInTheDocument();
  const lookup = fetcher.mock.calls.find(([url]) => url.endsWith("/github-repositories"));
  const scan = fetcher.mock.calls.find(([url]) => url.endsWith("/github-skills"));
  const save = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(String(lookup?.[1]?.body))).toEqual({ source: githubSource });
  expect(JSON.parse(String(scan?.[1]?.body))).toEqual({ repositories: ["example/portfolio"] });
  expect(JSON.parse(String(save?.[1]?.body))).toEqual({
    role_family: null,
    known_skill_ids: ["python", "typescript"],
  });
});

test("GitHub profile search can find older projects without losing selections", async () => {
  const fetcher = mockApi();
  renderPages();
  const panel = within(await screen.findByRole("region", { name: "Import from GitHub" }));
  fireEvent.click(panel.getByRole("button", { name: "Import from GitHub" }));
  fireEvent.change(panel.getByRole("textbox", { name: "GitHub username" }), {
    target: { value: "example" },
  });
  fireEvent.click(panel.getByRole("button", { name: "Find repositories" }));
  expect(await panel.findByRole("link", { name: "@Example" })).toHaveAttribute("href", "https://github.com/Example");
  expect(panel.getByText("248 public repositories on GitHub")).toBeInTheDocument();
  fireEvent.click(panel.getByRole("checkbox", { name: "example/portfolio" }));
  expect(panel.getByText("1 of 5 selected")).toBeInTheDocument();
  const search = panel.getByRole("searchbox", { name: "Search repositories" });
  fireEvent.change(search, { target: { value: "older" } });
  expect(panel.getByText("No matching repositories")).toBeInTheDocument();
  fireEvent.click(panel.getByRole("button", { name: "Load more repositories" }));
  fireEvent.click(await panel.findByRole("checkbox", { name: "example/older-project" }));
  expect(panel.getByText("2 of 5 selected")).toBeInTheDocument();
  fireEvent.change(search, { target: { value: "" } });
  fireEvent.change(panel.getByRole("combobox", { name: "Primary language" }), { target: { value: "Python" } });
  expect(panel.queryByRole("checkbox", { name: "example/portfolio" })).not.toBeInTheDocument();
  expect(panel.getByRole("checkbox", { name: "example/older-project" })).toBeChecked();
  fireEvent.click(panel.getByRole("button", { name: "Check selected repositories" }));
  await panel.findByText("Review detected languages");
  const scans = fetcher.mock.calls.filter(([url]) => url.endsWith("/github-skills"));
  expect(JSON.parse(String(scans[0][1]?.body)).repositories).toEqual(["example/portfolio", "example/older-project"]);
});

test("a GitHub rate limit keeps the original source input available", async () => {
  const fetcher = mockApi();
  renderPages();
  const panel = within(await screen.findByRole("region", { name: "Import from GitHub" }));
  fireEvent.click(panel.getByRole("button", { name: "Import from GitHub" }));
  const input = panel.getByRole("textbox", { name: "GitHub username" });
  fireEvent.change(input, { target: { value: "https://github.com/user/project" } });
  fireEvent.click(panel.getByRole("button", { name: "Find repositories" }));
  expect(panel.getByRole("alert")).toHaveTextContent("Enter a GitHub username");
  expect(fetcher.mock.calls.some(([url]) => url.endsWith("/github-repositories"))).toBe(false);
  fireEvent.change(input, { target: { value: "rate-limited" } });
  fireEvent.click(panel.getByRole("button", { name: "Find repositories" }));
  expect(await panel.findByRole("alert")).toHaveTextContent("GitHub’s request limit was reached.");
  expect(input).toHaveValue("rate-limited");
  expect(panel.getByRole("button", { name: "Find repositories" })).toBeEnabled();
});

test("skills confirmed from a CV on the first page join the ones already marked", async () => {
  const fetcher = mockApi({ role_family: null, known_skill_ids: ["python"] });
  const view = renderPages();
  const panel = await screen.findByRole("region", {
    name: "Your skills",
  });
  await within(panel).findByRole("button", { name: "Upload a CV" });
  const input =
    view.container.querySelector<HTMLInputElement>("#career-cv-file")!;
  fireEvent.change(input, {
    target: {
      files: [
        new File(["Skills: Python and React"], "cv.txt", {
          type: "text/plain",
        }),
      ],
    },
  });
  fireEvent.click(
    await within(panel).findByRole("button", {
      name: "Add 1 skill to my profile",
    }),
  );
  const put = await waitFor(() => {
    const call = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(call).toBeDefined();
    return call;
  });
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({
    role_family: null,
    known_skill_ids: ["python", "react"],
  });
  expect(await within(panel).findByRole("status")).toHaveTextContent(
    "Added 1 skill",
  );
  expect(within(panel).getByText("2 skills saved")).toBeInTheDocument();
});

test("resetting asks first and only clears after confirmation", async () => {
  const fetcher = mockApi({
    role_family: "data_ai",
    known_skill_ids: ["python"],
  });
  renderPages("/?restart=1");
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog).toHaveTextContent(/will be cleared/i);
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Keep my choices" }),
  );
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
  fireEvent.click(
    await screen.findByRole("link", { name: "Reset my choices" }),
  );
  fireEvent.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: "Clear my choices",
    }),
  );
  await waitFor(() =>
    expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
      true,
    ),
  );
  const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({
    role_family: null,
    known_skill_ids: [],
  });
});

test("my skills page can add and remove an observed skill", async () => {
  const fetcher = mockApi();
  renderPages("/my-skills");
  expect(
    await screen.findByRole("heading", { name: "My skills" }),
  ).toBeInTheDocument();
  fireEvent.change(
    await screen.findByRole("searchbox", { name: "Add an observed skill" }),
    { target: { value: "Pyt" } },
  );
  fireEvent.click(await screen.findByRole("button", { name: /Python/i }));
  expect(
    await screen.findByRole("button", { name: "Remove Python from my skills" }),
  ).toBeInTheDocument();
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    true,
  );
});

test("a failed profile request remains an error with a retry", async () => {
  const fetcher = mockApi();
  fetcher.mockResolvedValueOnce({
    ok: false,
    status: 503,
    json: async () => ({
      detail: "Unavailable",
      role_family: null,
      known_skill_ids: [],
    }),
  });
  renderPages();
  expect(
    await screen.findByText(/could not load your profile/i),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("heading", {
      name: "Explore",
    }),
  ).toBeInTheDocument();
});

test("my skills follows the chosen pathway but keeps marked skills from other pathways", async () => {
  const onlyReact = {
    ...report,
    skills: report.skills.filter((skill) => skill.skill_id === "react"),
  };
  const fetcher = mockApi(
    { role_family: "data_ai", known_skill_ids: ["python"] },
    { roleReport: onlyReact },
  );
  renderPages("/my-skills");
  expect(
    await screen.findByRole("heading", {
      name: "Common in Data & AI postings, not yet marked by you",
    }),
  ).toBeInTheDocument();
  expect(
    fetcher.mock.calls.some(([url]) =>
      String(url).includes("/trends?role=data_ai"),
    ),
  ).toBe(true);
  // Python is outside the pathway report but is still the user's own marked skill.
  expect(
    await screen.findByRole("button", { name: "Remove Python from my skills" }),
  ).toBeInTheDocument();
  expect(
    screen.getByText("In 15% of postings", { exact: false }),
  ).toBeInTheDocument();
  expect(
    screen.getByText("Read example postings", { exact: false }),
  ).toBeInTheDocument();
});

test("skills are ranked across every month combined, with the top skill open", async () => {
  mockApi();
  renderPages("/skills");
  expect(
    await screen.findByRole("heading", { level: 1, name: "Skills" }),
  ).toBeInTheDocument();
  expect(
    await screen.findByRole("heading", { name: "Every skill, ranked" }),
  ).toBeInTheDocument();
  // Python: (8 + 12) of (40 + 40) postings; React: (3 + 6) of 80.
  expect(
    screen.getByText("Postings combined").closest("div"),
  ).toHaveTextContent("80");
  expect(
    screen.getByRole("button", { name: /^Python: 25% of postings, 20 of 80/ }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /^React: 11\.3% of postings, 9 of 80/ }),
  ).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Filters" })).toHaveTextContent(
    "Aug–Sep 2026 combined",
  );
  // The top skill's detail is already open: pooled headline, monthly chart, summary, postings.
  const detail = screen.getByRole("region", { name: "Python" });
  expect(detail).toHaveTextContent(
    "25% of Aug–Sep 2026 postings name it (20 of 80).",
  );
  expect(
    within(detail).getByRole("img", {
      name: /Python: share of postings by month, August 2026 to September 2026/i,
    }),
  ).toBeInTheDocument();
  expect(
    await within(detail).findByText("In short, for September 2026"),
  ).toBeInTheDocument();
  expect(
    within(detail).getByText("Recent postings that name it"),
  ).toBeInTheDocument();
  expect(await findExcerpt()).toBeInTheDocument();
});

test("pooled evidence spans every month and the summary uses the latest complete one", async () => {
  const fetcher = mockApi();
  renderPages("/skills");
  await findExcerpt();
  const urls = fetcher.mock.calls.map(([url]) => String(url));
  const evidence = urls.find((url) =>
    url.includes("/skills/python/evidence?"),
  )!;
  expect(evidence).not.toContain("period=");
  const explanation = urls.find((url) =>
    url.includes("/skills/python/explanation?"),
  )!;
  expect(explanation).toContain("period=2026-09");
});

test("choosing a month in the chart switches the page to that month", async () => {
  mockApi();
  renderPages("/skills");
  fireEvent.click(await screen.findByText("Monthly figures"));
  fireEvent.click(
    await screen.findByRole("button", { name: "Show August 2026 alone" }),
  );
  const filters = screen.getByRole("region", { name: "Filters" });
  await waitFor(() => expect(filters).toHaveTextContent("August 2026"));
  expect(
    screen.getByRole("button", { name: /^Python: 20% of postings, 8 of 40/ }),
  ).toBeInTheDocument();
  expect(screen.getByText("Postings from August 2026")).toBeInTheDocument();
  fireEvent.click(
    within(filters).getByRole("button", { name: "Edit filters" }),
  );
  const period = screen.getByRole("combobox", { name: "Period" });
  expect(period).toHaveValue("2026-08");
  fireEvent.change(period, { target: { value: "all" } });
  await waitFor(() =>
    expect(filters).toHaveTextContent("Aug–Sep 2026 combined"),
  );
});

test("the monthly chart covers every month by default and can show a shorter range", async () => {
  // Fourteen months, the newest with too few postings to compare.
  const months = Array.from({ length: 14 }, (_, index) => {
    const date = new Date(Date.UTC(2025, 7 + index, 1));
    return date.toISOString().slice(0, 7);
  });
  const longReport = {
    ...report,
    data_start: "2025-08-01",
    periods: months.map((period, index) => ({
      period,
      total_postings: index === 13 ? 12 : 40,
      processed_postings: index === 13 ? 12 : 40,
      coverage_pct: 100,
      state: "complete",
      sample_sufficient: index !== 13,
    })),
    skills: report.skills.map((skill) => ({
      ...skill,
      periods: months.map((period, index) => ({
        period,
        postings_mentioning_skill: 8,
        total_postings: index === 13 ? 12 : 40,
        share_pct: index === 13 ? 66.7 : 20,
        change_percentage_points: null,
      })),
    })),
  };
  mockApi(undefined, { report: longReport });
  renderPages("/skills");
  const detail = await screen.findByRole("region", { name: "Python" });
  const ranges = within(detail).getByRole("group", { name: "Months shown" });
  expect(
    within(ranges).getByRole("button", { name: "All months" }),
  ).toHaveAttribute("aria-pressed", "true");
  expect(
    within(detail).getByRole("img", {
      name: /August 2025 to September 2026/,
    }),
  ).toBeInTheDocument();
  const table = within(detail).getByRole("table");
  expect(within(table).getAllByRole("row")).toHaveLength(15);
  const newest = within(table).getByRole("row", { name: /September 2026/ });
  expect(newest).toHaveTextContent("Small sample");
  expect(within(newest).getByRole("button")).toBeDisabled();

  fireEvent.click(within(ranges).getByRole("button", { name: "Last 4 months" }));
  expect(within(table).getAllByRole("row")).toHaveLength(5);
  expect(
    within(detail).getByRole("img", { name: /June 2026 to September 2026/ }),
  ).toBeInTheDocument();
  expect(
    within(ranges).getByRole("button", { name: "Last 12 months" }),
  ).toHaveAttribute("aria-pressed", "false");
});

test("a short batch shows no range switch", async () => {
  mockApi();
  renderPages("/skills");
  const detail = await screen.findByRole("region", { name: "Python" });
  expect(within(detail).getByRole("img", { name: /share of postings by month/ })).toBeInTheDocument();
  expect(within(detail).queryByRole("group", { name: "Months shown" })).toBeNull();
});

test("old landscape and trends links open the same skill on the month they named", async () => {
  mockApi();
  renderPages("/skills?skill=react&period=2026-09");
  const detail = await screen.findByRole("region", { name: "React" });
  expect(detail).toHaveTextContent(
    "15% of September 2026 postings name it (6 of 40).",
  );
  expect(
    await screen.findByText(/A written summary is unavailable right now/),
  ).toBeInTheDocument();
  expect(
    screen.queryByText(/Explanation service down/),
  ).not.toBeInTheDocument();
  expect(
    await screen.findByText(
      "No source excerpts are available for these filters.",
    ),
  ).toBeInTheDocument();
});

test("selecting a skill shows its checked summary and highlighted source excerpt", async () => {
  mockApi();
  renderPages("/skills");
  fireEvent.click(
    await screen.findByRole("button", { name: /^Python: 25% of postings/ }),
  );
  expect(
    await screen.findByText(
      /In September 2026, Python was mentioned in 12 of 40/,
    ),
  ).toBeInTheDocument();
  expect(screen.getByText("How we checked these numbers")).toBeInTheDocument();
  expect(
    screen.getByText(/Worded by test-writer\. Every number was re-read/),
  ).toBeInTheDocument();
  const quote = await findExcerpt();
  expect(quote.querySelector("mark")?.textContent).toBe("Python");
  expect(
    screen.getByRole("link", { name: /Read the full posting/ }),
  ).toHaveAttribute("href", "https://example.org/post-1");
  expect(screen.getByText("(opens in a new tab)")).toBeInTheDocument();
  expect(screen.getByText(/· 1 Sept 2026/)).toBeInTheDocument();
});

test("the bubble overview stays available beside the same detail panel", async () => {
  mockApi();
  renderPages("/skills");
  fireEvent.click(
    await screen.findByRole("button", { name: "Bubble overview" }),
  );
  await act(() => vi.dynamicImportSettled());
  const visual = await screen.findByRole("group", {
    name: /Interactive skill bubbles/i,
  });
  expect(within(visual).getAllByRole("button")).toHaveLength(2);
  expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "Size by" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Python" })).toBeInTheDocument();
});

test("the location list leaves out places too small to analyse and says so", async () => {
  mockApi();
  renderPages("/skills");
  fireEvent.click(await screen.findByRole("button", { name: "Edit filters" }));
  const select = await screen.findByRole("combobox", { name: "Geography" });
  expect(
    within(select).getByRole("option", { name: /United States/ }),
  ).toBeInTheDocument();
  expect(within(select).queryByRole("option", { name: /Kenya/ })).toBeNull();
  expect(
    screen.getByText("Only locations with at least 30 postings are listed."),
  ).toBeInTheDocument();
});

test("interest, location and period carry across pages instead of resetting", async () => {
  mockApi();
  render(
    <MemoryRouter initialEntries={["/skills"]}>
      <SharedFiltersProvider>
        <nav>
          <Link to="/my-skills">Go to my skills</Link>
          <Link to="/skills">Back to skills</Link>
        </nav>
        <Routes>
          <Route path="/skills" element={<CareerDashboard page="skills" />} />
          <Route
            path="/my-skills"
            element={<CareerDashboard page="my-skills" />}
          />
        </Routes>
      </SharedFiltersProvider>
    </MemoryRouter>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit filters" }));
  fireEvent.change(await screen.findByRole("combobox", { name: "Interest" }), {
    target: { value: "cybersecurity" },
  });
  fireEvent.change(await screen.findByRole("combobox", { name: "Period" }), {
    target: { value: "2026-08" },
  });
  fireEvent.click(screen.getByRole("link", { name: "Go to my skills" }));
  expect(
    await screen.findByRole("heading", { name: "My skills" }),
  ).toBeInTheDocument();
  const summary = await screen.findByRole("region", { name: "Filters" });
  await waitFor(() => expect(summary).toHaveTextContent("Cybersecurity"));
  expect(summary).toHaveTextContent("August 2026");
  fireEvent.click(screen.getByRole("link", { name: "Back to skills" }));
  await waitFor(() =>
    expect(screen.getByRole("region", { name: "Filters" })).toHaveTextContent(
      "August 2026",
    ),
  );
  expect(screen.getByRole("combobox", { name: "Period" })).toHaveValue(
    "2026-08",
  );
});

// The same two skills, classified, plus a certification named in fewer postings.
const kindedReport = {
  ...report,
  skills: [
    { ...report.skills[0], kind: "language" },
    { ...report.skills[1], kind: "framework" },
    {
      ...report.skills[1],
      skill_id: "ccna",
      name: "CCNA",
      kind: "certification",
      unique_postings: 3,
      periods: report.skills[1].periods.map((row) => ({
        ...row,
        postings_mentioning_skill: 2,
        share_pct: 5,
        change_percentage_points: null,
      })),
    },
  ],
};

test("a skill type choice filters the ranking and keeps pooled shares", async () => {
  mockApi(undefined, { report: kindedReport });
  renderPages("/skills");
  const types = await screen.findByRole("group", { name: "Skill type" });
  expect(
    within(types).getByRole("button", { name: /All types\s*3/ }),
  ).toHaveAttribute("aria-pressed", "true");
  expect(
    within(types).queryByRole("button", { name: /Methodologies/ }),
  ).toBeNull();
  fireEvent.click(
    within(types).getByRole("button", { name: /Certifications\s*1/ }),
  );
  expect(
    screen.getByText("Certifications observed").closest("div"),
  ).toHaveTextContent("1");
  // 2 + 2 of 80 postings; the denominator still counts every posting.
  expect(
    screen.getByRole("button", { name: /^CCNA: 5% of postings, 4 of 80/ }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Python:/ })).toBeNull();
  expect(screen.getByRole("region", { name: "Filters" })).toHaveTextContent(
    "Certifications",
  );
});

test("reports without skill types show every skill and no type switcher", async () => {
  mockApi();
  renderPages("/skills");
  expect(
    await screen.findByRole("heading", { name: "Every skill, ranked" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Skill type" })).toBeNull();
});


test("the skill panel shows how postings use the skill, grouped by wording", async () => {
  mockApi({ role_family: null, known_skill_ids: [] });
  renderPages("/skills?skill=python");
  const usage = await screen.findByRole("region", {
    name: "How postings use this skill",
  });
  expect(usage).toHaveTextContent(
    "Sentences naming it in 380 sampled postings fall into 2 groups by wording.",
  );
  expect(usage).toHaveTextContent("data pipelines · reporting");
  expect(usage).toHaveTextContent("≈58% of sampled postings");
  expect(usage).toHaveTextContent("Often named in the same sentence: ETL");
  expect(within(usage).getByText("Python", { selector: "mark" })).toBeInTheDocument();
  expect(usage).toHaveTextContent("not categories checked by a person");
});

test("the usage block stays hidden when groups were not built", async () => {
  mockApi(
    { role_family: null, known_skill_ids: [] },
    { usage: { state: "not_built" } },
  );
  renderPages("/skills?skill=python");
  await screen.findByRole("region", { name: "Python" });
  await waitFor(() =>
    expect(
      screen.queryByRole("status", { name: "Loading how postings use this skill" }),
    ).toBeNull(),
  );
  expect(
    screen.queryByRole("region", { name: "How postings use this skill" }),
  ).toBeNull();
});

test("My skills links from a Cybersecurity month to pooled Python learning tasks", async () => {
  const fetcher = mockApi(undefined, {
    report: {
      ...report,
      skills: report.skills.map((skill) =>
        skill.skill_id === "python" ? { ...skill, skill_id: "skill:python" } : skill,
      ),
    },
    learningTasks: {
      state: "available",
      matching_postings: 400,
      items: [{
        id: "python-analysis",
        title: "Explore and analyse data with Python",
        practice: "Summarise a dataset and chart one finding.",
        postings: 8,
        examples: [],
      }],
    },
  });
  render(
    <MemoryRouter initialEntries={["/my-skills?role=cybersecurity&country=United+States&period=2026-08&kind=tool"]}>
      <SharedFiltersProvider>
        <Routes>
          <Route path="/skills" element={<CareerDashboard page="skills" />} />
          <Route path="/my-skills" element={<CareerDashboard page="my-skills" />} />
        </Routes>
      </SharedFiltersProvider>
    </MemoryRouter>,
  );
  const links = await screen.findByRole("region", { name: "What to learn next" });
  fireEvent.click(within(links).getByRole("link", { name: "Python · Data & AI" }));
  expect(await screen.findByRole("heading", {
    name: "Explore and analyse data with Python",
  })).toBeVisible();
  expect(fetcher.mock.calls.some(([url]) =>
    url.endsWith("/skills/skill%3Apython/learning-tasks?role=data_ai"),
  )).toBe(true);
});
