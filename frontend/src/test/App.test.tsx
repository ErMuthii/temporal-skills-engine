import { render, screen } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import App from "../App.tsx";

afterEach(() => {
  vi.unstubAllGlobals();
});

test("shows a successful API connection", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: "healthy",
        service: "Temporal Skills Engine",
        environment: "test",
      }),
    }),
  );

  render(<App />);

  expect(
    screen.getByRole("heading", { name: "Temporal Skills Engine" }),
  ).toBeInTheDocument();
  expect(await screen.findByText("API connected · test")).toBeInTheDocument();
});
