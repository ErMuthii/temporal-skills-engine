import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import CareerGap, { type SkillsGap } from "../CareerGap";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const skill = (id: string, name: string, share: number, known: boolean) => ({
  skill_id: id,
  name,
  kind: "tool" as const,
  postings: share * 10,
  share_pct: share,
  known,
  latest_change: id === "sql" ? { period: "2026-09", points: 1.5 } : null,
});

const gap: SkillsGap = {
  gap_id: "g1",
  filters: {
    role: "data_ai",
    role_label: "data and AI",
    country: null,
    kind: "all",
  },
  profile: {
    state: "complete",
    window: {
      periods: ["2026-06", "2026-09"],
      start: "2026-06",
      end: "2026-09",
    },
    incomplete_periods: [],
    total_postings: 1000,
    without_tracked_skills_pct: 5,
    minimum_sample: 30,
    percentage_definition:
      "100 × distinct postings naming the skill / all postings",
  },
  coverage: {
    covered: 1,
    top_n: 3,
    minimum_skill_postings: 30,
    pct: 33.33,
    share_weighted_pct: 47.5,
  },
  top_skills: [
    skill("python", "Python", 65, true),
    skill("sql", "SQL", 40, false),
    skill("docker", "Docker", 32, false),
  ],
  gaps: [skill("sql", "SQL", 40, false), skill("docker", "Docker", 32, false)],
  other_known: [
    { ...skill("rust", "Rust", 0, true), share_pct: null, postings: 0 },
  ],
  alongside: {
    items: [
      {
        skill_id: "kubernetes",
        name: "Kubernetes",
        kind: "tool",
        with_skill: "Docker",
        both_postings: 120,
        with_postings: 200,
        conditional_pct: 60,
        share_pct: 15,
        lift: 4,
      },
    ],
    scope: "data and AI postings in every location, 2026-06 to 2026-09",
    method: "Chosen over popularity by a held-out hit@5 check.",
  },
  posting_match: {
    postings_with_tracked_skills: 900,
    thresholds: [
      { at_least_pct: 50, postings: 90, share_pct: 10 },
      { at_least_pct: 70, postings: 18, share_pct: 2 },
      { at_least_pct: 90, postings: 9, share_pct: 1 },
    ],
    examples: [
      {
        posting_key: "p1",
        title: "Data Analyst",
        company: "Example Ltd",
        source_url: "https://jobs.example.org/1",
        posted_at: "2026-09-02T00:00:00Z",
        country: "Kenya",
        named_skills: 4,
        covered_pct: 75,
        covered: ["Python", "SQL", "Git"],
        missing: ["Tableau"],
      },
    ],
    definition: "Share of each posting's named skills you marked.",
    example_rule:
      "Examples name at least 3 tracked skills. They are dated and may be closed.",
  },
  provenance: {
    batch_id: "b1",
    source_url: "https://example.org/dataset",
    source_version: "v1",
    taxonomy_version: "local-skills/v5",
    extraction_method: "dictionary",
  },
  caveats: ["A mention is not a requirement."],
  limitations: ["Sampled source."],
};

const roles = {
  role_version: "title-roles/v1-test",
  minimum_postings: 100,
  note: "Roles come from job titles automatically.",
  roles: [
    {
      role_id: "data_engineer",
      family: "data_ai",
      name: "Data engineer",
      postings: 5541,
      has_profile: true,
    },
    {
      role_id: "bi_developer",
      family: "data_ai",
      name: "Business intelligence developer",
      postings: 88,
      has_profile: false,
    },
    {
      role_id: "android_developer",
      family: "mobile_development",
      name: "Android developer",
      postings: 539,
      has_profile: true,
    },
  ],
};
const nearest = {
  method: "Cosine similarity between the skills you marked and each profile.",
  targets: [
    {
      kind: "role",
      family: "mobile_development",
      target_role: "android_developer",
      label: "Android developer",
      postings: 539,
      similarity: 0.4,
      shared_skills: ["Kotlin"],
      shared_count: 1,
    },
    {
      kind: "pathway",
      family: "data_ai",
      target_role: null,
      label: "data and AI",
      postings: 26421,
      similarity: 0.35,
      shared_skills: ["Python"],
      shared_count: 1,
    },
  ],
};

