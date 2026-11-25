import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import LearningTasks, { LearningTaskShortlist } from "../LearningTasks";

afterEach(cleanup);

test("shows a filtered learning task and expandable, source-linked evidence", async () => {
  const apiFetch = vi.fn(
    async (_input: RequestInfo | URL) =>
      new Response(
        JSON.stringify({
          state: "available",
          matching_postings: 40,
          items: [
            {
              id: "azure-pipelines",
              title: "Build or maintain Azure Pipelines",
              practice:
                "Set up a pipeline that runs tests on each pull request.",
              postings: 5,
              examples: [
                {
                  posting_key: "one",
                  title: "Synthetic engineer",
                  source_url: "https://example.org/job",
                  posted_at: "2026-06-01",
                  excerpt: "Build CI/CD pipelines using Azure DevOps.",
                  surface: "Azure",
                },
              ],
            },
          ],
        }),
      ),
  );
  render(
    <MemoryRouter>
      <LearningTasks
        apiFetch={apiFetch}
        batchId="batch"
        skillId="skill:azure"
        skillName="Azure"
        role="infrastructure"
        country="Kenya"
        period="2026-06"
      />
    </MemoryRouter>,
  );
  await screen.findByRole("heading", {
    name: "Build or maintain Azure Pipelines",
  });
  expect(screen.getByText(/all 40 distinct postings/)).toBeInTheDocument();
  const disclosure = screen.getByText("5 supporting postings · See excerpts");
  expect(disclosure.closest("details")).not.toHaveAttribute("open");
  fireEvent.click(disclosure);
  expect(
    screen.getByRole("link", { name: "Synthetic engineer" }),
  ).toHaveAttribute("href", "https://example.org/job");
  const url = new URL(String(apiFetch.mock.calls[0][0]), "https://example.org");
  expect(url.searchParams.get("role")).toBe("infrastructure");
  expect(url.searchParams.get("country")).toBe("Kenya");
  expect(url.searchParams.get("period")).toBe("2026-06");
});

test("recovers from an unavailable request and gives an honest low-evidence state", async () => {
  const apiFetch = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(new Response("Unavailable", { status: 503 }))
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          state: "insufficient_evidence",
          matching_postings: 12,
          items: [],
        }),
      ),
    );
  render(
    <MemoryRouter>
      <LearningTasks
        apiFetch={apiFetch}
        batchId="batch"
        skillId="skill:python"
        skillName="Python"
        role="data_ai"
        targetRole="data_engineer"
      />
    </MemoryRouter>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  expect(
    await screen.findByText(/No specific task matched/),
  ).toBeInTheDocument();
  await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(2));
  expect(String(apiFetch.mock.calls[1][0])).toContain(
    "target_role=data_engineer",
  );
});

test.each(["task_excerpts", "general"])(
  "requests a practice idea on click with %s context",
  async (basis) => {
    const grounded = basis === "task_excerpts";
    const apiFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        Response.json({
          state: grounded ? "available" : "insufficient_evidence",
          practice_ideas_available: true,
          matching_postings: 40,
          items: grounded
            ? [
                {
                  id: "write-a-query",
                  title: "Group rows",
                  practice: "Count rows in a small table.",
                  postings: 5,
                  examples: [],
                },
              ]
            : [],
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          basis,
          title: "Count training rows",
          steps: ["Create a small table.", "Group rows by colour."],
          check: "The grouped counts add up to the number of rows.",
        }),
      );
    render(
      <MemoryRouter>
        <LearningTasks
          apiFetch={apiFetch}
          batchId="batch"
          skillId="skill:sql"
          skillName="SQL"
          role="data_ai"
        />
      </MemoryRouter>,
    );
    const button = await screen.findByRole("button", {
      name: grounded ? "Ask AI for an exercise" : "Get an AI practice idea",
    });
    expect(apiFetch).toHaveBeenCalledTimes(1);
    fireEvent.click(button);
    expect(await screen.findByText("Count training rows")).toBeInTheDocument();
    expect(
      screen.getByText(
        grounded
          ? /Informed by the task excerpts/
          : /No supporting job excerpts used/,
      ),
    ).toBeVisible();
    const [url, request] = apiFetch.mock.calls[1];
    expect(url).toBe(
      "/api/v1/market/batches/batch/skills/skill%3Asql/practice-idea?role=data_ai",
    );
    expect(request?.method).toBe("POST");
    expect(JSON.parse(String(request?.body))).toEqual({
      task_id: grounded ? "write-a-query" : null,
    });
  },
);

test("checks skills outside the pilot only after the shortlist is opened", async () => {
  const fetchTasks = vi.fn(
    async (_input: RequestInfo | URL) =>
      new Response(
        JSON.stringify({
          state: "insufficient_evidence",
          matching_postings: 40,
          items: [],
        }),
      ),
  );
  render(
    <MemoryRouter>
      <LearningTaskShortlist
        apiFetch={fetchTasks}
        batchId="batch"
        role={null}
        skills={[{ skill_id: "skill:react", name: "React" }]}
      />
    </MemoryRouter>,
  );
  const details = screen
    .getByText(/Check 1 suggested skill/)
    .closest("details")!;
  expect(fetchTasks).not.toHaveBeenCalled();
  details.open = true;
  fireEvent(details, new Event("toggle"));
  expect(await screen.findByText(/No specific task matched/)).toBeVisible();
  expect(String(fetchTasks.mock.calls[0][0])).toBe(
    "/api/v1/market/batches/batch/skills/skill%3Areact/learning-tasks",
  );
});

test("polls when full posting evidence is being prepared", async () => {
  vi.useFakeTimers();
  try {
    const apiFetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            state: "preparing",
            matching_postings: 0,
            items: [],
          }),
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            state: "insufficient_evidence",
            matching_postings: 1003,
            items: [],
          }),
        ),
      );
    render(
      <MemoryRouter>
        <LearningTasks
          apiFetch={apiFetch}
          batchId="batch"
          skillId="skill:python"
          skillName="Python"
          role="data_ai"
        />
      </MemoryRouter>,
    );
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(
      screen.getByText(/Preparing evidence from all postings/),
    ).toBeVisible();
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(
      screen.getByText(/Checked all 1,003 postings naming Python/),
    ).toBeVisible();
    expect(apiFetch).toHaveBeenCalledTimes(2);
  } finally {
    cleanup();
    vi.useRealTimers();
  }
});
