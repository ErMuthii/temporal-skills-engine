import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ExternalLink } from "lucide-react";
import { apiBaseUrl } from "./DashboardLayout";
import { readApi, useApiFetch } from "./authApi";
import { pathways, useSharedFilter, type RoleFamily } from "./CareerApp";
import {
  formatChange,
  formatMonthRange,
  formatPostedDate,
  formatShare,
  formatShortMonth,
  postingsLabel,
} from "./careerFormat";
import {
  isKindFilter,
  KIND_LABELS,
  KIND_SINGULAR,
  type KindFilter,
  type SkillKind,
} from "./skillKinds";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

type GapSkill = {
  skill_id: string;
  name: string;
  kind: SkillKind | null;
  postings: number;
  share_pct: number | null;
  known: boolean;
  latest_change?: { period: string; points: number } | null;
};
type PostingExample = {
  posting_key: string;
  title: string;
  company: string;
  source_url: string | null;
  posted_at: string;
  country: string | null;
  named_skills: number;
  covered_pct: number;
  covered: string[];
  missing: string[];
};
export type SkillsGap = {
  gap_id: string;
  filters: {
    role: RoleFamily;
    role_label: string;
    country: string | null;
    kind: KindFilter;
    target_role?: string | null;
    target_role_label?: string | null;
  };
  profile: {
    state: "complete" | "partial" | "insufficient_sample" | "no_data";
    window: { periods: string[]; start: string | null; end: string | null };
    incomplete_periods: string[];
    total_postings: number;
    without_tracked_skills_pct: number | null;
    minimum_sample: number;
    percentage_definition: string;
  };
  coverage: {
    covered: number;
    top_n: number;
    pct: number | null;
    share_weighted_pct: number | null;
  } | null;
  top_skills: GapSkill[];
  gaps: GapSkill[];
  other_known: GapSkill[];
  alongside: {
    items: Array<{
      skill_id: string;
      name: string;
      kind: SkillKind | null;
      with_skill: string;
      both_postings: number;
      with_postings: number;
      conditional_pct: number;
      share_pct: number;
      lift: number;
    }>;
    scope: string;
    method: string;
  } | null;
  posting_match: {
    postings_with_tracked_skills: number;
    thresholds: Array<{
      at_least_pct: number;
      postings: number;
      share_pct: number | null;
    }>;
    examples: PostingExample[];
    definition: string;
    example_rule: string;
  } | null;
  provenance: {
    batch_id: string;
    source_url: string;
    source_version: string;
    taxonomy_version: string | null;
    extraction_method: string | null;
  };
  caveats: string[];
  limitations: string[];
};
type Batch = { batch_id: string; status: string };
type Preferences = {
  role_family: RoleFamily | null;
  target_role?: string | null;
  known_skill_ids: string[];
};
type RoleOption = {
  role_id: string;
  family: RoleFamily;
  name: string;
  postings: number;
  has_profile: boolean;
};
type RoleCatalogue = {
  role_version: string | null;
  minimum_postings: number;
  roles: RoleOption[];
  note: string;
};
type NearestTarget = {
  kind: "pathway" | "role";
  family: RoleFamily;
  target_role: string | null;
  label: string;
  postings: number;
  similarity: number;
  shared_skills: string[];
  shared_count: number;
};
type Nearest = { targets: NearestTarget[]; method: string };

function safeUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:"
      ? url.toString()
      : null;
  } catch {
    return null;
  }
}

function pathwayName(role: RoleFamily): string {
  return pathways.find((item) => item.id === role)?.name ?? role;
}

function windowLabel(gap: SkillsGap): string {
  const { start, end } = gap.profile.window;
  return start && end ? formatMonthRange(start, end) : "the chosen window";
}

/**
 * The student's marked skills against the target pathway's skills, pooled over every
 * complete month. Coverage is overlap with what postings name, not readiness.
 */
