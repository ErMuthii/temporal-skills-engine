import { useEffect, useState } from "react";
import ReviewWorkspace from "./ReviewWorkspace.tsx";

type ApiState = "checking" | "connected" | "unavailable";

interface HealthResponse {
  status: string;
  service: string;
  environment: string;
}

const apiBaseUrl = import.meta.env.VITE_API_URL ?? "/api/v1";

export default function App() {
  const [apiState, setApiState] = useState<ApiState>("checking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [page, setPage] = useState<"home" | "review">("home");

  useEffect(() => {
    const controller = new AbortController();

    async function checkApi() {
      try {
        const response = await fetch(`${apiBaseUrl}/health`, {
          signal: controller.signal,
        });

        if (!response.ok) {
          throw new Error(`Health check returned ${response.status}`);
        }

        const payload = (await response.json()) as HealthResponse;
        setHealth(payload);
        setApiState("connected");
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError")
          return;
        setApiState("unavailable");
      }
    }

    void checkApi();
    return () => controller.abort();
  }, []);

  return (
    <main className={page === "review" ? "shell shell--review" : "shell"}>
      {page === "review" ? (
        <>
          <nav className="top-nav">
            <span>Temporal Skills Engine</span>
            <button onClick={() => setPage("home")}>Back to overview</button>
          </nav>
          <ReviewWorkspace apiBaseUrl={apiBaseUrl} />
        </>
      ) : (
        <section className="panel">
          <p className="eyebrow">Development environment</p>
          <h1>Temporal Skills Engine</h1>
          <p className="summary">
            Evidence-based temporal skill-gap analysis for the Kenyan technology
            labour market.
          </p>

          <div className={`status status--${apiState}`} role="status">
            <span className="status__dot" aria-hidden="true" />
            {apiState === "checking" && "Checking API connection…"}
            {apiState === "connected" &&
              `API connected · ${health?.environment}`}
            {apiState === "unavailable" && "API unavailable"}
          </div>

          <p className="next-step">
            The environment is ready when this page reports that the API is
            connected.
          </p>
          <button
            className="button button--primary home-action"
            onClick={() => setPage("review")}
            type="button"
          >
            Open local review workspace
          </button>
        </section>
      )}
    </main>
  );
}