function mockApi(
  roleFamily: string | null,
  body: SkillsGap = gap,
  options: { pdfStatus?: number; nearestBody?: unknown; savedRole?: string } = {},
) {
  let preferences = {
    role_family: roleFamily,
    target_role: options.savedRole ?? null,
    known_skill_ids: ["python", "rust"],
  };
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/account/preferences")) {
      if (init?.method === "PUT") preferences = JSON.parse(String(init.body));
      return { ok: true, json: async () => preferences };
    }
    if (url.endsWith("/market/batches"))
      return {
        ok: true,
        json: async () => ({
          items: [{ batch_id: "b1", status: "completed" }],
        }),
      };
    if (url.includes("/market/batches/b1/gap.pdf?"))
      return options.pdfStatus
        ? {
            ok: false,
            status: options.pdfStatus,
            json: async () => ({ detail: "No measured coverage" }),
          }
        : {
            ok: true,
            status: 200,
            headers: new Headers({
              "Content-Disposition":
                'attachment; filename="skills-gap-data-ai-g1.pdf"',
            }),
            blob: async () => new Blob(["%PDF-"], { type: "application/pdf" }),
            json: async () => ({}),
          };
    if (url.includes("/market/batches/b1/gap?"))
      return { ok: true, json: async () => body };
    if (url.endsWith("/market/batches/b1/roles"))
      return { ok: true, json: async () => roles };
    if (url.endsWith("/market/batches/b1/nearest"))
      return { ok: true, json: async () => options.nearestBody ?? nearest };
    throw new Error("Unexpected request: " + url);
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

function renderGap(entry = "/gap") {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/gap" element={<CareerGap />} />
      </Routes>
    </MemoryRouter>,
  );
}

test("the Explore role link focuses the gap report target picker", async () => {
  mockApi(null);
  renderGap("/gap#career-mygap-target");
  expect(await screen.findByRole("heading", {
    name: "Which pathway are you aiming for?",
  })).toHaveFocus();
});

test("without a focus the student picks a target, which is saved and compared", async () => {
  const fetcher = mockApi(null);
  renderGap();
  const picker = await screen.findByRole("group", {
    name: "Which pathway are you aiming for?",
  });
  fireEvent.click(within(picker).getByRole("button", { name: "Data & AI" }));
  await waitFor(() => {
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({
      role_family: "data_ai",
      target_role: null,
      known_skill_ids: ["python", "rust"],
    });
  });
  expect(
    await screen.findByRole("region", { name: "Data & AI" }),
  ).toBeInTheDocument();
  const gapUrl = String(
    fetcher.mock.calls.find(([url]) => String(url).includes("/gap?"))?.[0],
  );
  expect(gapUrl).toContain("role=data_ai");
  expect(gapUrl).toContain("kind=all");
});

test("a report link opens the specific role without saving it as the user's target", async () => {
  const fetcher = mockApi("mobile_development");
  renderGap("/gap?role=data_ai&kind=tool&country=&target_role=data_engineer");
  await screen.findByRole("region", { name: "Data & AI" });
  const requests = fetcher.mock.calls.filter(([url]) => url.includes("/gap?"));
  expect(requests).toHaveLength(1);
  expect(requests[0][0]).toContain("role=data_ai&kind=tool&target_role=data_engineer");
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
});

test("a whole-pathway report link clears the role and restores its country", async () => {
  const fetcher = mockApi("data_ai", gap, { savedRole: "data_engineer" });
  renderGap("/gap?role=data_ai&kind=tool&country=United+Kingdom&target_role=");
  await screen.findByRole("region", { name: "Data & AI" });
  const requests = fetcher.mock.calls.filter(([url]) => url.includes("/gap?"));
  expect(requests).toHaveLength(1);
  expect(requests[0][0]).toContain("role=data_ai&kind=tool&country=United+Kingdom");
  expect(requests[0][0]).not.toContain("target_role");
});

