import {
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

function mockApi(
  initial = {
    role_family: null as string | null,
    known_skill_ids: [] as string[],
  },
  options: { roleReport?: unknown; report?: unknown } = {},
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
            definition: "100 × distinct posts mentioning the skill / eligible posts",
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
      if (url.endsWith("/market/batches/batch-1/cv-skills"))
        return {
          ok: true,
          json: async () => ({
            batch_id: "batch-1",
            taxonomy_version: "local-skills/v5-test",
            sections_found: ["skills"],
            method: "Exact names and listed aliases",
            detections: [
              { skill_id: "python", name: "Python", kind: "language", sections: ["skills"],
                mention_count: 1, already_known: true, suggested: true,
                mentions: [{ surface: "Python", section: "skills", excerpt: "Python and React" }] },
              { skill_id: "react", name: "React", kind: "framework", sections: ["skills"],
                mention_count: 1, already_known: false, suggested: true,
                mentions: [{ surface: "React", section: "skills", excerpt: "Python and React" }] },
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
        <Route
          path="/landscape"
          element={<CareerDashboard page="landscape" />}
        />
        <Route path="/trends" element={<CareerDashboard page="trends" />} />
        <Route
          path="/my-skills"
          element={<CareerDashboard page="my-skills" />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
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

test("the landing page leads with what changed and saves the focus as it is chosen", async () => {
  const fetcher = mockApi(undefined, { roleReport: moversReport });
  renderPages();
  expect(
    await screen.findByRole("heading", {
      name: "What are employers asking for right now?",
    }),
  ).toBeInTheDocument();
  // No setup form: there is no skill search and no step to complete first.
  expect(screen.queryByRole("searchbox", { name: "Search skills" })).toBeNull();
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

  const rising = await screen.findByRole("region", { name: "Rising" });
  expect(
    within(rising).getAllByRole("link").map((link) => link.textContent),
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
    within(falling).getAllByRole("link").map((link) => link.textContent),
  ).toEqual(["Charlie", "Delta"]);
  expect(within(falling).getAllByText("down 10.0 points")).toHaveLength(2);
  expect(
    screen.getByText(/a typical skill moved about 10\.0 points, so changes near that size are small/),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Explore every skill/ })).toHaveAttribute(
    "href",
    "/landscape",
  );
  expect(screen.getByRole("link", { name: "Mark them" })).toHaveAttribute(
    "href",
    "/my-skills",
  );
});

test("skills confirmed from a CV on the first page join the ones already marked", async () => {
  const fetcher = mockApi({ role_family: null, known_skill_ids: ["python"] });
  const view = renderPages();
  const panel = await screen.findByRole("region", { name: "Find the skills your CV already names" });
  const input = view.container.querySelector<HTMLInputElement>("#career-cv-file")!;
  fireEvent.change(input, {
    target: { files: [new File(["Skills: Python and React"], "cv.txt", { type: "text/plain" })] },
  });
  fireEvent.click(await within(panel).findByRole("button", { name: "Add 1 skill to my profile" }));
  const put = await waitFor(() => {
    const call = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(call).toBeDefined();
    return call;
  });
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({
    role_family: null,
    known_skill_ids: ["python", "react"],
  });
  expect(await within(panel).findByRole("status")).toHaveTextContent("Added 1 skill");
});

test("resetting asks first and only clears after confirmation", async () => {
  const fetcher = mockApi({
    role_family: "data_ai",
    known_skill_ids: ["python"],
  });
  renderPages("/?restart=1");
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog).toHaveTextContent(/will be cleared/i);
  fireEvent.click(within(dialog).getByRole("button", { name: "Keep my choices" }));
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
  fireEvent.click(await screen.findByRole("link", { name: "Reset my choices" }));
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

test("landscape shows every named skill and opens source evidence", async () => {
  mockApi();
  renderPages("/landscape");
  expect(
    await screen.findByRole("heading", { name: "Skill landscape" }),
  ).toBeInTheDocument();
  // The ranked list is the default view; the fact strip carries the headline numbers.
  expect(
    await screen.findByRole("heading", { name: "Every skill, ranked" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Postings in Sep 2026").closest("div")).toHaveTextContent("40");
  expect(screen.getByText("Skills observed").closest("div")).toHaveTextContent("2");
  fireEvent.click(screen.getByRole("button", { name: /^Python: 30% of postings/ }));
  expect(await findExcerpt()).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /Open full trend and evidence/i }),
  ).toHaveAttribute("href", expect.stringContaining("/trends?"));

  fireEvent.click(screen.getByRole("button", { name: "Bubble overview" }));
  const visual = await screen.findByRole("group", {
    name: /Interactive skill bubbles/i,
  });
  expect(within(visual).getAllByRole("button")).toHaveLength(2);
  expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
  expect(
    screen.getByRole("combobox", { name: "Size by" }),
  ).toBeInTheDocument();
});

test("trends page keeps monthly chart and source evidence together", async () => {
  mockApi();
  renderPages("/trends?skill=python");
  expect(
    await screen.findByRole("heading", { name: "Trends & evidence" }),
  ).toBeInTheDocument();
  expect(
    await screen.findByRole("img", {
      name: /Python posting mention share by month/i,
    }),
  ).toBeInTheDocument();
  expect(await findExcerpt()).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: /Aug.*20%.*8 of 40 postings/i }),
  );
  expect(screen.getByRole("region", { name: "Filters" })).toHaveTextContent(
    "August 2026",
  );
});

test("selecting a skill shows a plain-language summary in landscape and trends", async () => {
  mockApi();
  const view = renderPages("/landscape");
  fireEvent.click(await screen.findByRole("button", { name: /^Python: 30% of postings/ }));
  expect(
    await screen.findByText(/In September 2026, Python was mentioned in 12 of 40/),
  ).toBeInTheDocument();
  expect(screen.getByText("The short version")).toBeInTheDocument();
  expect(screen.getByText("How we checked these numbers")).toBeInTheDocument();
  expect(screen.getByText(/Worded by test-writer\. Every number was re-read/)).toBeInTheDocument();
  view.unmount();

  renderPages("/trends?skill=python");
  expect(
    await screen.findByText(/In September 2026, Python was mentioned in 12 of 40/),
  ).toBeInTheDocument();
});

test("a failed summary degrades quietly and source evidence still loads", async () => {
  mockApi();
  renderPages("/landscape");
  fireEvent.click(await screen.findByRole("button", { name: /^React: 15% of postings/ }));
  expect(
    await screen.findByText(/A written summary is unavailable right now/),
  ).toBeInTheDocument();
  expect(screen.queryByText(/Explanation service down/)).not.toBeInTheDocument();
  expect(
    await screen.findByText("No source excerpts are available for these filters."),
  ).toBeInTheDocument();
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
    await screen.findByRole("heading", { name: "What are employers asking for right now?" }),
  ).toBeInTheDocument();
});


test("trends shows the summary and excerpts for the skill on screen without a click", async () => {
  mockApi();
  renderPages("/trends");
  expect(
    await screen.findByText(/In September 2026, Python was mentioned in 12 of 40/),
  ).toBeInTheDocument();
  expect(await findExcerpt()).toBeInTheDocument();
  expect(
    screen.queryByText("Select a skill to see its source excerpts."),
  ).not.toBeInTheDocument();
});

test("the location list leaves out places too small to analyse and says so", async () => {
  mockApi();
  renderPages("/landscape");
  fireEvent.click(await screen.findByRole("button", { name: "Edit filters" }));
  const select = await screen.findByRole("combobox", { name: "Geography" });
  expect(
    within(select).getByRole("option", { name: /United States/ }),
  ).toBeInTheDocument();
  expect(within(select).queryByRole("option", { name: /Kenya/ })).toBeNull();
  expect(
    screen.getByText("Only locations with at least 30 postings are listed."),
  ).toBeInTheDocument();
  expect(
    screen.getByText("Changes are in percentage points versus the previous month."),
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
    fetcher.mock.calls.some(([url]) => String(url).includes("/trends?role=data_ai")),
  ).toBe(true);
  // Python is outside the pathway report but is still the user's own marked skill.
  expect(
    await screen.findByRole("button", { name: "Remove Python from my skills" }),
  ).toBeInTheDocument();
  expect(screen.getByText("In 15% of postings", { exact: false })).toBeInTheDocument();
  expect(screen.getByText("Read example postings", { exact: false })).toBeInTheDocument();
});

test("interest, location and period carry across pages instead of resetting", async () => {
  mockApi();
  render(
    <MemoryRouter initialEntries={["/landscape"]}>
      <SharedFiltersProvider>
        <nav>
          <Link to="/trends">Go to trends</Link>
        </nav>
        <Routes>
          <Route
            path="/landscape"
            element={<CareerDashboard page="landscape" />}
          />
          <Route path="/trends" element={<CareerDashboard page="trends" />} />
        </Routes>
      </SharedFiltersProvider>
    </MemoryRouter>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit filters" }));
  const interest = await screen.findByRole("combobox", { name: "Interest" });
  fireEvent.change(interest, { target: { value: "cybersecurity" } });
  fireEvent.change(await screen.findByRole("combobox", { name: "Period" }), {
    target: { value: "2026-08" },
  });
  fireEvent.click(screen.getByRole("link", { name: "Go to trends" }));
  expect(
    await screen.findByRole("heading", { name: "Trends & evidence" }),
  ).toBeInTheDocument();
  // The collapsed summary already says what is chosen; the controls agree when opened.
  const summary = await screen.findByRole("region", { name: "Filters" });
  await waitFor(() => expect(summary).toHaveTextContent("Cybersecurity"));
  expect(summary).toHaveTextContent("August 2026");
  // The open filter panel stays open from one page to the next.
  expect(within(summary).getByRole("button", { name: "Done" })).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "Interest" })).toHaveValue(
    "cybersecurity",
  );
  expect(screen.getByRole("combobox", { name: "Period" })).toHaveValue("2026-08");
});

