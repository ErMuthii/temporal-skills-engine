import { Button } from "@/components/ui/button";
import { useState } from "react";
import { useApiFetch } from "./authApi";

interface Curation {
  taxonomy_version: string;
  terms: Array<{
    term: string;
    mentions: number;
    existing_alias_name: string | null;
    occurrences: Array<{ vacancy_key: string; title: string }>;
  }>;
  boundary_whitespace_review: Array<{ vacancy_key: string }>;
}

export default function SkillCuration({
  url,
  onReview,
}: {
  url: string;
  onReview: (key: string) => void;
}) {
  const apiFetch = useApiFetch();
  const [data, setData] = useState<Curation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const response = await apiFetch(url);
      if (!response.ok)
        throw new Error(
          `Curation could not load (${response.status}). Check the local API and try again.`,
        );
      setData((await response.json()) as Curation);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Curation could not load. Try again.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <details className="skill-curation">
      <summary>Vocabulary curation · unmapped terms and span checks</summary>
      <p>
        Review these suggestions against the source. Loading this list does not
        change any saved label.
      </p>
      <Button
        variant="secondary"
        type="button"
        disabled={loading}
        onClick={() => void load()}
      >
        {loading
          ? "Loading curation…"
          : data
            ? "Refresh curation"
            : "Load curation queue"}
      </Button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p role="status">
            {data.terms.length} distinct unmapped terms ·{" "}
            {data.taxonomy_version}
          </p>
          {data.terms.length === 0 && (
            <p>No unmapped terms in completed labels for this queue.</p>
          )}
          <ul className="curation-list">
            {data.terms.map((term) => (
              <li key={term.term}>
                <strong>{term.term}</strong> · {term.mentions} mention
                {term.mentions === 1 ? "" : "s"}
                <p>
                  {term.existing_alias_name
                    ? `Available mapping: ${term.existing_alias_name}. Verify the context before selecting it.`
                    : "No exact vocabulary mapping. Keep unmapped until the meaning is clear."}
                </p>
                {[
                  ...new Map(
                    term.occurrences.map((row) => [row.vacancy_key, row]),
                  ).values(),
                ].map((row) => (
                  <Button
                    variant="secondary"
                    type="button"
                    key={row.vacancy_key}
                    onClick={() => onReview(row.vacancy_key)}
                  >
                    Review {row.title}
                  </Button>
                ))}
              </li>
            ))}
          </ul>
          {data.boundary_whitespace_review.length > 0 && (
            <div>
              <h3>Whitespace at skill boundaries</h3>
              <p>
                Check exact phrase boundaries; the source text must remain
                unchanged.
              </p>
              {data.boundary_whitespace_review.map((row, index) => (
                <Button
                  variant="secondary"
                  type="button"
                  key={`${row.vacancy_key}-${index}`}
                  onClick={() => onReview(row.vacancy_key)}
                >
                  Review flagged span {index + 1}
                </Button>
              ))}
            </div>
          )}
        </>
      )}
    </details>
  );
}
