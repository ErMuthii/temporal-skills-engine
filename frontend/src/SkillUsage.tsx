import { useEffect, useState } from "react";
import { readApi, type ApiFetch } from "./authApi";
import { formatPostedDate } from "./careerFormat";
import { apiBaseUrl } from "./DashboardLayout";
import { ExcerptText, type Evidence } from "./ExcerptText";
import { Skeleton } from "@/components/ui/skeleton";

type UsageCluster = {
  index: number;
  size: number;
  share_pct: number;
  label_terms: string[];
  co_skills: Array<{ skill_id: string; name: string; share_pct: number }>;
  examples: Evidence[];
};
export type SkillUsageResult = {
  state: "not_built" | "not_in_top" | "too_few" | "single" | "clustered";
  sentences_used?: number;
  clusters?: UsageCluster[];
  caveats?: string[];
};

const EXAMPLES_SHOWN = 2;

/**
 * How postings use the selected skill: groups of sentences that name it, worded alike.
 * Shown only when groups were built for this batch; otherwise it stays out of the way.
 */
export default function SkillUsage({
  apiFetch,
  batchId,
  skillId,
  role,
}: {
  apiFetch: ApiFetch;
  batchId: string;
  skillId: string;
  role: string | null;
}) {
  const [usage, setUsage] = useState<SkillUsageResult | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    setUsage(null);
    setFailed(false);
    const query = role ? `?${new URLSearchParams({ role })}` : "";
    readApi<SkillUsageResult>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${batchId}/skills/${encodeURIComponent(skillId)}/usage${query}`,
    )
      .then((body) => {
        if (active) setUsage(body);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batchId, skillId, role]);

  if (failed)
    return (
      <p className="career-usage-note">
        How postings use this skill is unavailable right now; the rest of this page is
        unaffected.
      </p>
    );
  if (usage === null)
    return (
      <div
        className="career-usage-skeleton"
        role="status"
        aria-label="Loading how postings use this skill"
      >
        <Skeleton className="h-4 w-48 max-w-full" />
        <Skeleton className="h-12 w-full" />
      </div>
    );
  if (
    usage.state === "not_built" ||
    usage.state === "not_in_top" ||
    !usage.clusters?.length
  )
    return null;
  const grouped = usage.state === "clustered";
  return (
    <section className="career-usage" aria-labelledby="career-usage-title">
      <h3 id="career-usage-title">How postings use this skill</h3>
      <p className="career-usage-lead">
        {grouped
          ? `Sentences naming it in ${usage.sentences_used} sampled postings fall into ${usage.clusters.length} groups by wording.`
          : `No clear groups in ${usage.sentences_used} sampled postings; these sentences are typical.`}
      </p>
      <ul className="career-usage-list">
        {usage.clusters.map((cluster) => (
          <li key={cluster.index}>
            {grouped && (
              <div className="career-usage-head">
                <strong>
                  {cluster.label_terms.length
                    ? cluster.label_terms.join(" · ")
                    : "Other wording"}
                </strong>
                <span>≈{Math.round(cluster.share_pct)}% of sampled postings</span>
              </div>
            )}
            {cluster.co_skills.length > 0 && (
              <p className="career-usage-co">
                Often named in the same sentence:{" "}
                {cluster.co_skills.map((skill) => skill.name).join(", ")}
              </p>
            )}
            {cluster.examples.slice(0, EXAMPLES_SHOWN).map((example) => (
              <blockquote key={example.posting_key}>
                <ExcerptText item={example} />
                <footer>
                  {example.title} · {example.company} ·{" "}
                  {formatPostedDate(example.posted_at)}
                </footer>
              </blockquote>
            ))}
          </li>
        ))}
      </ul>
      <p className="career-usage-note">
        Groups come from the wording of up to 400 sampled postings in every location; labels
        are frequent distinctive words, not categories checked by a person.
      </p>
    </section>
  );
}
