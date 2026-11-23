import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { RoleFamily } from "./CareerApp";
import { apiBaseUrl } from "./apiBaseUrl";
import { readApi, type ApiFetch } from "./authApi";
import { formatPostedDate } from "./careerFormat";
import { ExcerptText, safeExternalUrl, type Evidence } from "./ExcerptText";

const pilotSkills: {
  id: string;
  name: string;
  pathways: readonly { id: RoleFamily; label: string }[];
}[] = [
  {
    id: "skill:azure",
    name: "Azure",
    pathways: [{ id: "infrastructure", label: "Infrastructure" }],
  },
  {
    id: "skill:python",
    name: "Python",
    pathways: [
      { id: "data_ai", label: "Data & AI" },
      { id: "software_engineering", label: "Software Engineering" },
    ],
  },
];

export function LearningTaskLinks() {
  return (
    <section
      className="career-learning-tasks career-learning-links"
      aria-labelledby="learning-links-title"
    >
      <h2 id="learning-links-title">What to learn next</h2>
      <p>
        Open any skill to see tasks supported by job descriptions. Start with
        these examples.
      </p>
      <div>
        {pilotSkills.flatMap((skill) =>
          skill.pathways.map((pathway) => (
            <Link
              key={pathway.id}
              to={`/skills?${new URLSearchParams({
                skill: skill.id,
                role: pathway.id,
                window: "all",
                country: "",
                kind: "all",
              })}`}
            >
              {skill.name} · {pathway.label}
            </Link>
          )),
        )}
      </div>
    </section>
  );
}

type Result = {
  state:
    | "available"
    | "preparing"
    | "unavailable"
    | "insufficient_evidence"
    | "not_applicable";
  matching_postings: number;
  items: {
    id: string;
    title: string;
    practice: string;
    postings: number;
    examples: Evidence[];
  }[];
};

type TaskScope = {
  apiFetch: ApiFetch;
  batchId: string;
  role: string | null;
  country?: string | null;
  period?: string | null;
  targetRole?: string | null;
};

export function LearningTaskShortlist({
  skills,
  ...scope
}: TaskScope & {
  skills: { skill_id: string; name: string }[];
}) {
  const [open, setOpen] = useState(false);
  if (!skills.length) return null;
  return (
    <details
      className="career-learning-shortlist"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        What to learn next · Check {Math.min(skills.length, 3)} suggested{" "}
        {skills.length === 1 ? "skill" : "skills"}
      </summary>
      {open &&
        skills
          .slice(0, 3)
          .map((skill) => (
            <LearningTasks
              key={skill.skill_id}
              {...scope}
              skillId={skill.skill_id}
              skillName={skill.name}
              compact
            />
          ))}
    </details>
  );
}

export default function LearningTasks({
  apiFetch,
  batchId,
  skillId,
  skillName,
  role,
  country,
  period,
  targetRole,
  compact = false,
}: TaskScope & {
  skillId: string;
  skillName: string;
  compact?: boolean;
}) {
  const query = new URLSearchParams();
  if (role) query.set("role", role);
  if (country) query.set("country", country);
  if (period) query.set("period", period);
  if (targetRole) query.set("target_role", targetRole);
  const endpoint = `${apiBaseUrl}/market/batches/${encodeURIComponent(batchId)}/skills/${encodeURIComponent(skillId)}/learning-tasks${query.size ? `?${query}` : ""}`;
  const [response, setResponse] = useState<{
    endpoint: string;
    data: Result | null;
  } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let poll: number | undefined;
    const deadline = Date.now() + 10 * 60_000;
    function load() {
      void readApi<Result>(apiFetch, endpoint, { signal: controller.signal })
        .then((data) => {
          if (controller.signal.aborted) return;
          if (data.state === "preparing" && Date.now() >= deadline) {
            setResponse({ endpoint, data: null });
            return;
          }
          setResponse({ endpoint, data });
          if (data.state === "preparing") poll = window.setTimeout(load, 5_000);
        })
        .catch(() => {
          if (!controller.signal.aborted) setResponse({ endpoint, data: null });
        });
    }
    load();
    return () => {
      controller.abort();
      window.clearTimeout(poll);
    };
  }, [apiFetch, endpoint, attempt]);

  const current = response?.endpoint === endpoint ? response : null;
  return (
    <section
      className="career-learning-tasks"
      aria-label={`What to learn next in ${skillName}`}
    >
      <h3>{compact ? skillName : "What to learn next"}</h3>
      {!current ? (
        <p role="status">Checking descriptions for specific tasks…</p>
      ) : !current.data ? (
        <p role="status">
          Learning suggestions are unavailable.{" "}
          <button
            type="button"
            onClick={() => {
              setResponse(null);
              setAttempt((n) => n + 1);
            }}
          >
            Try again
          </button>
        </p>
      ) : current.data.state === "preparing" ? (
        <p role="status">
          Preparing evidence from all postings naming {skillName}…
        </p>
      ) : current.data.state === "unavailable" ? (
        <p>Task suggestions are unavailable for this batch.</p>
      ) : current.data.state === "not_applicable" ? (
        <p>
          This entry describes a field or credential. Choose a specific tool or
          technical practice to find tasks.
        </p>
      ) : current.data.state === "insufficient_evidence" ? (
        <p>
          Checked all {current.data.matching_postings.toLocaleString()}{" "}
          postings naming {skillName}. No specific task matched the evidence
          threshold in this view.
        </p>
      ) : (
        <>
          <p>
            Based on all {current.data.matching_postings.toLocaleString()}{" "}
            distinct postings naming {skillName} in this view. A posting can
            support several tasks.
          </p>
          <ul>
            {current.data.items
              .slice(0, compact ? 1 : undefined)
              .map((item) => (
                <li key={item.id}>
                  <h4>{item.title}</h4>
                  <p>
                    <strong>Practice suggestion</strong> {item.practice}
                  </p>
                  <details>
                    <summary>
                      {item.postings.toLocaleString()} supporting postings · See
                      excerpts
                    </summary>
                    {item.examples.map((example) => {
                      const source = safeExternalUrl(example.source_url);
                      return (
                        <blockquote key={example.posting_key}>
                          <ExcerptText item={example} />
                          <footer>
                            {source ? (
                              <a
                                href={source}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {example.title}
                              </a>
                            ) : (
                              example.title
                            )}
                            {" · "}
                            {formatPostedDate(example.posted_at)}
                          </footer>
                        </blockquote>
                      );
                    })}
                  </details>
                </li>
              ))}
          </ul>
        </>
      )}
    </section>
  );
}
