import { LearningTaskShortlist } from "./LearningTasks";
import RoleSkillRadar, { type RoleSkillCoverage } from "./RoleSkillRadar";
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Download } from "lucide-react";
import { apiBaseUrl } from "./apiBaseUrl";
import { readApi, useApiFetch } from "./authApi";
import { pathways, useSharedFilter, type RoleFamily } from "./CareerApp";
import {
  formatMonthRange,
  formatShare,
  formatShortMonth,
  postingsLabel,
} from "./careerFormat";
import {
  isKindFilter,
  KIND_LABELS,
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
  via_related?: Array<{ skill_id: string; name: string }>;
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
    minimum_skill_postings?: number;
    pct: number | null;
    share_weighted_pct: number | null;
    via_related?: number;
    with_related_share_weighted_pct?: number | null;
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
  skill_coverage?: RoleSkillCoverage[];
};
type ClassifierSkill = { skill_id: string; name: string; weight: number };
type ClassifierPathway = {
  family: RoleFamily;
  label: string;
  score_pct: number;
  supporting: ClassifierSkill[];
  opposing: ClassifierSkill[];
};
// A pathway classifier runs on every request; without it, pathways fall back to similarity.
type Classifier =
  | { state: "not_built" | "no_skills" | "no_known_features" }
  | {
      state: "ready";
      pathways: ClassifierPathway[];
      method: string;
      skills_unknown_to_model: number;
    };
type Nearest = {
  targets: NearestTarget[];
  method: string;
  classifier?: Classifier;
};