test("the page previews the report and the PDF download is the main action", async () => {
  mockApi("data_ai");
  renderGap();
  const preview = await screen.findByRole("region", { name: "Data & AI" });
  expect(
    screen.getByRole("heading", { level: 1, name: "My gap report" }),
  ).toBeInTheDocument();
  expect(screen.getByText(/Jun–Sep 2026 combined/)).toBeInTheDocument();
  expect(preview).toHaveTextContent(
    "1 of the 3 skills these postings name most often",
  );
  expect(preview).toHaveTextContent("Your profile has 2 marked skills.");
  expect(within(preview).getByRole("img", { name: "47.5% weighted coverage" })).toBeVisible();
  expect(preview).toHaveTextContent("across 1,000 postings.");
  expect(preview).toHaveTextContent(
    "You have at least half the named skills in 10% of these postings.",
  );
  const gapList = within(preview).getByRole("list", { name: "Biggest gaps" });
  const gaps = within(gapList).getAllByRole("listitem");
  expect(gaps[0]).toHaveTextContent("SQL40% of postings");
  expect(within(gaps[0]).getByRole("link", { name: "SQL" })).toHaveAttribute(
    "href",
    "/skills?skill=sql&role=data_ai",
  );
  // The full lists live in the PDF, not on the page.
  expect(
    screen.queryByRole("region", { name: "Postings you already mostly match" }),
  ).toBeNull();
  const full = screen.getByRole("complementary", { name: "Full report" });
  expect(full).toHaveTextContent(
    "All 2 gaps, with each skill's latest monthly change",
  );
  expect(full).toHaveTextContent("1 skill often named alongside yours");
  expect(full).toHaveTextContent("Example postings you already mostly match");
  expect(
    within(full).getByRole("button", { name: /Download full report/ }),
  ).toBeEnabled();
});

test("downloading fetches the signed-in PDF and saves it under the server's file name", async () => {
  const fetcher = mockApi("data_ai");
  const created = vi.fn(() => "blob:report");
  const revoked = vi.fn();
  // jsdom has no object URLs; add them for this test only.
  const objectUrls = URL as unknown as Record<string, unknown>;
  Object.assign(objectUrls, {
    createObjectURL: created,
    revokeObjectURL: revoked,
  });
  const clicks: string[] = [];
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(`${this.download}|${this.href}`);
    });
  renderGap();
  const button = await screen.findByRole("button", {
    name: /Download full report/,
  });
  fireEvent.click(button);
  await waitFor(() =>
    expect(clicks).toEqual(["skills-gap-data-ai-g1.pdf|blob:report"]),
  );
  const pdfUrl = String(
    fetcher.mock.calls.find(([url]) => String(url).includes("gap.pdf"))?.[0],
  );
  expect(pdfUrl).toContain("/market/batches/b1/gap.pdf?role=data_ai&kind=all");
  expect(revoked).toHaveBeenCalledWith("blob:report");
  click.mockRestore();
  delete objectUrls.createObjectURL;
  delete objectUrls.revokeObjectURL;
});

