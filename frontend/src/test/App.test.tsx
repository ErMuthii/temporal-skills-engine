import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import App, { createDashboardRouter } from "../App";

const routers: ReturnType<typeof createDashboardRouter>[] = [];
const emailCounts = {
  total: 20,
  by_stratum: {
    fallback: { total: 20, pending: 17, labelled: 2, deferred: 1 },
    explicit_multi: { total: 0, pending: 0, labelled: 0, deferred: 0 },
    explicit_single: { total: 0, pending: 0, labelled: 0, deferred: 0 },
  },
};
const alert = {
  message_key: "synthetic",
  source_message_index: 1,
  source_year: "2025",
  sent_at: null,
  subject: "Synthetic email",
  lines: ["Developer", "Python required."],
  label: null,
};
function mockApi(failedQueue = false, withSkill = false) {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (failedQueue && url.includes("/status") && url.includes("train_pool"))
      return {
        ok: false,
        status: 503,
        json: async () => ({ detail: "Unavailable" }),
      };
    const payload = url.endsWith("/health")
      ? { status: "healthy", environment: "test" }
      : url.includes("/taxonomy")
        ? { version: "test/v1", terms: [] }
        : url.includes("/status")
          ? url.includes("skill-annotations")
            ? {
                total: 3,
                annotated: 1,
                no_explicit_skills: 1,
                deferred: 0,
                pending: 1,
              }
            : emailCounts
          : url.includes("/labelled")
            ? []
            : url.includes("/annotations/next")
              ? alert
              : url.includes("/skill-annotations/next")
                ? withSkill
                  ? {
                      vacancy_key: "synthetic-vacancy",
                      source_message_index: 1,
                      title: "Synthetic developer",
                      description_text: "Python required.",
                      observed_at: null,
                      partition: "development",
                      market_scope_basis: "source_curation",
                      label: null,
                    }
                  : null
                : init?.method === "PUT"
                  ? { label: {} }
                  : null;
    return { ok: true, json: async () => payload };
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}
async function mount(path = "/") {
  const router = createDashboardRouter([path]);
  routers.push(router);
  if (!router.state.initialized) {
    await new Promise<void>((resolve) => {
      const unsubscribe = router.subscribe((state) => {
        if (state.initialized) {
          unsubscribe();
          resolve();
        }
      });
    });
  }
  render(<App router={router} />);
  return router;
}
afterEach(() => {
  cleanup();
  routers.splice(0).forEach((router) => router.dispose());
  vi.unstubAllGlobals();
});

test("shows live independent queue counts and connected API", async () => {
  const fetcher = mockApi();
  await mount();
  expect(
    await screen.findByRole("heading", { name: "Development overview" }),
  ).toBeInTheDocument();
  expect(
    (await screen.findAllByText("API connected · test")).length,
  ).toBeGreaterThan(0);
  await waitFor(() =>
    expect(screen.getAllByText("2 / 20 complete")).toHaveLength(2),
  );
  expect(
    screen.getByRole("heading", { name: "Continue training-email review" }),
  ).toBeInTheDocument();
  expect(
    fetcher.mock.calls.some(([url]) => url.includes("queue=train_pool")),
  ).toBe(true);
  expect(
    fetcher.mock.calls.every(
      ([, init]) => !init?.method || init.method === "GET",
    ),
  ).toBe(true);
});

test("unavailable queues are not reported as zero completed", async () => {
  mockApi(true);
  await mount();
  await screen.findAllByText(/Queue unavailable \(503\)/);
  const row = screen.getByText("Training emails").closest("tr")!;
  expect(row).toHaveTextContent("Queue unavailable");
  expect(row).not.toHaveTextContent("0 /");
});

test("direct training URL restores the right workspace and active submenu", async () => {
  const fetcher = mockApi();
  const router = await mount("/training/emails");
  await screen.findByText("Synthetic email");
  expect(
    screen.getByRole("heading", { name: /Review job alerts · training pool/i }),
  ).toBeInTheDocument();
  const nav = await screen.findByRole("navigation", {
    name: "Development dashboard navigation",
  });
  expect(
    within(nav)
      .getAllByRole("link", { name: "Email boundaries" })
      .find((link) => link.getAttribute("href") === "/training/emails"),
  ).toHaveAttribute("aria-current", "page");
  expect(
    fetcher.mock.calls
      .filter(([url]) => url.includes("/annotations/"))
      .every(([url]) => url.includes("queue=train_pool")),
  ).toBe(true);
  await act(async () => router.navigate("/"));
  await screen.findByRole("heading", { name: "Development overview" });
  await act(async () => router.navigate(-1));
  expect(await screen.findByText("Synthetic email")).toBeInTheDocument();
});