export default function CareerGap() {
  const apiFetch = useApiFetch();
  const requested = new URLSearchParams(useLocation().search);
  const [scope, setScope] = useSharedFilter(
    "scope",
    "all",
    requested.get("role"),
  );
  const [country, setCountry] = useSharedFilter(
    "country",
    "",
    requested.get("country"),
  );
  const queryKind = requested.get("kind");
  const [kindValue, setKind] = useSharedFilter(
    "kind",
    "all",
    isKindFilter(queryKind) ? queryKind : null,
  );
  const kind: KindFilter = isKindFilter(kindValue) ? kindValue : "all";
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [gap, setGap] = useState<SkillsGap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [retry, setRetry] = useState(0);
  const [catalogue, setCatalogue] = useState<RoleCatalogue | null>(null);
  const [nearest, setNearest] = useState<Nearest | null>(null);
  const focus = pathways.some((item) => item.id === scope)
    ? (scope as RoleFamily)
    : null;
  const target = focus ?? preferences?.role_family ?? null;
  const savedRole = catalogue?.roles.find(
    (item) => item.role_id === preferences?.target_role,
  );
  // A saved role only applies inside its own pathway.
  const targetRole =
    savedRole && savedRole.family === target && savedRole.has_profile
      ? savedRole.role_id
      : null;

  useEffect(() => {
    if (!batch) return;
    let active = true;
    const base = `${apiBaseUrl}/market/batches/${encodeURIComponent(batch.batch_id)}`;
    void readApi<RoleCatalogue>(apiFetch, `${base}/roles`)
      .then((result) => {
        if (active) setCatalogue(result);
      })
      .catch(() => {
        // Roles are optional; the pathway view works without them.
        if (active) setCatalogue(null);
      });
    void readApi<Nearest>(apiFetch, `${base}/nearest`)
      .then((result) => {
        if (active) setNearest(result);
      })
      .catch(() => {
        if (active) setNearest(null);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, preferences?.known_skill_ids]);

  useEffect(() => {
    let active = true;
    setError(null);
    void Promise.all([
      readApi<Preferences>(apiFetch, `${apiBaseUrl}/account/preferences`),
      readApi<{ items: Batch[] }>(apiFetch, `${apiBaseUrl}/market/batches`),
    ])
      .then(([profile, batches]) => {
        if (!active) return;
        setPreferences(profile);
        const chosen =
          batches.items.find((item) => item.status === "completed") ??
          batches.items[0];
        if (!chosen)
          throw new Error("The analysed postings are not available yet.");
        setBatch(chosen);
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, retry]);

  useEffect(() => {
    if (!batch || !target) return;
    let active = true;
    setGap(null);
    setError(null);
    const query = new URLSearchParams({ role: target, kind });
    if (country) query.set("country", country);
    if (targetRole) query.set("target_role", targetRole);
    void readApi<SkillsGap>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${encodeURIComponent(batch.batch_id)}/gap?${query}`,
    )
      .then((result) => {
        if (active) setGap(result);
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [
    apiFetch,
    batch,
    target,
    targetRole,
    country,
    kind,
    retry,
    preferences?.known_skill_ids,
  ]);

  async function chooseTarget(role: RoleFamily, roleId: string | null = null) {
    if (!preferences) return;
    setScope(role);
    setSaving(true);
    try {
      const saved = await readApi<Preferences>(
        apiFetch,
        `${apiBaseUrl}/account/preferences`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ...preferences,
            role_family: role,
            target_role: roleId,
          }),
        },
      );
      setPreferences(saved);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not save your focus.",
      );
    } finally {
      setSaving(false);
    }
  }

  const roleOptions =
    catalogue?.roles.filter(
      (item) => item.family === target && item.has_profile,
    ) ?? [];

  const targetPicker = (
    <section className="career-focus" aria-labelledby="career-mygap-target">
      <h2 id="career-mygap-target">
        {target
          ? "Compare with another pathway"
          : "Which pathway are you aiming for?"}
      </h2>
      <div
        className="career-focus-chips"
        role="group"
        aria-labelledby="career-mygap-target"
      >
        {pathways.map((item) => (
          <button
            type="button"
            key={item.id}
            aria-pressed={target === item.id}
            disabled={saving}
            onClick={() => void chooseTarget(item.id)}
          >
            {item.name}
          </button>
        ))}
      </div>
      {target && roleOptions.length > 0 && (
        <>
          <h3 id="career-mygap-role">Narrow to a role (optional)</h3>
          <div
            className="career-focus-chips career-mygap-roles"
            role="group"
            aria-labelledby="career-mygap-role"
          >
            <button
              type="button"
              aria-pressed={targetRole === null}
              disabled={saving}
              onClick={() => void chooseTarget(target)}
            >
              Whole pathway
            </button>
            {roleOptions.map((item) => (
              <button
                type="button"
                key={item.role_id}
                aria-pressed={targetRole === item.role_id}
                disabled={saving}
                onClick={() => void chooseTarget(target, item.role_id)}
              >
                {item.name}
              </button>
            ))}
          </div>
          <p className="career-mygap-note">
            {catalogue?.note} Roles with fewer than{" "}
            {catalogue?.minimum_postings} postings are left out.
          </p>
        </>
      )}
    </section>
  );

  const closest = nearest && nearest.targets.length > 0 && (
    <section
      className="career-mygap-list-card"
      aria-labelledby="career-mygap-closest"
    >
      <h2 id="career-mygap-closest">
        {target ? "Closest to your skills" : "Not sure? Closest to your skills"}
      </h2>
      <p>
        Pathways and roles whose postings name the skills you marked most often.
      </p>
      <ol className="career-mygap-closest">
        {nearest.targets.slice(0, 3).map((item) => {
          const chosen =
            item.family === target && (item.target_role ?? null) === targetRole;
          return (
            <li key={`${item.kind}:${item.target_role ?? item.family}`}>
              <div>
                <strong>
                  {item.kind === "pathway"
                    ? pathwayName(item.family)
                    : item.label}
                </strong>
                <span className="career-cv-kind">
                  {item.kind === "pathway"
                    ? "Pathway"
                    : `Role in ${pathwayName(item.family)}`}
                </span>
              </div>
              <span>
                Shares {item.shared_skills.join(", ")}
                {item.shared_count > item.shared_skills.length &&
                  ` and ${item.shared_count - item.shared_skills.length} more`}{" "}
                · similarity {item.similarity.toFixed(2)} ·{" "}
                {postingsLabel(item.postings)}
              </span>
              {chosen ? (
                <span className="career-mygap-current">Comparing now</span>
              ) : (
                <button
                  type="button"
                  className="career-link-button"
                  disabled={saving}
                  onClick={() =>
                    void chooseTarget(item.family, item.target_role)
                  }
                >
                  Compare with this
                </button>
              )}
            </li>
          );
        })}
      </ol>
      <p className="career-mygap-note">{nearest.method}</p>
    </section>
  );

  if (error)
    return (
      <div className="career-page career-mygap">
        <Alert variant="destructive">
          <AlertTitle>Your gap is unavailable</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
          <Button
            variant="outline"
            onClick={() => setRetry((value) => value + 1)}
          >
            Try again
          </Button>
        </Alert>
      </div>
    );
  if (preferences && !target)
    return (
      <div className="career-page career-mygap">
        <header className="career-page-head">
          <h1>My gap</h1>
          <p>
            Choose the pathway you&rsquo;re aiming for. Your marked skills are
            compared with the skills its postings name most often.
          </p>
        </header>
        {targetPicker}
        {closest}
      </div>
    );
  if (!gap || !target)
    return (
      <div
        className="career-page career-mygap"
        role="status"
        aria-label="Preparing your gap"
      >
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );

  const roleLabel = gap.filters.target_role_label ?? null;
  const name = roleLabel ?? pathwayName(target);
  const known = preferences?.known_skill_ids.length ?? 0;
  const place = gap.filters.country ? ` in ${gap.filters.country}` : "";
  const kindNote = kind === "all" ? "skills" : KIND_LABELS[kind].toLowerCase();
  const measured = gap.profile.state === "complete" && gap.coverage;
  const covered = gap.top_skills.filter((item) => item.known);

  return (
    <div className="career-page career-mygap">
      <header className="career-page-head">
        <h1>My gap: {name}</h1>
        <p>
          {roleLabel
            ? `Your marked skills against the ${kindNote} ${roleLabel.toLowerCase()} postings (part of ${gap.filters.role_label}) name most often, in every location, ${windowLabel(gap)} combined.`
            : `Your marked skills against the ${kindNote} ${gap.filters.role_label} postings${place} name most often, ${windowLabel(gap)} combined.`}
        </p>
        {measured && (
          <dl className="career-fact-strip">
            <div>
              <dt>Postings combined</dt>
              <dd>{gap.profile.total_postings.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Months</dt>
              <dd>{windowLabel(gap)}</dd>
            </div>
            <div>
              <dt>Your marked skills</dt>
              <dd>{known.toLocaleString()}</dd>
            </div>
          </dl>
        )}
      </header>
      {targetPicker}
      {closest}
      {kind !== "all" && (
        <p className="career-mygap-note">
          Showing {KIND_LABELS[kind].toLowerCase()} only.{" "}
          <button
            type="button"
            className="career-link-button"
            onClick={() => setKind("all")}
          >
            Show all skill types
          </button>
        </p>
      )}
      {gap.profile.state === "insufficient_sample" ? (
        <Alert>
          <AlertTitle>Too few postings to compare</AlertTitle>
          <AlertDescription>
            {name} postings{place} number{" "}
            {gap.profile.total_postings.toLocaleString()} across{" "}
            {windowLabel(gap)}; at least {gap.profile.minimum_sample} are
            needed.
            {gap.filters.country && (
              <>
                {" "}
                <button
                  type="button"
                  className="career-link-button"
                  onClick={() => setCountry("")}
                >
                  Use all locations
                </button>
              </>
            )}
          </AlertDescription>
        </Alert>
      ) : gap.profile.state !== "complete" || !gap.coverage ? (
        <Alert>
          <AlertTitle>Analysis in progress</AlertTitle>
          <AlertDescription>
            Shares are withheld until extraction finishes for every month
            {gap.profile.incomplete_periods.length > 0 &&
              ` (still running: ${gap.profile.incomplete_periods.map(formatShortMonth).join(", ")})`}
            .
          </AlertDescription>
        </Alert>
      ) : (
        <>
          <section
            className="career-mygap-coverage-card"
            aria-labelledby="career-mygap-coverage"
          >
            <h2 id="career-mygap-coverage">Coverage</h2>
            <p className="career-mygap-metric">
              <strong>
                {gap.coverage.covered} of {gap.coverage.top_n}
              </strong>{" "}
              of the {kindNote} these postings name most often are on your list.
            </p>
            <div
              className="career-mygap-meter"
              role="img"
              aria-label={`${formatShare(gap.coverage.share_weighted_pct ?? 0)} weighted coverage`}
            >
              <span
                style={{ width: `${gap.coverage.share_weighted_pct ?? 0}%` }}
              />
            </div>
            <p>
              Weighted by how often each is named, that is{" "}
              {formatShare(gap.coverage.share_weighted_pct ?? 0)} coverage, from{" "}
              {postingsLabel(gap.profile.total_postings)}.
              {known === 0 && (
                <>
                  {" "}
                  You haven&rsquo;t marked any skills yet.{" "}
                  <Link to="/">Start from your CV</Link> or{" "}
                  <Link to="/my-skills">mark skills by hand</Link>.
                </>
              )}
            </p>
            {covered.length > 0 && (
              <p className="career-mygap-have">
                On your list: {covered.map((item) => item.name).join(", ")}.
              </p>
            )}
          </section>

          <section
            className="career-mygap-list-card"
            aria-labelledby="career-mygap-missing"
          >
            <h2 id="career-mygap-missing">Not yet on your list</h2>
            <p>
              Ranked by the share of {gap.filters.role_label} postings that name
              them.
            </p>
            {gap.gaps.length ? (
              <ol className="career-mygap-rows">
                {gap.gaps.map((item) => (
                  <li key={item.skill_id}>
                    <div>
                      <strong>{item.name}</strong>
                      {item.kind && (
                        <span className="career-cv-kind">
                          {KIND_SINGULAR[item.kind]}
                        </span>
                      )}
                    </div>
                    <span className="career-mygap-share">
                      In {formatShare(item.share_pct ?? 0)} of postings (
                      {item.postings.toLocaleString()} of{" "}
                      {gap.profile.total_postings.toLocaleString()})
                    </span>
                    {/* Always present so every row keeps the same columns. */}
                    <span className="career-mygap-change">
                      {item.latest_change &&
                        `${formatChange(item.latest_change.points)} in ${formatShortMonth(item.latest_change.period)}`}
                    </span>
                    <Link
                      to={
                        "/trends?" +
                        new URLSearchParams({
                          skill: item.skill_id,
                          role: target,
                        }).toString()
                      }
                    >
                      Example postings
                    </Link>
                  </li>
                ))}
              </ol>
            ) : (
              <p>You have every one of them.</p>
            )}
          </section>

          {gap.alongside && gap.alongside.items.length > 0 && (
            <section
              className="career-mygap-list-card"
              aria-labelledby="career-mygap-alongside"
            >
              <h2 id="career-mygap-alongside">
                Often named alongside your skills
              </h2>
              <p>
                Skills that postings naming one of yours also tend to name, more
                often than they appear overall.
              </p>
              <ol className="career-mygap-alongside">
                {gap.alongside.items.map((item) => (
                  <li key={item.skill_id}>
                    <strong>{item.name}</strong>
                    <span>
                      In {formatShare(item.conditional_pct)} of postings that
                      name {item.with_skill} (
                      {item.both_postings.toLocaleString()} of{" "}
                      {item.with_postings.toLocaleString()}), against{" "}
                      {formatShare(item.share_pct)} overall.
                    </span>
                  </li>
                ))}
              </ol>
              <p className="career-mygap-note">
                {gap.alongside.method} Counted across {gap.alongside.scope}.
              </p>
            </section>
          )}

          {gap.posting_match && (
            <section
              className="career-mygap-postings"
              aria-labelledby="career-mygap-match"
            >
              <h2 id="career-mygap-match">Postings you already mostly match</h2>
              <p>
                Of{" "}
                {postingsLabel(gap.posting_match.postings_with_tracked_skills)}{" "}
                that name at least one tracked skill, how many name skills that
                are mostly on your list.
              </p>
              <dl className="career-mygap-bands">
                {gap.posting_match.thresholds.map((band) => (
                  <div key={band.at_least_pct}>
                    <dt>At least {band.at_least_pct}% covered</dt>
                    <dd>
                      {formatShare(band.share_pct ?? 0)}{" "}
                      <span>({postingsLabel(band.postings)})</span>
                    </dd>
                  </div>
                ))}
              </dl>
              {gap.posting_match.examples.length > 0 && (
                <>
                  <h3>Examples</h3>
                  <p className="career-mygap-note">
                    {gap.posting_match.example_rule}
                  </p>
                  <ul className="career-mygap-examples">
                    {gap.posting_match.examples.map((example) => {
                      const url = safeUrl(example.source_url);
                      return (
                        <li key={example.posting_key}>
                          <strong>{example.title}</strong>
                          <span className="career-mygap-meta">
                            {example.company} · Posted{" "}
                            {formatPostedDate(example.posted_at)}; may be closed
                          </span>
                          <span>
                            You cover {formatShare(example.covered_pct)} of its{" "}
                            {example.named_skills} named skills.
                          </span>
                          <span>
                            Covered: {example.covered.join(", ") || "none"}
                          </span>
                          <span>
                            Missing: {example.missing.join(", ") || "none"}
                          </span>
                          {url && (
                            <a
                              href={url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              Read the posting{" "}
                              <ExternalLink aria-hidden="true" />
                              <span className="sr-only">
                                {" "}
                                (opens in a new tab)
                              </span>
                            </a>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </section>
          )}

          {gap.other_known.length > 0 && (
            <section
              className="career-mygap-list-card"
              aria-labelledby="career-mygap-other"
            >
              <h2 id="career-mygap-other">Your other skills</h2>
              <p>Marked by you, but not among the most named here.</p>
              <ul className="career-mygap-other">
                {gap.other_known.map((item) => (
                  <li key={item.skill_id}>
                    <strong>{item.name}</strong>{" "}
                    <span>
                      {item.share_pct === null
                        ? "not named in these postings"
                        : `in ${formatShare(item.share_pct)} of postings`}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      <footer className="career-method-note">
        <div>
          <strong>About this comparison</strong>
          <p>
            {gap.caveats.join(" ")} {gap.profile.percentage_definition}.
          </p>
          <details>
            <summary>Source and limitations</summary>
            <p>
              Dataset version {gap.provenance.source_version} · vocabulary{" "}
              {gap.provenance.taxonomy_version ?? "unknown"} ·{" "}
              {gap.provenance.extraction_method} matching.
            </p>
            {gap.limitations.length > 0 && <p>{gap.limitations.join(" ")}</p>}
          </details>
        </div>
      </footer>
    </div>
  );
}