test("a failed download says why and the page stays usable", async () => {
  mockApi("data_ai", gap, { pdfStatus: 404 });
  renderGap();
  fireEvent.click(
    await screen.findByRole("button", { name: /Download full report/ }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "No measured coverage",
  );
  expect(
    screen.getByRole("button", { name: /Download full report/ }),
  ).toBeEnabled();
});

test("an empty comparison does not imply saved skills are missing", async () => {
  mockApi("data_ai", {
    ...gap,
    filters: { ...gap.filters, country: "Kenya" },
    profile: { ...gap.profile, total_postings: 44 },
    coverage: {
      covered: 0,
      top_n: 0,
      minimum_skill_postings: 7,
      pct: null,
      share_weighted_pct: null,
    },
    top_skills: [],
    gaps: [],
  });
  renderGap("/gap?country=Kenya");
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("No comparable skills in this view");
  expect(alert).toHaveTextContent("You have 2 marked skills");
  expect(screen.queryByText(/0 of 0/)).toBeNull();
  expect(
    within(alert).getByRole("button", { name: "Use all locations" }),
  ).toBeInTheDocument();
});

test("a small location sample is withheld with a way back to all locations", async () => {
  mockApi("data_ai", {
    ...gap,
    filters: { ...gap.filters, country: "Kenya" },
    profile: {
      ...gap.profile,
      state: "insufficient_sample",
      total_postings: 18,
    },
    coverage: null,
    top_skills: [],
    gaps: [],
    posting_match: null,
  });
  renderGap("/gap?country=Kenya");
  expect(
    await screen.findByText("Too few postings to compare"),
  ).toBeInTheDocument();
  expect(
    screen.getByText(/number 18 across Jun–Sep 2026; at least 30 are needed/),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Use all locations" }),
  ).toBeInTheDocument();
});

test("a role inside the pathway narrows the comparison and is saved", async () => {
  const fetcher = mockApi("data_ai");
  renderGap();
  const narrow = await screen.findByRole("group", {
    name: "Narrow to a role (optional)",
  });
  // Roles below the posting floor are not offered.
  expect(
    within(narrow).queryByRole("button", { name: /Business intelligence/ }),
  ).toBeNull();
  expect(
    within(narrow).getByRole("button", { name: "Whole pathway" }),
  ).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(
    within(narrow).getByRole("button", { name: "Data engineer" }),
  );
  await waitFor(() => {
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      role_family: "data_ai",
      target_role: "data_engineer",
    });
  });
  await waitFor(() => {
    const urls = fetcher.mock.calls.map(([url]) => String(url));
    expect(
      urls.some(
        (url) =>
          url.includes("/gap?") && url.includes("target_role=data_engineer"),
      ),
    ).toBe(true);
  });
});

test("the closest pathways and roles can be chosen as the target", async () => {
  const fetcher = mockApi(null);
  renderGap();
  const closest = await screen.findByRole("region", {
    name: "Not sure? Closest to your skills",
  });
  const items = within(closest).getAllByRole("listitem");
  expect(items[0]).toHaveTextContent("Android developer");
  expect(items[1]).toHaveTextContent("Data & AI");
  expect(items[0]).toHaveTextContent("Role in Mobile development");
  expect(items[0]).toHaveTextContent(
    "Shares Kotlin · similarity 0.40 · 539 postings",
  );
  fireEvent.click(
    within(items[0]).getByRole("button", { name: "Compare with this" }),
  );
  await waitFor(() => {
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      role_family: "mobile_development",
      target_role: "android_developer",
    });
  });
});

test("a trained model ranks pathways with its reasons while roles keep shared skills", async () => {
  const fetcher = mockApi(null, gap, {
    nearestBody: {
      ...nearest,
      classifier: {
        state: "ready",
        method: "A logistic regression trained on the skills named in 81,618 postings.",
        skills_unknown_to_model: 1,
        pathways: [
          {
            family: "data_ai",
            label: "data and AI",
            score_pct: 61.4,
            supporting: [{ skill_id: "python", name: "Python", weight: 1.2 }],
            opposing: [{ skill_id: "rust", name: "Rust", weight: -0.3 }],
          },
          {
            family: "software_engineering",
            label: "software engineering",
            score_pct: 20.1,
            supporting: [],
            opposing: [],
          },
        ],
      },
    },
  });
  renderGap();
  const closest = await screen.findByRole("region", {
    name: "Not sure? Closest to your skills",
  });
  expect(
    within(closest).getByRole("heading", { name: "Pathways, by a trained model" }),
  ).toBeInTheDocument();
  const items = within(closest).getAllByRole("listitem");
  expect(items[0]).toHaveTextContent("Data & AI");
  expect(items[0]).toHaveTextContent("Model score 61 of 100");
  expect(items[0]).toHaveTextContent("Because you marked Python; Rust pulls away");
  expect(items[1]).toHaveTextContent("None of your skills point here");
  // The similarity list keeps only roles, so a pathway is never ranked twice.
  expect(items).toHaveLength(3);
  expect(items[2]).toHaveTextContent("Android developer");
  expect(closest).toHaveTextContent("1 of your skills are not known to the model");
  fireEvent.click(within(items[0]).getByRole("button", { name: "Compare with this" }));
  await waitFor(() => {
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      role_family: "data_ai",
      target_role: null,
    });
  });
});