test("changing a review queue keeps the draft until the reviewer confirms", async () => {
  const fetcher = mockApi();
  await mount("/development/emails");
  await screen.findByText("Synthetic email");
  fireEvent.click(screen.getByLabelText("One or more vacancies"));
  const queue = screen.getByRole("combobox", { name: "Review queue" });
  const changeQueue = () => fireEvent.change(queue, { target: { value: "explicit_multi" } });
  changeQueue();
  let dialog = await screen.findByRole("alertdialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(queue).toHaveValue("fallback");
  expect(screen.getByLabelText("One or more vacancies")).toBeChecked();
  changeQueue();
  dialog = await screen.findByRole("alertdialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Discard changes" }));
  await waitFor(() => expect(queue).toHaveValue("explicit_multi"));
  expect(fetcher.mock.calls.some(([url]) => url.includes("explicit_multi"))).toBe(true);
});

test("unsaved email drafts block navigation and can be kept or discarded", async () => {
  const fetcher = mockApi();
  const router = await mount("/training/emails");
  await screen.findByText("Synthetic email");
  fireEvent.click(screen.getByLabelText("One or more vacancies"));
  await screen.findByText("Unsaved changes");
  await act(async () => router.navigate("/"));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent(
    "Leave unsaved annotations?",
  );
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  await waitFor(() =>
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument(),
  );
  expect(router.state.location.pathname).toBe("/training/emails");
  await act(async () => router.navigate("/"));
  fireEvent.click(
    await screen.findByRole("button", { name: "Discard draft & leave" }),
  );
  await screen.findByRole("heading", { name: "Development overview" });
  expect(router.state.location.pathname).toBe("/");
  expect(fetcher.mock.calls.every(([, init]) => init?.method !== "PUT")).toBe(
    true,
  );
});

test("unsaved skill mentions block route changes and tab unload", async () => {
  const fetcher = mockApi(false, true);
  const router = await mount("/development/skills");
  await screen.findByRole("heading", { name: "Synthetic developer" });
  fireEvent.change(screen.getByLabelText("Find exact skill phrase"), {
    target: { value: "Python" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add exact phrase" }));
  await screen.findByText("Unsaved changes");
  const unload = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(unload);
  expect(unload.defaultPrevented).toBe(true);
  await act(async () => router.navigate("/training/skills"));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent(
    "Leave unsaved annotations?",
  );
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(router.state.location.pathname).toBe("/development/skills");
  expect(fetcher.mock.calls.every(([, init]) => init?.method !== "PUT")).toBe(
    true,
  );
});

test("saved email drafts do not block subsequent navigation", async () => {
  mockApi();
  const router = await mount("/training/emails");
  await screen.findByText("Synthetic email");
  fireEvent.click(screen.getByLabelText("No actual vacancy"));
  fireEvent.click(screen.getByRole("button", { name: "Save label & next" }));
  await screen.findByText("Label saved.");
  await waitFor(() =>
    expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument(),
  );
  await act(async () => router.navigate("/"));
  await screen.findByRole("heading", { name: "Development overview" });
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
});

test("sidebar sections collapse", async () => {
  mockApi();
  await mount();
  const nav = await screen.findByRole("navigation", {
    name: "Development dashboard navigation",
  });
  const group = within(nav).getByRole("button", { name: "Training data" });
  expect(group).toHaveAttribute("aria-expanded", "true");
  fireEvent.click(group);
  expect(group).toHaveAttribute("aria-expanded", "false");
});

test("mobile sidebar opens and closes with a visible action", async () => {
  const width = window.innerWidth;
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    value: 390,
  });
  try {
    mockApi();
    await mount();
    fireEvent.click(await screen.findByRole("button", { name: "Toggle Sidebar" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByRole("navigation", {
        name: "Development dashboard navigation",
      }),
    ).toBeInTheDocument();
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Close navigation" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  } finally {
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      value: width,
    });
  }
});

test("unknown routes offer a real return link", async () => {
  mockApi();
  const router = await mount("/not-a-workspace");
  await screen.findByRole("heading", { name: "Page not found" });
  fireEvent.click(screen.getByRole("link", { name: "Return to overview" }));
  await screen.findByRole("heading", { name: "Development overview" });
  expect(router.state.location.pathname).toBe("/");
});
