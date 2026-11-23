import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { CareerLayout } from "../CareerApp";

vi.mock("@clerk/react", () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn: true, getToken: async () => "t" }),
  SignIn: () => null,
  SignUp: () => null,
  UserButton: () => <button type="button">Account menu</button>,
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderLayout() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => ({ is_admin: false }) })),
  );
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route element={<CareerLayout />}>
          <Route index element={<Link to="/skills">Open skills</Link>} />
          <Route path="skills" element={<p>Skills page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

test("the menu button controls the links, and the account menu never hides inside it", () => {
  renderLayout();
  const menu = screen.getByRole("button", { name: "Menu" });
  expect(menu).toHaveAttribute("aria-expanded", "false");
  expect(menu).toHaveAttribute("aria-controls", "career-nav");
  const nav = screen.getByRole("navigation", { name: "Student navigation" });
  expect(nav).toHaveAttribute("data-open", "false");
  expect(nav).not.toContainElement(
    screen.getByRole("button", { name: "Account menu" }),
  );

  fireEvent.click(menu);
  expect(screen.getByRole("button", { name: "Close" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  expect(nav).toHaveAttribute("data-open", "true");
  expect(within(nav).getByRole("link", { name: "My skills" })).toBeInTheDocument();
  // Resetting is an action, not a destination: it lives beside the filters, not in the menu.
  expect(within(nav).queryByRole("link", { name: "Reset my choices" })).toBeNull();
  const link = within(nav).getByRole("link", { name: "My skills" });
  link.focus();
  fireEvent.keyDown(link, { key: "Escape" });
  expect(menu).toHaveFocus();
  expect(nav).toHaveAttribute("data-open", "false");
});

test("choosing a destination closes the menu", () => {
  renderLayout();
  fireEvent.click(screen.getByRole("button", { name: "Menu" }));
  fireEvent.click(screen.getByRole("link", { name: "Skills" }));
  expect(screen.getByText("Skills page")).toBeInTheDocument();
  expect(screen.getByRole("navigation", { name: "Student navigation" })).toHaveAttribute(
    "data-open",
    "false",
  );
});

test("only administrators see the curriculum link", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => ({ is_admin: true }) })),
  );
  render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route element={<CareerLayout />}>
          <Route index element={<p>Home</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByRole("link", { name: "Curriculum gap" })).toHaveAttribute(
    "href",
    "/curriculum",
  );
  cleanup();
  renderLayout();
  expect(screen.queryByRole("link", { name: "Curriculum gap" })).not.toBeInTheDocument();
});
