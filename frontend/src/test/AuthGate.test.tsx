import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { AdminGate, SignedInGate, SignInScreen } from "../CareerApp";
import { AuthenticatedApiProvider, useApiFetch } from "../authApi";

let isSignedIn = false;

vi.mock("@clerk/react", () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn, getToken: async () => "synthetic-token" }),
  SignIn: () => null,
  SignUp: () => null,
  UserButton: () => null,
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  isSignedIn = false;
});

test("a guest is redirected to sign-in before the student dashboard renders", async () => {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route element={<SignedInGate />}>
          <Route path="/" element={<p>Private skill trends</p>} />
        </Route>
        <Route path="/sign-in" element={<p>Sign-in page</p>} />
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByText("Sign-in page")).toBeInTheDocument();
  expect(screen.queryByText("Private skill trends")).not.toBeInTheDocument();
});

test("a PDF link restores its report filters after sign-in", async () => {
  const report = "/gap?role=data_ai&kind=tool&country=&target_role=data_engineer";
  function LocationDetails() {
    const { pathname, search } = useLocation();
    return <p>{pathname + search}</p>;
  }
  const view = () => (
    <MemoryRouter initialEntries={[report]}>
      <Routes>
        <Route element={<SignedInGate />}>
          <Route path="/gap" element={<LocationDetails />} />
        </Route>
        <Route path="/sign-in" element={<SignInScreen mode="sign-in" />} />
      </Routes>
    </MemoryRouter>
  );
  const { rerender } = render(view());
  await screen.findByRole("heading", { name: "See where your skills fit." });
  isSignedIn = true;
  rerender(view());
  expect(await screen.findByText(report)).toBeInTheDocument();
});

test("a signed-in non-admin cannot render the private workbench", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: true,
    json: async () => ({ is_admin: false }),
  })));
  render(
    <MemoryRouter initialEntries={["/admin"]}>
      <Routes>
        <Route path="/admin" element={<AdminGate />}>
          <Route index element={<p>Private annotation workbench</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByRole("heading", { name: "Admin access is restricted" })).toBeInTheDocument();
  expect(screen.queryByText("Private annotation workbench")).not.toBeInTheDocument();
});

test("API requests carry the Clerk session bearer token", async () => {
  const fetcher = vi.fn(async () => ({ ok: true }));
  vi.stubGlobal("fetch", fetcher);
  function Requester() {
    const apiFetch = useApiFetch();
    return <button onClick={() => void apiFetch("/api/v1/market/batches")}>Load batches</button>;
  }
  render(<AuthenticatedApiProvider><Requester /></AuthenticatedApiProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Load batches" }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  const [, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
  expect(new Headers(init.headers).get("Authorization")).toBe("Bearer synthetic-token");
});