// The page previews the report; the PDF carries every gap.
const PREVIEW_GAPS = 5;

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
  const navigate = useNavigate();
  const { hash, search } = useLocation();
  const requested = new URLSearchParams(search);
  const linkedRole = requested.get("target_role");
  const targetHeadingRef = useCallback(
    (heading: HTMLHeadingElement | null) => {
      if (hash === "#career-mygap-target") heading?.focus();
    },
    [hash],
  );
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
  const [catalogue, setCatalogue] = useState<RoleCatalogue | null>();
  const [nearest, setNearest] = useState<Nearest | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const focus = pathways.some((item) => item.id === scope)
    ? (scope as RoleFamily)
    : null;
  const target = focus ?? preferences?.role_family ?? null;
  const selectedRole = catalogue?.roles.find(
    (item) => item.role_id === (linkedRole ?? preferences?.target_role),
  );
  // Links can pick a specific role or explicitly open the whole pathway.
  const waitingForLinkedRole = Boolean(linkedRole) && catalogue === undefined;
  const targetRole =
    selectedRole && selectedRole.family === target && selectedRole.has_profile
      ? selectedRole.role_id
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
    if (!batch || !target || waitingForLinkedRole) return;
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
    waitingForLinkedRole,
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
      if (linkedRole !== null) {
        requested.delete("target_role");
        requested.delete("role");
        navigate({ search: requested.toString() }, { replace: true });
      }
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
      <h2 id="career-mygap-target" ref={targetHeadingRef} tabIndex={-1}>
        {target
          ? "Change what you compare with"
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

  const classifier =
    nearest?.classifier?.state === "ready" ? nearest.classifier : null;
  const ranked = nearest?.targets ?? [];
  const [firstRadarRole, ...otherRadarRoles] = ranked.flatMap((item) =>
    item.kind === "role" && item.target_role && item.skill_coverage
      ? [{
          id: item.target_role,
          label: item.label,
          family: item.family,
          pathway: pathwayName(item.family),
          postings: item.postings,
          similarity: item.similarity,
          sharedSkills: item.shared_skills,
          sharedCount: item.shared_count,
          coverage: item.skill_coverage,
        }]
      : [],
  );
  const similarTargets = ranked.filter((item) =>
    item.kind === "pathway" ? !classifier : !firstRadarRole || !item.skill_coverage,
  ).slice(0, 3);
  const compareButton = (family: RoleFamily, role: string | null) =>
    family === target && role === targetRole ? (
      <span className="career-mygap-current">Comparing now</span>
    ) : (
      <button
        type="button"
        className="career-link-button"
        disabled={saving}
        onClick={() => void chooseTarget(family, role)}
      >
        Compare with this
      </button>
    );
  const closest = nearest && (firstRadarRole || classifier || similarTargets.length > 0) && (
    <section
      className="career-mygap-list-card"
      aria-labelledby="career-mygap-closest"
    >
      <h2 id="career-mygap-closest">
        {target ? "Closest to your skills" : "Not sure? Closest to your skills"}
      </h2>
      {firstRadarRole && (
        <>
          <RoleSkillRadar
            roles={[firstRadarRole, ...otherRadarRoles]}
            currentRole={targetRole}
            saving={saving}
            onUseRole={(family, roleId) => void chooseTarget(family, roleId)}
          />
          <p className="career-mygap-note">{nearest.method}</p>
        </>
      )}
      {classifier && (
        <>
          <h3 className="career-mygap-subhead">Pathways, by a trained model</h3>
          <ol className="career-mygap-closest">
            {classifier.pathways.slice(0, 3).map((item) => (
              <li key={`model:${item.family}`}>
                <div>
                  <strong>{pathwayName(item.family)}</strong>
                  <span className="career-cv-kind">
                    Model score {Math.round(item.score_pct)} of 100
                  </span>
                </div>
                <span>
                  {item.supporting.length > 0
                    ? `Because you marked ${item.supporting
                        .map((skill) => skill.name)
                        .join(", ")}`
                    : "None of your skills point here"}
                  {item.opposing.length > 0 &&
                    `; ${item.opposing.map((skill) => skill.name).join(", ")} ${
                      item.opposing.length === 1 ? "pulls" : "pull"
                    } away`}
                </span>
                {compareButton(item.family, null)}
              </li>
            ))}
          </ol>
          <p className="career-mygap-note">
            {classifier.method}
            {classifier.skills_unknown_to_model > 0 &&
              ` ${classifier.skills_unknown_to_model} of your skills are not known to the model and were left out.`}
          </p>
        </>
      )}
      {similarTargets.length > 0 && (
        <>
          {firstRadarRole && !classifier ? (
            <h3 className="career-mygap-subhead">Other matches, by shared skills</h3>
          ) : classifier ? (
            <h3 className="career-mygap-subhead">Roles, by shared skills</h3>
          ) : (
            <p>
              Pathways and roles whose postings name the skills you marked most
              often.
            </p>
          )}
          <ol className="career-mygap-closest">
            {similarTargets.map((item) => (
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
                {compareButton(item.family, item.target_role ?? null)}
              </li>
            ))}
          </ol>
          {!firstRadarRole && <p className="career-mygap-note">{nearest.method}</p>}
        </>
      )}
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
          <h1>My gap report</h1>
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
  const halfBand = gap.posting_match?.thresholds.find(
    (band) => band.at_least_pct === 50,
  );
  const includes = [
    "Skill overlap radar and exact counts by group",
    `All ${gap.gaps.length} gaps, with each skill's latest monthly change`,
    gap.alongside?.items.length
      ? `${gap.alongside.items.length} ${gap.alongside.items.length === 1 ? "skill" : "skills"} often named alongside yours`
      : null,
    gap.posting_match ? "Example postings you already mostly match" : null,
    "The pathways and roles closest to your skills",
    "Method, sources and limits",
  ].filter((item): item is string => item !== null);

  async function download() {
    if (!batch || !target) return;
    setDownloading(true);
    setDownloadError(null);
    const query = new URLSearchParams({ role: target, kind });
    if (country) query.set("country", country);
    if (targetRole) query.set("target_role", targetRole);
    try {
      const response = await apiFetch(
        `${apiBaseUrl}/market/batches/${encodeURIComponent(batch.batch_id)}/gap.pdf?${query}`,
      );
      if (!response.ok) {
        let detail = `The report could not be prepared (${response.status}).`;
        try {
          const body = (await response.json()) as { detail?: unknown };
          if (typeof body.detail === "string") detail = body.detail;
        } catch {
          // Keep the status-based message.
        }
        throw new Error(detail);
      }
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const filename =
        /filename="([^"]+)"/.exec(disposition)?.[1] ?? "skills-gap-report.pdf";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setDownloadError(
        cause instanceof Error
          ? cause.message
          : "The report could not be prepared.",
      );
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="career-page career-mygap">
      <header className="career-page-head">
        <h1>My gap report</h1>
        <p>
          {roleLabel
            ? `Your marked skills against the ${kindNote} ${roleLabel.toLowerCase()} postings (part of ${gap.filters.role_label}) name most often, in every location, ${windowLabel(gap)} combined.`
            : `Your marked skills against the ${kindNote} ${gap.filters.role_label} postings${place} name most often, ${windowLabel(gap)} combined.`}
        </p>
      </header>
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
      ) : gap.coverage.top_n === 0 ? (
        <Alert>
          <AlertTitle>No comparable skills in this view</AlertTitle>
          <AlertDescription>
            You have {known} marked {known === 1 ? "skill" : "skills"}, but no
            {" "}{kindNote} meet the support threshold among these{" "}
            {gap.profile.total_postings.toLocaleString()} postings.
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
            {kind !== "all" && (
              <>
                {" "}
                <button
                  type="button"
                  className="career-link-button"
                  onClick={() => setKind("all")}
                >
                  Show all skill types
                </button>
              </>
            )}
          </AlertDescription>
        </Alert>
      ) : (
        <section
          className="career-mygap-preview"
          aria-labelledby="career-mygap-preview-title"
        >
          <div className="career-mygap-preview-main">
            <span className="career-eyebrow">Report preview</span>
            <h2 id="career-mygap-preview-title">{name}</h2>
            <p className="career-mygap-note">
              Your profile has {known} marked {known === 1 ? "skill" : "skills"}.
              {gap.coverage.minimum_skill_postings &&
                ` Compared skills appear in at least ${gap.coverage.minimum_skill_postings} postings in this view.`}
            </p>
            <p className="career-mygap-metric">
              <strong>{formatShare(gap.coverage.share_weighted_pct ?? 0)}</strong>
              <span>Weighted skill coverage</span>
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
              You marked {gap.coverage.covered} of the {gap.coverage.top_n} {kindNote} these postings name most often.
              Coverage weights each skill by how often it appears across {postingsLabel(gap.profile.total_postings)}.
              {halfBand &&
                ` You have at least half the named skills in ${formatShare(halfBand.share_pct ?? 0)} of these postings.`}
              {(gap.coverage.via_related ?? 0) > 0 && (
                <>
                  {" "}
                  Counting {gap.coverage.via_related} broader{" "}
                  {gap.coverage.via_related === 1 ? "skill" : "skills"} that a skill you
                  marked belongs to, it would be{" "}
                  {formatShare(gap.coverage.with_related_share_weighted_pct ?? 0)}; those stay
                  in your gaps.
                </>
              )}
              {known === 0 && (
                <>
                  {" "}
                  You haven&rsquo;t marked any skills yet.{" "}
                  <Link to="/">Start from your CV</Link> or{" "}
                  <Link to="/my-skills">mark skills by hand</Link>.
                </>
              )}
            </p>

          </div>
          <aside className="career-mygap-download" aria-label="Full report">
            <h3>The full report also includes</h3>
            <ul>
              {includes.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <Button
              size="lg"
              disabled={downloading}
              onClick={() => void download()}
            >
              <Download data-icon="inline-start" />
              {downloading
                ? "Preparing your PDF…"
                : "Download full report (PDF)"}
            </Button>
            <p className="career-mygap-note">
              A4 PDF, built from the same data as this page. It includes the
              skills you marked and nothing else about you.
            </p>
            {downloadError && (
              <p className="career-mygap-error" role="alert">
                {downloadError}
              </p>
            )}
          </aside>
          {gap.gaps.length > 0 && (
            <div className="career-mygap-evidence">
              <h3 id="biggest-gaps-title">Biggest gaps</h3>
              <ol className="career-mygap-top" aria-labelledby="biggest-gaps-title">
                {gap.gaps.slice(0, PREVIEW_GAPS).map((item) => (
                  <li key={item.skill_id}>
                    <Link
                      to={
                        "/skills?" +
                        new URLSearchParams({
                          skill: item.skill_id,
                          role: target,
                        }).toString()
                      }
                    >
                      {item.name}
                    </Link>
                    <span>
                      {formatShare(item.share_pct ?? 0)} of postings
                    </span>
                    {item.via_related && item.via_related.length > 0 && (
                      <span className="career-mygap-related">
                        Related: you marked{" "}
                        {item.via_related.map((row) => row.name).join(", ")}
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}
        </section>
      )}
      {gap.coverage && <LearningTaskShortlist
        apiFetch={apiFetch}
        batchId={gap.provenance.batch_id}
        skills={gap.gaps}
        role={gap.filters.role}
        country={gap.filters.country}
        targetRole={gap.filters.target_role}
      />}
      {targetPicker}
      {closest}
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