test("the matched skill is highlighted in its excerpt and the source link says where it goes", async () => {
  mockApi();
  renderPages("/trends");
  const quote = await findExcerpt();
  expect(quote.querySelector("mark")?.textContent).toBe("Python");
  expect(screen.getByRole("link", { name: /Read the full posting/ })).toHaveAttribute(
    "href",
    "https://example.org/post-1",
  );
  expect(screen.getByText("(opens in a new tab)")).toBeInTheDocument();
  expect(screen.getByText(/· 1 Sept 2026/)).toBeInTheDocument();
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

test("a skill type choice filters every list, keeps shares and carries across pages", async () => {
  mockApi(undefined, { report: kindedReport });
  render(
    <MemoryRouter initialEntries={["/landscape"]}>
      <SharedFiltersProvider>
        <nav>
          <Link to="/trends">Go to trends</Link>
        </nav>
        <Routes>
          <Route
            path="/landscape"
            element={<CareerDashboard page="landscape" />}
          />
          <Route path="/trends" element={<CareerDashboard page="trends" />} />
        </Routes>
      </SharedFiltersProvider>
    </MemoryRouter>,
  );
  const types = await screen.findByRole("group", { name: "Skill type" });
  expect(within(types).getByRole("button", { name: /All types\s*3/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  // Types with no skills this month are not offered.
  expect(within(types).queryByRole("button", { name: /Methodologies/ })).toBeNull();
  fireEvent.click(within(types).getByRole("button", { name: /Certifications\s*1/ }));
  expect(screen.getByText("Certifications observed").closest("div")).toHaveTextContent("1");
  expect(screen.getByRole("button", { name: /^CCNA: 5% of postings/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Python:/ })).toBeNull();
  expect(screen.getByRole("region", { name: "Filters" })).toHaveTextContent(
    "Certifications",
  );

  fireEvent.click(screen.getByRole("link", { name: "Go to trends" }));
  expect(
    await screen.findByRole("heading", { name: "Trends & evidence" }),
  ).toBeInTheDocument();
  const list = await screen.findByRole("region", { name: "Observed skills" });
  await waitFor(() => expect(list).toHaveTextContent("CCNA"));
  expect(list).not.toHaveTextContent("Python");
});

test("reports without skill types show every skill and no type switcher", async () => {
  mockApi();
  renderPages("/landscape");
  expect(
    await screen.findByRole("heading", { name: "Every skill, ranked" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Skill type" })).toBeNull();
});