test("the radar searches beyond the top three and only saves on request", async () => {
  const fetcher = mockApi(null, gap, {
    nearestBody: {
      ...nearest,
      targets: [
        {
          ...nearest.targets[0],
          skill_coverage: [{ group: "programming", marked: 2, total: 5 }],
        },
        {
          ...nearest.targets[0],
          target_role: "ios_developer",
          label: "iOS developer",
          skill_coverage: [{ group: "programming", marked: 1, total: 4 }],
        },
        {
          ...nearest.targets[0],
          target_role: "mobile_developer",
          label: "Mobile developer",
          skill_coverage: [{ group: "programming", marked: 3, total: 6 }],
        },
        {
          ...nearest.targets[0],
          target_role: "data_engineer",
          family: "data_ai",
          label: "Data engineer",
          skill_coverage: [
            { group: "programming", marked: 0, total: 3 },
            { group: "data", marked: 3, total: 5 },
          ],
        },
      ],
    },
  });
  renderGap();
  const radar = await screen.findByRole("region", { name: "Skill overlap by group" });
  const programming = within(radar).getByText("Programming", { selector: "dt" });
  expect(programming.parentElement).toHaveTextContent("2 of 5");
  expect(within(radar).getByText("Data", { selector: "dt" }).parentElement)
    .toHaveTextContent("No comparable skills");
  const shortcuts = within(radar).getByRole("group", { name: "Top matching roles" });
  expect(within(shortcuts).getAllByRole("button")).toHaveLength(3);
  fireEvent.click(within(shortcuts).getByRole("button", { name: "iOS developer" }));
  expect(programming.parentElement).toHaveTextContent("1 of 4");
  const search = within(radar).getByRole("combobox", { name: "Search 4 roles" });
  fireEvent.click(within(radar).getByRole("button", { name: "Show all roles" }));
  expect(await screen.findAllByRole("option")).toHaveLength(4);
  fireEvent.change(search, { target: { value: "Data" } });
  fireEvent.click(await screen.findByRole("option", { name: "Data engineer" }));
  expect(programming.parentElement).toHaveTextContent("0 of 3");
  expect(within(radar).getByText("Data", { selector: "dt" }).parentElement)
    .toHaveTextContent("3 of 5");
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
  fireEvent.click(within(radar).getByRole("button", { name: "Use as report target" }));
  await waitFor(() => {
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      role_family: "data_ai",
      target_role: "data_engineer",
    });
  });
});

test("a gap that a marked skill belongs to is labelled related and stays a gap", async () => {
  mockApi("data_ai", {
    ...gap,
    coverage: {
      ...gap.coverage!,
      via_related: 1,
      with_related_share_weighted_pct: 76.7,
    },
    gaps: [
      {
        ...skill("sql", "SQL", 40, false),
        via_related: [{ skill_id: "postgresql", name: "PostgreSQL" }],
      },
      skill("docker", "Docker", 32, false),
    ],
  });
  renderGap();
  const preview = await screen.findByRole("region", { name: "Data & AI" });
  expect(within(preview).getByRole("img", { name: "47.5% weighted coverage" })).toBeVisible();
  expect(preview).toHaveTextContent(
    "Counting 1 broader skill that a skill you marked belongs to, it would be 76.7%; those stay in your gaps.",
  );
  const gapList = within(preview).getByRole("list", { name: "Biggest gaps" });
  const items = within(gapList).getAllByRole("listitem");
  expect(items[0]).toHaveTextContent("Related: you marked PostgreSQL");
  expect(items[1]).not.toHaveTextContent("Related");
});
