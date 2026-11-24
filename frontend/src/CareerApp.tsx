import { SignIn, SignUp, UserButton, useAuth } from "@clerk/react";
import {
  createContext,
  lazy,
  Suspense,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Link,
  NavLink,
  Navigate,
  Outlet,
  useLocation,
  useNavigate,
} from "react-router-dom";
import {
  ArrowRight,
  BriefcaseBusiness,
  BrainCircuit,
  ChevronDown,
  Cloud,
  Code2,
  Database,
  ExternalLink,
  FlaskConical,
  Plus,
  Shield,
  ShieldCheck,
  Smartphone,
} from "lucide-react";
import { apiBaseUrl } from "./apiBaseUrl";
import { readApi, useApiFetch, type ApiFetch } from "./authApi";
import { computeMovers, MOVER_MIN_POSTINGS, type MoverRow } from "./careerMovers";
import {
  countByKind,
  filterByKind,
  hasKinds,
  isKindFilter,
  KIND_LABELS,
  KIND_SINGULAR,
  type KindFilter,
  type SkillKind,
} from "./skillKinds";
import {
  POINTS_NOTE,
  deltaDirection,
  formatChange,
  formatChangeVersusPrior,
  formatDelta,
  formatMonth,
  formatMonthRange,
  formatPostedDate,
  formatShare,
  formatShortMonth,
} from "./careerFormat";
import { latestCompletePeriod, pooledSkills } from "./careerPooled";
import { readTrendReport } from "./trendReport";
import CvImport from "./CvImport";
import GitHubImport from "./GitHubImport";
import { ExcerptText, safeExternalUrl, type Evidence } from "./ExcerptText";
import SkillUsage from "./SkillUsage";
import LearningTasks, { LearningTaskLinks, LearningTaskShortlist } from "./LearningTasks";
import SkillKindSwitcher from "./SkillKindSwitcher";
import SkillRanking, { type RankedSkill } from "./SkillRanking";
import SkillTrendPreview, { SkillTrendBackdrop } from "./SkillTrendPreview";
import TemporalMark from "./components/TemporalMark";
import type {
  BubbleColor,
  BubbleSize,
  UniverseSkill,
} from "./SkillUniverse";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { ActionToast } from "./components/WorkspaceFeedback";
import { Skeleton } from "@/components/ui/skeleton";

export const pathways = [
  {
    id: "software_engineering",
    name: "Software engineering",
    detail: "Build applications, APIs and platforms.",
  },
  {
    id: "data_ai",
    name: "Data & AI",
    detail: "Work with data, analytics and machine learning.",
  },
  {
    id: "infrastructure",
    name: "Cloud & infrastructure",
    detail: "Operate systems, networks and delivery pipelines.",
  },
  {
    id: "cybersecurity",
    name: "Cybersecurity",
    detail: "Protect systems, applications and information.",
  },
  {
    id: "quality_assurance",
    name: "Quality assurance",
    detail: "Test software and improve reliability.",
  },
  {
    id: "mobile_development",
    name: "Mobile development",
    detail: "Create applications for mobile devices.",
  },
] as const;
export type RoleFamily = (typeof pathways)[number]["id"];
const pathwayIcons = {
  software_engineering: Code2,
  data_ai: BrainCircuit,
  infrastructure: Cloud,
  cybersecurity: Shield,
  quality_assurance: FlaskConical,
  mobile_development: Smartphone,
} satisfies Record<RoleFamily, typeof Code2>;
type Preferences = {
  role_family: RoleFamily | null;
  // Set on My gap; kept when skills change, cleared when the focus pathway changes.
  target_role?: string | null;
  known_skill_ids: string[];
};
export type CareerPage = "explore" | "skills" | "my-skills";
type Batch = { batch_id: string; corpus_id: string; status: string };
type Facets = {
  countries: Array<{
    country: string;
    postings: number;
    known_geography: boolean;
    minimum_total_sample_met?: boolean;
  }>;
};
type Period = {
  period: string;
  total_postings: number;
  processed_postings: number;
  coverage_pct: number | null;
  state: "complete" | "partial" | "no_data";
  sample_sufficient: boolean;
};
type SkillPeriod = {
  period: string;
  postings_mentioning_skill: number;
  total_postings: number;
  share_pct: number | null;
  change_percentage_points: number | null;
  comparison_state: string;
};
type SkillTrend = {
  skill_id: string;
  name: string;
  kind?: SkillKind | null;
  unique_postings: number;
  periods: SkillPeriod[];
};
type TrendReport = {
  batch_id: string;
  batch_status: string;
  source_url: string;
  source_version: string;
  data_start: string;
  data_end_exclusive: string;
  total_postings: number;
  processed_postings: number;
  periods: Period[];
  skills: SkillTrend[];
  percentage_definition: string;
  limitations: string[];
};
// One skill's figures in the view on screen: pooled over every month, or one month.
type SkillMetric = {
  share: number | null;
  postings: number;
  total: number;
  change: number | null;
  changePeriod: string | null;
};
type Explanation = {
  skill_id: string;
  period: string;
  validated: boolean;
  sentences: Array<{ text: string; facts: string[] }>;
  caveats: string[];
  definition: string;
  /** Who worded the sentences; numbers are always checked against the data first. */
  writer?: { provider: string; model: string | null };
};
const SkillUniverse = lazy(() => import("./SkillUniverse"));

export function LoadingPage({
  label,
  standalone = false,
  layout = "list",
  rows = 5,
}: {
  label: string;
  standalone?: boolean;
  rows?: number;
  layout?: "list" | "skills" | "my-skills";
}) {
  // Skeletons follow the shape of what replaces them: a title, a filter bar, then rows.
  const blocks = (
    <>
      {standalone && (
        <>
          <Skeleton className="h-10 w-80 max-w-full" />
          <Skeleton className="h-4 w-96 max-w-full" />
        </>
      )}
      {standalone && <Skeleton className="h-12 w-full" />}
      <div className="career-loading__panels" data-layout={layout} aria-hidden="true">
      <div className="career-loading__rows">
        {Array.from({ length: rows }, (_, row) => (
          <Skeleton key={row} className="h-10 w-full" />
        ))}
      </div>
      {layout !== "list" && <div className="career-loading__rows">
        <Skeleton className="h-8 w-2/3" /><Skeleton className="h-32 w-full" />
      </div>}
      </div>
    </>
  );
  const content = standalone ? (
    <main className="career-loading" role="status" aria-label={label}>
      {blocks}
    </main>
  ) : (
    <div className="career-loading" role="status" aria-label={label}>
      {blocks}
    </div>
  );
  // The gates render before the shell exists; without it the skeleton flashes dark.
  return standalone ? <div className="career-shell">{content}</div> : content;
}

export function SignedInGate() {
  const { isLoaded, isSignedIn } = useAuth();
  const { pathname, search } = useLocation();
  if (!isLoaded) return <LoadingPage label="Checking sign-in" standalone />;
  if (!isSignedIn) {
    const signInSearch =
      pathname === "/gap" && new URLSearchParams(search).has("target_role")
        ? "?" + new URLSearchParams({ report: pathname + search })
        : "";
    return <Navigate to={{ pathname: "/sign-in", search: signInSearch }} replace />;
  }
  return <Outlet />;
}

const authFormAppearance = {
  variables: {
    colorInput: "var(--card)",
    colorInputForeground: "var(--foreground)",
  },
  elements: {
    rootBox: { width: "100%", maxWidth: "25rem", minWidth: 0 },
    cardBox: { width: "100%", maxWidth: "100%" },
    card: { paddingInline: "clamp(1.25rem, 7vw, 2.375rem)" },
    footerActionLink: { color: "var(--primary-ink)" },
  },
};

export function SignInScreen({ mode }: { mode: "sign-in" | "sign-up" }) {
  const { isLoaded, isSignedIn } = useAuth();
  const { search } = useLocation();
  const requestedReport = new URLSearchParams(search).get("report");
  const report = requestedReport?.startsWith("/gap?") ? requestedReport : undefined;
  const reportSearch = report ? "?" + new URLSearchParams({ report }) : "";
  if (!isLoaded) return <LoadingPage label="Loading sign-in" standalone />;
  if (isSignedIn) return <Navigate to={report ?? "/"} replace />;
  return (
    <main className="career-auth-screen">
      <SkillTrendBackdrop />
      <header className="career-auth-intro">
        <span className="career-brand">
          <TemporalMark className="career-brand-mark" />
          <span className="career-wordmark">Temporal Skills</span>
        </span>
        <h1>See where your skills fit.</h1>
        <p>
          Compare what you know with the skills employers mention in tech job postings.
          No CV needed.
        </p>
      </header>
      <div className="career-auth-widget">
        {mode === "sign-in" ? (
          <SignIn
            routing="path"
            path="/sign-in"
            signUpUrl={"/sign-up" + reportSearch}
            fallbackRedirectUrl={report}
            appearance={authFormAppearance}
          />
        ) : (
          <SignUp
            routing="path"
            path="/sign-up"
            signInUrl={"/sign-in" + reportSearch}
            fallbackRedirectUrl={report}
            appearance={authFormAppearance}
          />
        )}
      </div>
      <SkillTrendPreview />
    </main>
  );
}

export function AdminGate() {
  const apiFetch = useApiFetch();
  const [state, setState] = useState<
    "loading" | "allowed" | "denied" | "error"
  >("loading");
  useEffect(() => {
    let active = true;
    void readApi<{ is_admin: boolean }>(
      apiFetch,
      `${apiBaseUrl}/account/session`,
    )
      .then((result) => {
        if (active) setState(result.is_admin ? "allowed" : "denied");
      })
      .catch(() => {
        if (active) setState("error");
      });
    return () => {
      active = false;
    };
  }, [apiFetch]);
  if (state === "loading")
    return <LoadingPage label="Checking administrator access" standalone />;
  if (state === "allowed") return <Outlet />;
  return (
    <main className="career-access-message">
      <ShieldCheck aria-hidden="true" />
      <h1>
        {state === "denied"
          ? "Admin access is restricted"
          : "Access check unavailable"}
      </h1>
      <p>
        {state === "denied"
          ? "Your account can explore trends, but it cannot open the private data workbench."
          : "We could not verify administrator access. Check the API and try again."}
      </p>
      <Button render={<Link to="/" />} nativeButton={false} role="link">
        Return to trends
      </Button>
    </main>
  );
}

type SharedFilters = {
  values: Record<string, string>;
  update: (key: string, updater: (previous: string | undefined) => string) => void;
};
const SharedFiltersContext = createContext<SharedFilters | null>(null);

// Interest, geography and period are one choice across the student pages, not three.
export function SharedFiltersProvider({ children }: { children: ReactNode }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const update = useCallback<SharedFilters["update"]>((key, updater) => {
    setValues((current) => {
      const next = updater(current[key]);
      return next === current[key] ? current : { ...current, [key]: next };
    });
  }, []);
  const shared = useMemo(() => ({ values, update }), [values, update]);
  return (
    <SharedFiltersContext.Provider value={shared}>
      {children}
    </SharedFiltersContext.Provider>
  );
}

export function useSharedFilter(key: string, initial: string, queryValue: string | null) {
  const shared = useContext(SharedFiltersContext);
  const [local, setLocal] = useState(queryValue ?? initial);
  const update = shared?.update;
  useEffect(() => {
    // A link such as /skills?role=... wins once, then the shared value takes over.
    if (queryValue === null) return;
    if (update) update(key, () => queryValue);
    else setLocal(queryValue);
  }, [update, key, queryValue]);
  const set = useCallback(
    (next: string | ((current: string) => string)) => {
      if (!update) {
        setLocal(next);
        return;
      }
      update(key, (previous) =>
        typeof next === "function"
          ? next(previous ?? queryValue ?? initial)
          : next,
      );
    },
    [update, key, queryValue, initial],
  );
  const value = shared ? (shared.values[key] ?? queryValue ?? initial) : local;
  return [value, set] as const;
}

export function CareerLayout() {
  const apiFetch = useApiFetch();
  const [isAdmin, setIsAdmin] = useState(false);
  useEffect(() => {
    let active = true;
    void readApi<{ is_admin: boolean }>(
      apiFetch,
      `${apiBaseUrl}/account/session`,
    )
      .then((result) => {
        if (active) setIsAdmin(result.is_admin);
      })
      .catch(() => {
        if (active) setIsAdmin(false);
      });
    return () => {
      active = false;
    };
  }, [apiFetch]);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuTrigger = useRef<HTMLButtonElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    setMenuOpen(false);
    const titles: Record<string, string> = {
      "/": "Explore", "/skills": "Skills", "/my-skills": "My skills",
      "/gap": "My gap report", "/curriculum": "Curriculum gap",
    };
    document.title = `${titles[pathname] ?? "Explore"} · Temporal Skills`;
  }, [pathname]);
  return (
    <SharedFiltersProvider>
    <div className="career-shell">
      <a className="skip-link" href="#career-main">
        Skip to content
      </a>
      <header
        className="career-topbar"
        onKeyDown={(event) => {
          if (event.key === "Escape" && menuOpen && !event.defaultPrevented) {
            event.preventDefault();
            setMenuOpen(false);
            menuTrigger.current?.focus();
          }
        }}
      >
        <Link className="career-brand" to="/" aria-label="Temporal Skills home">
          <TemporalMark className="career-brand-mark" />
          <span className="career-wordmark" aria-hidden="true">
            Temporal Skills
          </span>
        </Link>
        <button
          type="button"
          ref={menuTrigger}
          className="career-menu-button"
          aria-expanded={menuOpen}
          aria-controls="career-nav"
          onClick={() => setMenuOpen((open) => !open)}
        >
          {menuOpen ? "Close" : "Menu"}
        </button>
        <nav
          id="career-nav"
          aria-label="Student navigation"
          className="career-nav"
          data-open={menuOpen}
        >
          <div className="career-destinations">
            <NavLink to="/" end>Explore</NavLink>
            <NavLink to="/skills">Skills</NavLink>
            <NavLink to="/my-skills">My skills</NavLink>
            <NavLink to="/gap">My gap report</NavLink>
          </div>
          {isAdmin && (
            <div className="career-utilities">
              <NavLink to="/curriculum">Curriculum gap</NavLink>
              <Link to="/admin">Admin workbench</Link>
            </div>
          )}
        </nav>
        <div className="career-account">
          <UserButton />
        </div>
      </header>
      <main id="career-main" className="career-main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
    </SharedFiltersProvider>
  );
}

// Skills listed on Explore before "Explore every skill".
const TOP_NAMED = 10;

// Source excerpts shown before "Show more"; the rest stay one click away.
const EVIDENCE_PREVIEW = 3;

// The account API accepts at most this many known skills.
const MAX_KNOWN_SKILLS = 100;

export function CareerDashboard({ page = "explore" }: { page?: CareerPage }) {
  const apiFetch = useApiFetch();
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveNotice, setSaveNotice] = useState("");
  const dismissNotice = useCallback(() => setSaveNotice(""), []);
  const [profileRetry, setProfileRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setProfileError(null);
    void readApi<Preferences>(apiFetch, `${apiBaseUrl}/account/preferences`)
      .then((result) => {
        if (active) setPreferences(result);
      })
      .catch((error: Error) => {
        if (active) setProfileError(error.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, profileRetry]);

  async function save(next: Preferences): Promise<boolean> {
    setSaving(true);
    setSaveNotice("");
    setProfileError(null);
    try {
      const result = await readApi<Preferences>(
        apiFetch,
        `${apiBaseUrl}/account/preferences`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(next),
        },
      );
      setPreferences(result);
      return true;
    } catch (error) {
      setProfileError(
        error instanceof Error ? error.message : "Could not save your profile.",
      );
      return false;
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <LoadingPage label="Loading your profile" />;
  if (profileError && !preferences)
    return (
      <Alert variant="destructive">
        <AlertTitle>Profile unavailable</AlertTitle>
        <AlertDescription>
          We could not load your profile right now. Please try again.
        </AlertDescription>
        <Button
          variant="outline"
          onClick={() => setProfileRetry((value) => value + 1)}
        >
          Try again
        </Button>
      </Alert>
    );
  if (!preferences) return null;
  return (
    <>
    <ActionToast message={saveNotice} dismiss={dismissNotice} />
    <MarketExplorer
      page={page}
      preferences={preferences}
      saving={saving}
      profileError={profileError}
      onSaveSession={(role, knownIds) =>
        save({ role_family: role, known_skill_ids: knownIds })
      }
      onResetSession={() => save({ role_family: null, known_skill_ids: [] })}
      onAddSkills={async (skillIds) => {
        // Imports join the skills already on the profile.
        const known = [...new Set([...preferences.known_skill_ids, ...skillIds])];
        if (known.length > MAX_KNOWN_SKILLS) {
          setProfileError(
            `Your profile holds up to ${MAX_KNOWN_SKILLS} skills. Untick some, or remove ` +
              "skills on My skills first.",
          );
          return false;
        }
        return save({ ...preferences, known_skill_ids: known });
      }}
      onToggleSkill={(skillId, name) => {
        const known = new Set(preferences.known_skill_ids);
        if (known.has(skillId)) known.delete(skillId);
        else known.add(skillId);
        const previous = preferences;
        const next = { ...preferences, known_skill_ids: [...known] };
        // Show the change at once; the saved profile replaces it, or the old one returns on failure.
        setPreferences(next);
        void save(next).then((saved) => {
          if (!saved) setPreferences(previous);
          else setSaveNotice(known.has(skillId) ? `${name} added to your skills.` : `${name} removed from your skills.`);
        });
      }}
      apiFetch={apiFetch}
    />
    </>
  );
}

function WhatsChanging({
  report,
  skills,
  kind,
  period,
  scope,
  scopeName,
  country,
}: {
  report: TrendReport;
  skills: SkillTrend[];
  kind: KindFilter;
  period: string;
  scope: RoleFamily | "all";
  scopeName: string;
  country: string;
}) {
  const movers = useMemo(
    () => computeMovers(skills, period),
    [skills, period],
  );
  const kindNote =
    kind === "all" ? "" : ` Showing ${KIND_LABELS[kind].toLowerCase()} only.`;
  const index = report.periods.findIndex((item) => item.period === period);
  const previous = index > 0 ? report.periods[index - 1] : null;
  const link = (id: string) =>
    "/skills?" +
    new URLSearchParams({
      skill: id,
      period,
      ...(scope === "all" ? {} : { role: scope }),
      ...(country ? { country } : {}),
      ...(kind === "all" ? {} : { kind }),
    }).toString();
  const canCompare = previous !== null && movers.comparableCount > 0;
  const typical =
    canCompare && movers.typicalMove !== null && movers.typicalMove >= 0.05
      ? movers.typicalMove.toFixed(1)
      : null;
  const column = (
    title: string,
    rows: MoverRow[],
    empty: string,
    showTypical = false,
  ) => (
    <section className="career-mover-column" aria-label={title}>
      <h3>
        {title}
        {showTypical && typical && (
          <small>typical move {typical} points</small>
        )}
      </h3>
      {rows.length ? (
        <>
          <div className="career-mover-head" aria-hidden="true">
            <span>Skill</span>
            <span>Share</span>
            <span>Change</span>
          </div>
          <ol>
            {rows.map((row) => (
              <li key={row.id}>
                <Link to={link(row.id)}>{row.name}</Link>
                <span className="career-mover-share">
                  {formatShare(row.share)}
                  <span className="sr-only"> of postings</span>
                </span>
                <span
                  className="career-mover-change"
                  data-direction={deltaDirection(row.change)}
                >
                  <span aria-hidden="true">{formatDelta(row.change)}</span>
                  <span className="sr-only">{formatChange(row.change)}</span>
                </span>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p>{empty}</p>
      )}
    </section>
  );
  return (
    <section className="career-whats-changing" aria-labelledby="career-changing-title">
      <div className="career-section-heading">
        <div>
          <h2 id="career-changing-title">Movement in {formatMonth(period)}</h2>
          <p>
            {previous
              ? `Compared with ${formatMonth(previous.period)}, across ${scopeName} postings.${kindNote} ${POINTS_NOTE} This is context: the list above combines every month.`
              : `Across ${scopeName} postings.${kindNote}`}
          </p>
        </div>
      </div>
      <div className="career-mover-grid">
        {canCompare ? (
          <>
            {column("Rising", movers.rising, "No skill rose by a visible amount.", true)}
            {column("Falling", movers.falling, "No skill fell by a visible amount.", true)}
          </>
        ) : (
          <p className="career-mover-note">
            There is not enough data yet to compare skills with the previous
            month.
          </p>
        )}
      </div>
      {canCompare && movers.typicalMove !== null && (
        <p className="career-mover-note">
          Across {movers.comparableCount} skills with at least{" "}
          {MOVER_MIN_POSTINGS} postings,{" "}
          {movers.typicalMove < 0.05
            ? "a typical skill barely moved (less than 0.1 points)"
            : `a typical skill moved about ${movers.typicalMove.toFixed(1)} points`}
          , so changes near that size are small.
        </p>
      )}
    </section>
  );
}

const TREND_RANGES = [
  { value: "4", label: "Last 4 months", months: 4 },
  { value: "12", label: "Last 12 months", months: 12 },
  { value: "all", label: "All months", months: Infinity },
] as const;
type TrendRange = (typeof TREND_RANGES)[number]["value"];

function SkillTrendChart({
  skill,
  selectedPeriod,
  onSelectPeriod,
}: {
  skill: SkillTrend;
  selectedPeriod: string;
  onSelectPeriod: (period: string) => void;
}) {
  // Every month of the batch by default, so the chart covers what the headline pools.
  const [range, setRange] = useState<TrendRange>("all");
  const [hovered, setHovered] = useState<number | null>(null);
  const allMonths = [...skill.periods].sort((a, b) =>
    a.period.localeCompare(b.period),
  );
  const ranges = TREND_RANGES.filter(
    (item) => item.value === "all" || item.months < allMonths.length,
  );
  const active = ranges.find((item) => item.value === range) ?? ranges[ranges.length - 1];
  const months =
    active.months === Infinity ? allMonths : allMonths.slice(-active.months);
  const usable = (item: SkillPeriod) =>
    item.share_pct !== null && item.total_postings >= 30;
  const observations = months.filter(usable);
  if (observations.length === 0)
    return (
      <p className="career-trend-empty">
        Monthly comparisons are not available for this skill yet.
      </p>
    );
  const largestShare = Math.max(
    ...observations.map((item) => item.share_pct ?? 0),
  );
  const scaleMax = Math.min(
    100,
    Math.max(10, Math.ceil(largestShare / 10) * 10),
  );
  const xFor = (index: number) =>
    58 + (index * 568) / Math.max(1, months.length - 1);
  const yFor = (share: number) => 188 - (share / scaleMax) * 148;
  const selectedIndex = months.findIndex(
    (item) => item.period === selectedPeriod && usable(item),
  );
  // About eight labels fit; the year appears on the first label and on every January.
  const labelEvery = Math.max(1, Math.ceil(months.length / 8));
  const axisLabel = (index: number) => {
    const period = months[index].period;
    const showYear = index === 0 || period.endsWith("-01");
    return showYear
      ? `${formatShortMonth(period)} ${period.slice(0, 4)}`
      : formatShortMonth(period);
  };
  const labelled = (index: number) =>
    index === 0 ||
    index === months.length - 1 ||
    (index % labelEvery === 0 && months.length - 1 - index >= labelEvery / 2);
  const columnWidth = 568 / Math.max(1, months.length - 1);
  const tip = hovered !== null && usable(months[hovered]) ? months[hovered] : null;
  const rangeLabel =
    months.length > 1
      ? `${formatMonth(months[0].period)} to ${formatMonth(months[months.length - 1].period)}`
      : formatMonth(months[0].period);

  return (
    <figure className="career-trend-chart">
      {ranges.length > 1 && (
        <div
          className="career-view-toggle career-trend-range"
          role="group"
          aria-label="Months shown"
        >
          {ranges.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={item.value === active.value}
              onClick={() => {
                setRange(item.value);
                setHovered(null);
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
      <div className="career-trend-plot">
      <svg
        viewBox="0 0 684 222"
        role="img"
        aria-label={`${skill.name}: share of postings by month, ${rangeLabel}. The monthly figures are listed below the chart.`}
        onMouseLeave={() => setHovered(null)}
      >
        {[0, 0.5, 1].map((fraction) => {
          const y = 188 - fraction * 148;
          return (
            <g key={fraction}>
              <line
                className="career-trend-gridline"
                x1="58"
                x2="626"
                y1={y}
                y2={y}
              />
              <text
                className="career-trend-axis"
                x="45"
                y={y + 4}
                textAnchor="end"
              >
                {Math.round(fraction * scaleMax)}%
              </text>
            </g>
          );
        })}
        {months.map((item, index) =>
          index > 0 && usable(item) && usable(months[index - 1]) ? (
            <line
              key={`line-${item.period}`}
              className="career-trend-line"
              x1={xFor(index - 1)}
              y1={yFor(months[index - 1].share_pct ?? 0)}
              x2={xFor(index)}
              y2={yFor(item.share_pct ?? 0)}
            />
          ) : null,
        )}
        {selectedIndex >= 0 && (
          // One halo slides between months, so changing the month reads as moving, not swapping.
          <circle
            className="career-trend-marker"
            r="13"
            style={{
              transform: `translate(${xFor(selectedIndex)}px, ${yFor(months[selectedIndex].share_pct ?? 0)}px)`,
            }}
          />
        )}
        {hovered !== null && usable(months[hovered]) && (
          <line
            className="career-trend-guide"
            x1={xFor(hovered)}
            x2={xFor(hovered)}
            y1="40"
            y2="188"
          />
        )}
        {months.map((item, index) => (
          <g key={item.period}>
            {usable(item) && (
              <circle
                className="career-trend-point"
                data-selected={item.period === selectedPeriod}
                data-hovered={index === hovered}
                cx={xFor(index)}
                cy={yFor(item.share_pct ?? 0)}
                r={item.period === selectedPeriod ? 7 : months.length > 12 ? 4 : 5}
              />
            )}
            {labelled(index) && (
              <text
                className="career-trend-axis"
                x={xFor(index)}
                y="211"
                textAnchor="middle"
              >
                {axisLabel(index)}
              </text>
            )}
          </g>
        ))}
        {selectedIndex >= 0 && (
          <text className="career-trend-selected-label"
            x={xFor(selectedIndex)} y={yFor(months[selectedIndex].share_pct!) - 12}
            textAnchor={selectedIndex === 0 ? "start" : selectedIndex === months.length - 1 ? "end" : "middle"}>
            {formatShortMonth(months[selectedIndex].period)} · {formatShare(months[selectedIndex].share_pct!)}
          </text>
        )}
        {months.map((item, index) => (
          // A full-height strip per month makes hovering easy; mouse only, the table is the
          // keyboard and screen-reader route.
          <rect
            key={`hit-${item.period}`}
            className="career-trend-hit"
            data-usable={usable(item)}
            x={xFor(index) - columnWidth / 2}
            y="30"
            width={months.length > 1 ? columnWidth : 568}
            height="168"
            aria-hidden="true"
            onMouseEnter={() => setHovered(index)}
            onClick={() => {
              setHovered(index);
              if (usable(item)) onSelectPeriod(item.period);
            }}
          />
        ))}
      </svg>
      {tip && hovered !== null && (
        // HTML rather than SVG text, so it stays readable however narrow the chart is drawn.
        <div
          className="career-trend-tooltip"
          aria-hidden="true"
          style={{
            left: `${(xFor(hovered) / 684) * 100}%`,
            top: `${(yFor(tip.share_pct ?? 0) / 222) * 100}%`,
          }}
          data-edge={
            hovered === 0 ? "start" : hovered === months.length - 1 ? "end" : undefined
          }
          // Near the top of the chart it opens below the point, clear of the range buttons.
          data-below={yFor(tip.share_pct ?? 0) < 100}
        >
          <strong>
            {formatMonth(tip.period)} · {formatShare(tip.share_pct ?? 0)}
          </strong>
          <span>
            {tip.postings_mentioning_skill.toLocaleString()} of{" "}
            {tip.total_postings.toLocaleString()} postings
          </span>
        </div>
      )}
      </div>
      <figcaption>
        Share of eligible postings mentioning {skill.name}, {rangeLabel}. Point at
        a month for its figures, or select it to see that month alone. Months with
        fewer than 30 postings are omitted from comparison; this is not a forecast.
      </figcaption>
      <details className="career-trend-table">
        <summary>Monthly figures</summary>
        <table>
          <caption className="sr-only">
            {skill.name} by month, {rangeLabel}
          </caption>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col">Share</th>
              <th scope="col">Postings naming it</th>
              <th scope="col">
                <span className="sr-only">Select</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {[...months].reverse().map((item) => (
              <tr key={item.period} data-selected={item.period === selectedPeriod}>
                <th scope="row">{formatMonth(item.period)}</th>
                <td>{usable(item) ? formatShare(item.share_pct ?? 0) : "Small sample"}</td>
                <td>
                  {usable(item)
                    ? `${item.postings_mentioning_skill.toLocaleString()} of ${item.total_postings.toLocaleString()}`
                    : `${item.total_postings.toLocaleString()} postings`}
                </td>
                <td>
                  <button
                    type="button"
                    className="career-link-button"
                    disabled={!usable(item)}
                    aria-pressed={item.period === selectedPeriod}
                    aria-label={`Show ${formatMonth(item.period)} alone`}
                    onClick={() => onSelectPeriod(item.period)}
                  >
                    {item.period === selectedPeriod ? "Shown" : "Show"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

function MarketExplorer({
  page,
  preferences,
  saving,
  profileError,
  onSaveSession,
  onResetSession,
  onAddSkills,
  onToggleSkill,
  apiFetch,
}: {
  page: CareerPage;
  preferences: Preferences;
  saving: boolean;
  profileError: string | null;
  onSaveSession: (
    role: RoleFamily | null,
    knownIds: string[],
  ) => Promise<boolean>;
  onResetSession: () => Promise<boolean>;
  onAddSkills: (skillIds: string[]) => Promise<boolean>;
  onToggleSkill: (skillId: string, name: string) => void;
  apiFetch: ApiFetch;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const requested = new URLSearchParams(location.search);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [report, setReport] = useState<TrendReport | null>(null);
  const queryRole = requested.get("role");
  const [scopeValue, setScopeValue] = useSharedFilter(
    "scope",
    preferences.role_family ?? "all",
    pathways.some((pathway) => pathway.id === queryRole) ? queryRole : null,
  );
  const scope = (
    pathways.some((pathway) => pathway.id === scopeValue) ? scopeValue : "all"
  ) as RoleFamily | "all";
  const setScope = setScopeValue as (value: RoleFamily | "all") => void;
  const [country, setCountry] = useSharedFilter(
    "country",
    "",
    requested.get("country"),
  );
  const [period, setPeriod] = useSharedFilter(
    "period",
    "",
    requested.get("period"),
  );
  // The Skills page combines every month unless a link or the student picks one.
  const [windowValue, setWindowValue] = useSharedFilter(
    "window",
    "all",
    requested.get("period") ? "month" : requested.get("window") === "all" ? "all" : null,
  );
  // Explore always leads with every month combined; Skills does unless a month is chosen.
  const pooledView =
    page === "explore" || (page === "skills" && windowValue !== "month");
  const queryKind = requested.get("kind");
  const [kindValue, setKindValue] = useSharedFilter(
    "kind",
    "all",
    isKindFilter(queryKind) ? queryKind : null,
  );
  const [allReport, setAllReport] = useState<TrendReport | null>(null);
  const [search, setSearch] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [knownSearch, setKnownSearch] = useState("");
  const [justAddedSkill, setJustAddedSkill] = useState<string | null>(null);
  const requestedSkill = requested.get("skill");
  const [skillId, setSkillId] = useState<string | null>(requestedSkill);
  useEffect(() => {
    if (requestedSkill) setSkillId(requestedSkill);
  }, [requestedSkill]);
  const [showAllBubbles, setShowAllBubbles] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [landscapeView, setLandscapeView] = useState<"ranked" | "bubbles">(
    "ranked",
  );
  const [evidenceLimit, setEvidenceLimit] = useState(EVIDENCE_PREVIEW);
  const [sizeBy, setSizeBy] = useState<BubbleSize>("share");
  const [colorBy, setColorBy] = useState<BubbleColor>("change");
  const [evidence, setEvidence] = useState<Evidence[] | null>(null);
  const [explanation, setExplanation] = useState<Explanation | null>(null);
  const [explanationError, setExplanationError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [batchLoading, setBatchLoading] = useState(true);
  const [reportLoading, setReportLoading] = useState(false);
  const [marketRetry, setMarketRetry] = useState(0);
  const selectionHeadingRef = useRef<HTMLHeadingElement>(null);
  const activeRole = scope === "all" ? null : scope;

  useEffect(() => {
    let active = true;
    setBatchLoading(true);
    setError(null);
    void readApi<{ items: Batch[] }>(apiFetch, `${apiBaseUrl}/market/batches`)
      .then((result) => {
        if (!active) return;
        setBatch(
          result.items.find((item) => item.status === "completed") ??
            result.items[0] ??
            null,
        );
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      })
      .finally(() => {
        if (active) setBatchLoading(false);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, marketRetry]);

  useEffect(() => {
    if (!batch) return;
    let active = true;
    const query = activeRole
      ? `?${new URLSearchParams({ role: activeRole })}`
      : "";
    void readApi<Facets>(
      apiFetch,
      `${apiBaseUrl}/market/corpora/${batch.corpus_id}/facets${query}`,
    )
      .then((result) => {
        if (active) setFacets(result);
      })
      .catch(() => {
        if (active) setFacets(null);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, activeRole]);

  useEffect(() => {
    if (!batch) return;
    let active = true;
    setReportLoading(true);
    setError(null);
    const query = new URLSearchParams();
    if (activeRole) query.set("role", activeRole);
    if (country) query.set("country", country);
    void readTrendReport<TrendReport>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${batch.batch_id}/trends?${query}`,
    )
      .then((result) => {
        if (!active) return;
        setReport(result);
        setPeriod((current) =>
          result.periods.some((item) => item.period === current)
            ? current
            : ([...result.periods]
                .reverse()
                .find((item) => item.total_postings > 0)?.period ?? ""),
        );
      })
      .catch((cause: Error) => {
        if (active) {
          setReport(null);
          setError(cause.message);
        }
      })
      .finally(() => {
        if (active) setReportLoading(false);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, country, activeRole, marketRetry]);


  useEffect(() => {
    if (!batch || page !== "my-skills" || activeRole === null) {
      setAllReport(null);
      return;
    }
    let active = true;
    void readTrendReport<TrendReport>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${batch.batch_id}/trends?`,
    )
      .then((result) => {
        if (active) setAllReport(result);
      })
      .catch(() => {
        if (active) setAllReport(null);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, page, activeRole]);

  const chosenPeriod = report?.periods.find((item) => item.period === period);
  const pooled = useMemo(() => (report ? pooledSkills(report) : null), [report]);
  const windowLabel =
    pooled?.start && pooled.end
      ? formatMonthRange(pooled.start, pooled.end)
      : "all months";
  // Summaries are written per month, so the pooled view uses the latest complete one.
  const summaryPeriod = pooledView
    ? ((report ? latestCompletePeriod(report.periods) : null) ?? period)
    : period;
  const metricFor = useCallback(
    (skill: SkillTrend): SkillMetric | null => {
      if (pooledView) {
        const value = pooled?.skills.get(skill.skill_id);
        return value && pooled
          ? {
              share: value.share,
              postings: value.postings,
              total: pooled.total,
              change: value.latestChange?.points ?? null,
              changePeriod: value.latestChange?.period ?? null,
            }
          : null;
      }
      const row = skill.periods.find((item) => item.period === period);
      return row && row.postings_mentioning_skill > 0
        ? {
            share: row.share_pct,
            postings: row.postings_mentioning_skill,
            total: row.total_postings,
            change: row.change_percentage_points,
            changePeriod: period,
          }
        : null;
    },
    [pooledView, pooled, period],
  );
  // Reports from taxonomies without kinds offer no switcher and always show every skill.
  const kindsAvailable = hasKinds(report?.skills ?? []);
  const kind: KindFilter =
    kindsAvailable && isKindFilter(kindValue) ? kindValue : "all";
  const kindSkills = useMemo(
    () => filterByKind(report?.skills ?? [], kind),
    [report, kind],
  );
  const visibleSkills = useMemo(
    () =>
      [...kindSkills]
        .filter((skill) => metricFor(skill) !== null)
        .sort((a, b) => {
          const aMetric = metricFor(a)!;
          const bMetric = metricFor(b)!;
          return (
            (bMetric.share ?? -1) - (aMetric.share ?? -1) ||
            bMetric.postings - aMetric.postings
          );
        }),
    [kindSkills, metricFor],
  );
  // Counts follow the view on screen, so a type with nothing to show is left out.
  const kindCounts = useMemo(
    () =>
      countByKind(
        (report?.skills ?? []).filter((skill) => metricFor(skill) !== null),
      ),
    [report, metricFor],
  );
  function changeKind(next: KindFilter) {
    setKindValue(next);
    setSkillId(null);
    setShowAll(false);
  }
  const kindSwitcher = kindsAvailable ? (
    <SkillKindSwitcher value={kind} counts={kindCounts} onChange={changeKind} />
  ) : null;
  const selectedSkill = visibleSkills.find(
    (skill) => skill.skill_id === skillId,
  );
  const activeSkill = selectedSkill ?? visibleSkills[0];
  // The Skills page always shows a skill, so its summary and excerpts load for it too.
  const focusId = page === "skills" ? (activeSkill?.skill_id ?? null) : skillId;
  useEffect(() => {
    if (!batch || !focusId || (!pooledView && !period)) {
      setEvidence(null);
      return;
    }
    let active = true;
    setEvidence(null);
    setEvidenceError(null);
    setEvidenceLimit(EVIDENCE_PREVIEW);
    // Pooled: the most recent postings from any month; otherwise the chosen month only.
    const query = new URLSearchParams(pooledView ? {} : { period });
    if (activeRole) query.set("role", activeRole);
    if (country) query.set("country", country);
    void readApi<{ items: Evidence[] }>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${batch.batch_id}/skills/${encodeURIComponent(focusId)}/evidence?${query}`,
    )
      .then((result) => {
        if (active) setEvidence(result.items);
      })
      .catch((cause: Error) => {
        if (active) setEvidenceError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, country, period, activeRole, focusId, pooledView]);

  useEffect(() => {
    if (!batch || !focusId || !summaryPeriod) {
      setExplanation(null);
      return;
    }
    let active = true;
    setExplanation(null);
    setExplanationError(null);
    const query = new URLSearchParams({ period: summaryPeriod });
    if (activeRole) query.set("role", activeRole);
    if (country) query.set("country", country);
    void readApi<Explanation>(
      apiFetch,
      `${apiBaseUrl}/market/batches/${batch.batch_id}/skills/${encodeURIComponent(focusId)}/explanation?${query}`,
    )
      .then((result) => {
        if (active) setExplanation(result);
      })
      .catch((cause: Error) => {
        if (active) setExplanationError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, batch, country, summaryPeriod, activeRole, focusId]);
  const visibleMatches = useMemo(
    () =>
      visibleSkills.filter((skill) =>
        skill.name
          .toLocaleLowerCase()
          .includes(search.trim().toLocaleLowerCase()),
      ),
    [visibleSkills, search],
  );
  useEffect(() => {
    if (!selectedSkill || page !== "skills") return;
    const frame = requestAnimationFrame(() => {
      const heading = selectionHeadingRef.current;
      heading?.focus({ preventScroll: true });
      const box = heading?.getBoundingClientRect();
      // Beside the ranked list the panel is already in view; only scroll when it is not.
      if (box && box.top >= 0 && box.bottom <= window.innerHeight) return;
      heading?.scrollIntoView?.({
        block: "start",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [selectedSkill?.skill_id, page]);
  const priorities = visibleSkills
    .filter(
      (skill) =>
        !preferences.known_skill_ids.includes(skill.skill_id) &&
        skill.periods.some(
          (item) => item.period === period && item.share_pct !== null,
        ),
    )
    .slice(0, 3);
  // Names and search for known skills must not depend on the pathway filter.
  const skillCatalog = (activeRole === null ? report : (allReport ?? report))?.skills ?? [];
  const knownMatches =
    knownSearch.trim().length >= 2
      ? skillCatalog
          .filter(
            (skill) =>
              skill.name
                .toLocaleLowerCase()
                .includes(knownSearch.trim().toLocaleLowerCase()) &&
              !preferences.known_skill_ids.includes(skill.skill_id),
          )
          .slice(0, 8)
      : [];
  const namedKnownSkills = skillCatalog.filter((skill) =>
    preferences.known_skill_ids.includes(skill.skill_id),
  );
  function changeScope(next: RoleFamily | "all") {
    setScope(next);
    setCountry("");
    setSkillId(null);
    setFacets(null);
    setReport(null);
    setReportLoading(true);
  }
  const controls = (
    <div className="career-controls">
      <div className="career-control">
        <label htmlFor="career-country">Geography</label>
        <NativeSelect
          id="career-country"
          value={country}
          onChange={(event) => {
            setCountry(event.target.value);
            setSkillId(null);
          }}
        >
          <NativeSelectOption value="">
            All available locations
          </NativeSelectOption>
          {facets?.countries
            .filter(
              (item) =>
                item.known_geography &&
                (item.minimum_total_sample_met !== false ||
                  item.country === country),
            )
            .map((item) => (
              <NativeSelectOption key={item.country} value={item.country}>
                {item.country} · {item.postings.toLocaleString()}{" "}
                {item.postings === 1 ? "posting" : "postings"}
              </NativeSelectOption>
            ))}
        </NativeSelect>
        <small className="career-control-note">
          Only locations with at least 30 postings are listed.
        </small>
      </div>
      {report && (
        <div className="career-control">
          <label htmlFor="career-period">Period</label>
          <NativeSelect
            id="career-period"
            value={pooledView ? "all" : period}
            onChange={(event) => {
              if (event.target.value === "all") setWindowValue("all");
              else {
                setPeriod(event.target.value);
                setWindowValue("month");
              }
              setSkillId(null);
            }}
          >
            {page === "skills" && (
              <NativeSelectOption value="all">
                All months combined
              </NativeSelectOption>
            )}
            {report.periods
              .filter((item) => item.total_postings > 0)
              .map((item) => (
                <NativeSelectOption key={item.period} value={item.period}>
                  {formatMonth(item.period)}
                </NativeSelectOption>
              ))}
          </NativeSelect>
        </div>
      )}
    </div>
  );

  const scopeName =
    scope === "all"
      ? "digital tech"
      : (pathways.find((item) => item.id === scope)?.name ?? "digital tech");
  const hasSession =
    preferences.role_family !== null || preferences.known_skill_ids.length > 0;
  const skillRows: UniverseSkill[] = useMemo(
    () =>
      visibleMatches.flatMap((skill) => {
        const metric = metricFor(skill);
        return metric === null || metric.share === null
          ? []
          : [
              {
                id: skill.skill_id,
                name: skill.name,
                share: metric.share,
                postings: metric.postings,
                total: metric.total,
                change: metric.change,
              },
            ];
      }),
    [visibleMatches, metricFor],
  );
  const BUBBLE_LIMIT = 24;
  const periodIndex = report?.periods.findIndex((item) => item.period === period) ?? -1;
  // Pooled: every month with postings; one month: up to six months ending there.
  const historyPeriods = !report
    ? []
    : pooledView
      ? report.periods.filter((item) => item.total_postings > 0)
      : periodIndex >= 0
        ? report.periods.slice(Math.max(0, periodIndex - 5), periodIndex + 1)
        : [];
  const rankedSkills: RankedSkill[] = skillRows.map((row) => {
    const skill = visibleMatches.find((item) => item.skill_id === row.id);
    return {
      ...row,
      history: historyPeriods.map((month) => {
        const value = skill?.periods.find((item) => item.period === month.period);
        return value && value.share_pct !== null && value.total_postings >= 30
          ? value.share_pct
          : null;
      }),
    };
  });
  const maxShare = Math.max(0, ...skillRows.map((row) => row.share));
  const chartSkills = useMemo(() => {
    if (showAllBubbles || search.trim() || skillRows.length <= BUBBLE_LIMIT)
      return skillRows;
    const top = skillRows.slice(0, BUBBLE_LIMIT);
    const chosen = skillRows.find((item) => item.id === skillId);
    return chosen && !top.includes(chosen) ? [...top, chosen] : top;
  }, [skillRows, showAllBubbles, search, skillId]);
  const filters = (
    <div className="career-page-filters">
      <div className="career-control">
        <label htmlFor="career-scope">Interest</label>
        <NativeSelect
          id="career-scope"
          value={scope}
          onChange={(event) =>
            changeScope(event.target.value as RoleFamily | "all")
          }
        >
          <NativeSelectOption value="all">
            All digital-tech pathways
          </NativeSelectOption>
          {pathways.map((item) => (
            <NativeSelectOption key={item.id} value={item.id}>
              {item.name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      {controls}
    </div>
  );
  const evidenceList = (
    <>
      {evidenceError ? (
        <Alert variant="destructive">
          <AlertTitle>Evidence unavailable</AlertTitle>
          <AlertDescription>{evidenceError}</AlertDescription>
        </Alert>
      ) : evidence === null ? (
        <div
          className="career-source-skeleton"
          role="status"
          aria-label="Loading source excerpts"
        >
          {[0, 1, 2].map((row) => (
            <div key={row}>
              <Skeleton className="h-4 w-56 max-w-full" />
              <Skeleton className="h-3 w-40 max-w-full" />
              <Skeleton className="h-14 w-full" />
            </div>
          ))}
        </div>
      ) : evidence.length === 0 ? (
        <p>No source excerpts are available for these filters.</p>
      ) : (
        <>
        <ul className="career-source-list">
          {evidence.slice(0, evidenceLimit).map((item) => (
            <li key={item.posting_key}>
              <div>
                <strong>{item.title}</strong>
                <span>
                  {item.company} · {item.country ?? "Location unknown"} ·{" "}
                  {formatPostedDate(item.posted_at)}
                </span>
              </div>
              <blockquote>
                <ExcerptText item={item} />
              </blockquote>
              {safeExternalUrl(item.source_url) && (
                <a
                  href={safeExternalUrl(item.source_url)!}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Read the full posting{" "}
                  <span className="sr-only">(opens in a new tab)</span>
                  <ExternalLink aria-hidden="true" />
                </a>
              )}
            </li>
          ))}
        </ul>
        {evidence.length > evidenceLimit && (
          <Button
            variant="ghost"
            className="career-source-more"
            onClick={() => setEvidenceLimit(evidence.length)}
          >
            Show {evidence.length - evidenceLimit} more{" "}
            {evidence.length - evidenceLimit === 1 ? "excerpt" : "excerpts"}
            <ChevronDown aria-hidden="true" />
          </Button>
        )}
        </>
      )}
    </>
  );
  const explanationBlock = focusId ? (
    <section className="career-explanation" aria-label="Plain-language summary">
      <h3>
        {pooledView && summaryPeriod
          ? `In short, for ${formatMonth(summaryPeriod)}`
          : "The short version"}
      </h3>
      {explanationError ? (
        <p className="career-explanation-note">
          A written summary is unavailable right now. The numbers on this page
          are unaffected.
        </p>
      ) : explanation === null ? (
        <div className="career-explanation-skeleton">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-3/4" />
        </div>
      ) : (
        <>
          <ul>
            {explanation.sentences.map((sentence) => (
              <li key={sentence.text}>{sentence.text}</li>
            ))}
          </ul>
          <details>
            <summary>How we checked these numbers</summary>
            <p>
              {explanation.writer && explanation.writer.provider !== "template"
                ? `Worded by ${explanation.writer.model ?? "a language model"}. `
                : ""}
              Every number was re-read from the data and compared with its
              sentence before it was shown. {explanation.definition}.
            </p>
            <ul>
              {explanation.caveats.map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          </details>
        </>
      )}
    </section>
  ) : null;
  const activeMetric = activeSkill ? metricFor(activeSkill) : null;
  const skillDetail = activeSkill ? (
    <section
      key={activeSkill.skill_id}
      className="career-selection-panel career-skill-detail"
      aria-labelledby="career-skill-detail-title"
      aria-live="polite"
    >
      <div className="career-section-heading">
        <div>
          <span className="career-eyebrow">
            {activeSkill.kind ? KIND_SINGULAR[activeSkill.kind] : "Skill"}
          </span>
          <h2
            id="career-skill-detail-title"
            ref={selectionHeadingRef}
            tabIndex={-1}
          >
            {activeSkill.name}
          </h2>
        </div>
      </div>
      {activeMetric && activeMetric.share !== null && (
        <p className="career-skill-headline">
          <strong>{formatShare(activeMetric.share)}</strong> of{" "}
          {pooledView ? `${windowLabel}` : formatMonth(period)} postings name
          it ({activeMetric.postings.toLocaleString()} of{" "}
          {activeMetric.total.toLocaleString()}).
          {activeMetric.change !== null &&
            activeMetric.changePeriod &&
            ` In ${formatMonth(activeMetric.changePeriod)} it was ${formatChangeVersusPrior(activeMetric.change)}.`}
        </p>
      )}
      {batch && focusId && (
        <LearningTasks
          apiFetch={apiFetch}
          batchId={batch.batch_id}
          skillId={focusId}
          skillName={activeSkill.name}
          role={activeRole}
          country={country}
          period={pooledView ? null : period}
        />
      )}
      <h3>Month by month</h3>
      <SkillTrendChart
        skill={activeSkill}
        selectedPeriod={pooledView ? "" : period}
        onSelectPeriod={(next) => {
          setPeriod(next);
          setWindowValue("month");
        }}
      />
      {explanationBlock}
      {batch && focusId && (
        <SkillUsage
          apiFetch={apiFetch}
          batchId={batch.batch_id}
          skillId={focusId}
          role={activeRole}
        />
      )}
      <h3>
        {pooledView
          ? "Recent postings that name it"
          : `Postings from ${formatMonth(period)}`}
      </h3>
      {evidenceList}
    </section>
  ) : null;
  const pageTitle =
    page === "explore"
      ? "Explore"
      : page === "skills"
        ? "Skills"
        : "My skills";
  const pageIntro =
    page === "explore"
      ? `Ranked by how often skills appear in ${windowLabel} tech job postings.`
      : page === "skills"
        ? "Every skill these postings name, ranked across all months combined. Pick one for its monthly pattern and real postings."
        : "Mark what you already know to see what is common but still unfamiliar.";
  const activePeriods = report?.periods.filter((item) => item.total_postings > 0) ?? [];
  const marketLoading = batchLoading || reportLoading || Boolean(batch && !report && !error);
  const facts =
    report &&
    (pooledView
      ? pooled && pooled.total > 0
      : chosenPeriod && chosenPeriod.total_postings > 0)
      ? [
          pooledView
            ? {
                label: "Postings combined",
                value: (pooled?.total ?? 0).toLocaleString(),
              }
            : {
                label: `Postings in ${formatShortMonth(period)} ${period.slice(0, 4)}`,
                value: (chosenPeriod?.total_postings ?? 0).toLocaleString(),
              },
          {
            label:
              kind === "all" ? "Skills observed" : `${KIND_LABELS[kind]} observed`,
            value: visibleSkills.length.toLocaleString(),
          },
          {
            label: "Months covered",
            value: activePeriods.length
              ? formatMonthRange(
                  activePeriods[0].period,
                  activePeriods[activePeriods.length - 1].period,
                )
              : "—",
          },
        ]
      : null;
  const topSkills = visibleSkills.slice(0, TOP_NAMED);
  const topMax = Math.max(0, ...topSkills.map((skill) => metricFor(skill)?.share ?? 0));
  const knownInTop = topSkills.filter((skill) =>
    preferences.known_skill_ids.includes(skill.skill_id),
  ).length;
  const topNamed = (
    <section className="career-top-named" aria-labelledby="career-top-named-title">
      <div className="career-section-heading">
        <div>
          <h2 id="career-top-named-title">
            Most named in {scope === "all" ? "digital tech" : scopeName} postings
          </h2>
          <p>
            {windowLabel} combined, from{" "}
            {(pooled?.total ?? 0).toLocaleString()} postings
            {country ? ` in ${country}` : ""}.
            {kind === "all" ? "" : ` Showing ${KIND_LABELS[kind].toLowerCase()} only.`}
          </p>
        </div>
      </div>
      <ol>
        {topSkills.map((skill) => {
          const metric = metricFor(skill)!;
          const known = preferences.known_skill_ids.includes(skill.skill_id);
          return (
            <li key={skill.skill_id} data-known={known}>
              <Link
                to={
                  "/skills?" +
                  new URLSearchParams({
                    skill: skill.skill_id,
                    ...(scope === "all" ? {} : { role: scope }),
                  }).toString()
                }
              >
                {skill.name}
              </Link>
              {known && <span className="career-top-known">On your list</span>}
              <span className="career-top-bar" aria-hidden="true">
                <span
                  style={{
                    width: `${topMax ? ((metric.share ?? 0) / topMax) * 100 : 0}%`,
                  }}
                />
              </span>
              <span className="career-top-share">
                {formatShare(metric.share ?? 0)}
                <span className="sr-only"> of postings</span>
              </span>
            </li>
          );
        })}
      </ol>
      {preferences.known_skill_ids.length > 0 && (
        <p className="career-top-summary">
          {knownInTop} of these {topSkills.length} are on your list.
          {scope === "all"
            ? " Choose a pathway to compare yourself with it."
            : " Your gap report compares you with the 30 most named."}
        </p>
      )}
      <div className="career-start-action">
        <Button
          variant="outline"
          size="lg"
          render={<Link to="/skills" />}
          nativeButton={false}
          role="link"
        >
          Explore every skill
        </Button>
      </div>
    </section>
  );
  const viewEmpty = pooledView
    ? !pooled || pooled.total === 0
    : !chosenPeriod || chosenPeriod.total_postings === 0;
  const viewPartial = pooledView
    ? pooled?.state === "partial"
    : chosenPeriod?.state !== "complete";
  const viewSmall = pooledView
    ? pooled?.state === "insufficient_sample"
    : chosenPeriod
      ? !chosenPeriod.sample_sufficient
      : false;
  const filterBar = (
    <section
      className="career-filter-bar"
      data-open={filtersOpen}
      aria-label="Filters"
    >
      <div className="career-filter-summary">
        <p>
          <span className="career-filter-label">Showing</span>{" "}
          <strong>{scope === "all" ? "All digital tech" : scopeName}</strong>
          <span aria-hidden="true"> · </span>
          <strong>{country || "All locations"}</strong>
          <span aria-hidden="true"> · </span>
          {kind !== "all" && (
            <>
              <strong>{KIND_LABELS[kind]}</strong>
              <span aria-hidden="true"> · </span>
            </>
          )}
          <strong>
            {pooledView
              ? `${windowLabel} combined`
              : period
                ? formatMonth(period)
                : "Latest month"}
          </strong>
        </p>
        <div className="career-filter-actions">
          <Button
            id="career-edit-filters"
            variant="outline"
            size="sm"
            aria-expanded={filtersOpen}
            aria-controls="career-filter-panel"
            onClick={() => setFiltersOpen((open) => !open)}
          >
            {filtersOpen ? "Done" : "Edit filters"}
          </Button>
          {hasSession && (
            <Link className="career-filter-reset" to="/?restart=1">
              Reset my choices
            </Link>
          )}
        </div>
      </div>
      {filtersOpen && (
        <div id="career-filter-panel" className="career-filter-panel">
          {filters}
        </div>
      )}
    </section>
  );
  const githubImport = batch && (
    <GitHubImport
      key={batch.batch_id}
      apiFetch={apiFetch}
      batchId={batch.batch_id}
      knownSkillIds={preferences.known_skill_ids}
      selectionLimit={Math.max(0, MAX_KNOWN_SKILLS - preferences.known_skill_ids.length)}
      saving={saving}
      compact={page === "explore"}
      onAddSkills={onAddSkills}
    />
  );
  const knownSkillCount = preferences.known_skill_ids.length;
  const marketFacts = facts ? (
    <dl className="career-fact-strip">
      {facts.map((fact) => (
        <div key={fact.label}>
          <dt>{fact.label}</dt>
          <dd>{fact.value}</dd>
        </div>
      ))}
    </dl>
  ) : (page === "explore" || page === "skills") && marketLoading ? (
    <dl className="career-fact-strip" aria-hidden="true">
      {["Postings combined", "Skills observed", "Months covered"].map((label) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd><Skeleton className="inline-block h-[1em] w-[3ch] align-middle" /></dd>
        </div>
      ))}
    </dl>
  ) : null;

  return (
    <div className="career-dashboard career-page" data-page={page}>
      <header className="career-page-head">
        <h1>{pageTitle}</h1>
        {page !== "explore" && (
          <>
            <p>{pageIntro}</p>
            {marketFacts}
          </>
        )}
      </header>
      {profileError && (
        <Alert variant="destructive">
          <AlertTitle>Profile not saved</AlertTitle>
          <AlertDescription>{profileError}</AlertDescription>
        </Alert>
      )}
      {page === "explore" && (
        <>
          <section
            className="career-skills-entry"
            aria-labelledby="career-skills-entry-title"
          >
            <div className="career-skills-entry-heading">
              <div>
                <h2 id="career-skills-entry-title">Your skills</h2>
                <p aria-live="polite">
                  {knownSkillCount > 0
                    ? `${knownSkillCount} ${knownSkillCount === 1 ? "skill" : "skills"} saved`
                    : "Add the skills you can use today to personalize your gap report."}
                </p>
              </div>
              {knownSkillCount > 0 && (
                <Button
                  render={<Link to="/gap" />}
                  nativeButton={false}
                  role="link"
                >
                  View my gap report <ArrowRight data-icon="inline-end" />
                </Button>
              )}
            </div>
            <div className="career-skills-sources">
              {batch && (
                <CvImport
                  key={batch.batch_id}
                  apiFetch={apiFetch}
                  batchId={batch.batch_id}
                  saving={saving}
                  compact
                  onAddSkills={onAddSkills}
                />
              )}
              {githubImport}
              <Button
                variant="outline"
                render={<Link to="/my-skills#career-known-search" />}
                nativeButton={false}
                role="link"
              >
                Add manually
              </Button>
            </div>
          </section>
          <section
            className="career-focus career-explore-target"
            aria-labelledby="career-focus-title"
          >
            <h2 id="career-focus-title" tabIndex={-1}>Target pathway</h2>
            <div
              className="career-focus-chips"
              role="group"
              aria-labelledby="career-focus-title"
            >
              {[
                { id: "all" as const, name: "All digital tech", Icon: Database },
                ...pathways.map((item) => ({
                  id: item.id,
                  name: item.name,
                  Icon: pathwayIcons[item.id],
                })),
              ].map(({ id, name, Icon }) => (
                <button
                  type="button"
                  key={id}
                  aria-pressed={scope === id}
                  disabled={saving}
                  onClick={() => {
                    changeScope(id);
                    void onSaveSession(
                      id === "all" ? null : id,
                      preferences.known_skill_ids,
                    );
                  }}
                >
                  <Icon aria-hidden="true" />
                  {name}
                </button>
              ))}
            </div>
            <p className="career-focus-note">
              <Link to="/gap#career-mygap-target">Choose a specific role</Link>
              {hasSession && (
                <>
                  {" · "}
                  <Link to="/?restart=1">Reset my choices</Link>
                </>
              )}
            </p>
          </section>
          <section
            className="career-explore-market"
            aria-labelledby="career-market-title"
          >
            <header className="career-market-heading">
              <h2 id="career-market-title">What employers ask for</h2>
              <p>{pageIntro}</p>
            </header>
            {marketFacts}
            {kindSwitcher}
            {marketLoading ? (
              <LoadingPage label="Loading skills" rows={TOP_NAMED} />
            ) : error ? (
              <Alert variant="destructive">
                <AlertTitle>Market analysis unavailable</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
                <Button
                  variant="outline"
                  onClick={() => setMarketRetry((value) => value + 1)}
                >
                  Try again
                </Button>
              </Alert>
            ) : !batch || !report ? (
              <Empty className="career-empty">
                <EmptyHeader>
                  <EmptyTitle>Market data is being prepared</EmptyTitle>
                  <EmptyDescription>
                    The analysed postings are not available yet.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : viewEmpty ? (
              <Empty className="career-empty">
                <EmptyHeader>
                  <EmptyTitle>No postings for this focus</EmptyTitle>
                  <EmptyDescription>
                    <a href="#career-focus-title">Choose another pathway</a> to see its results.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : viewPartial || viewSmall ? (
              <Alert>
                <AlertTitle>
                  {viewPartial ? "Analysis in progress" : "Small sample"}
                </AlertTitle>
                <AlertDescription>
                  {viewPartial
                    ? "Percentages are withheld until extraction finishes for every month."
                    : "Fewer than 30 postings across these months: shares are not reported."}
                </AlertDescription>
              </Alert>
            ) : (
              <>
                {topNamed}
                {chosenPeriod?.state === "complete" && (
                  <WhatsChanging
                    report={report}
                    skills={kindSkills}
                    kind={kind}
                    period={period}
                    scope={scope}
                    scopeName={scopeName}
                    country={country}
                  />
                )}
              </>
            )}
          </section>
          <AlertDialog
            open={requested.get("restart") === "1"}
            onOpenChange={(open) => {
              if (!open) navigate("/", { replace: true });
            }}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Reset your choices?</AlertDialogTitle>
                <AlertDialogDescription>
                  Your focus area and the skills you marked will be cleared.
                  This cannot be undone, but you can choose again right away.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel
                  onClick={() => navigate("/", { replace: true })}
                >
                  Keep my choices
                </AlertDialogCancel>
                <AlertDialogAction
                  variant="destructive"
                  disabled={saving}
                  onClick={(event) => {
                    event.preventDefault();
                    void onResetSession().then((saved) => {
                      if (saved) {
                        setScope("all");
                        setKnownSearch("");
                        navigate("/", { replace: true });
                      }
                    });
                  }}
                >
                  Clear my choices
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      )}
      {page !== "explore" && batch && filterBar}
      {page === "my-skills" && githubImport}
      {page === "my-skills" && <LearningTaskLinks />}
      {page !== "explore" &&
        (marketLoading ? (
          <LoadingPage label="Loading market analysis" layout={page} />
        ) : error ? (
          <Alert variant="destructive">
            <AlertTitle>Market analysis unavailable</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
            <Button
              variant="outline"
              onClick={() => setMarketRetry((value) => value + 1)}
            >
              Try again
            </Button>
          </Alert>
        ) : !batch || !report ? (
          <Empty className="career-empty">
            <EmptyHeader>
              <EmptyTitle>Market data is being prepared</EmptyTitle>
              <EmptyDescription>
                The analysed corpus is not available yet.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <>
            {kindSwitcher}
            <p className="career-points-note">
              {pooledView
                ? "Shares combine every month. The small line beside each skill is its share month by month."
                : POINTS_NOTE}
            </p>
            {viewEmpty ? (
              <Empty className="career-empty">
                <EmptyHeader>
                  <EmptyTitle>No postings for these filters</EmptyTitle>
                  <EmptyDescription>
                    Choose another period or geography.
                  </EmptyDescription>
                  <Button variant="outline" onClick={() => {
                    setFiltersOpen(true);
                    requestAnimationFrame(() => document.getElementById("career-scope")?.focus());
                  }}>Adjust filters</Button>
                </EmptyHeader>
              </Empty>
            ) : (
              <>
                {viewPartial && (
                  <Alert>
                    <AlertTitle>Analysis in progress</AlertTitle>
                    <AlertDescription>
                      Percentages are withheld until extraction finishes for
                      {pooledView ? " every month" : " this period"}. Counts are
                      preliminary.
                    </AlertDescription>
                  </Alert>
                )}
                {viewSmall && (
                  <Alert>
                    <AlertTitle>Small sample</AlertTitle>
                    <AlertDescription>
                      {pooledView
                        ? "Fewer than 30 postings across these months: shares are not reported."
                        : "Fewer than 30 postings: month-to-month comparisons are not reported."}
                    </AlertDescription>
                  </Alert>
                )}
                {page === "skills" && (
                  <>
                    <div className="career-landscape-bar">
                      <div
                        className="career-view-toggle"
                        role="group"
                        aria-label="Skills view"
                      >
                        <button
                          type="button"
                          aria-pressed={landscapeView === "ranked"}
                          onClick={() => setLandscapeView("ranked")}
                        >
                          Ranked list
                        </button>
                        <button
                          type="button"
                          aria-pressed={landscapeView === "bubbles"}
                          onClick={() => setLandscapeView("bubbles")}
                        >
                          Bubble overview
                        </button>
                      </div>
                      <FieldGroup>
                        <Field>
                          <FieldLabel htmlFor="career-skills-search">
                            Find a skill
                          </FieldLabel>
                          <Input
                            id="career-skills-search"
                            type="search"
                            value={search}
                            onChange={(event) => {
                              setSearch(event.target.value);
                              setShowAll(false);
                            }}
                            placeholder="Search all skills"
                          />
                        </Field>
                      </FieldGroup>
                    </div>
                    {landscapeView === "ranked" ? (
                      <div className="career-landscape-layout" key="ranked">
                        <section
                          className="career-ranking-section"
                          aria-labelledby="career-ranking-title"
                        >
                          <div className="career-section-heading">
                            <div>
                              <h2 id="career-ranking-title">
                                Every skill, ranked
                              </h2>
                              <p>
                                {pooledView
                                  ? `Share of ${windowLabel} postings that name each skill.`
                                  : `Share of ${formatMonth(period)} postings that name each skill.`}{" "}
                                Select one for its pattern and postings.
                              </p>
                            </div>
                          </div>
                          {rankedSkills.length ? (
                            <>
                              <SkillRanking
                                skills={
                                  showAll || search.trim()
                                    ? rankedSkills
                                    : rankedSkills.slice(0, 16)
                                }
                                maxShare={maxShare}
                                selectedId={activeSkill?.skill_id ?? null}
                                onSelect={setSkillId}
                                changeLabel={pooledView ? "Latest month" : "Change"}
                                historyLabel={
                                  pooledView
                                    ? `${historyPeriods.length} months`
                                    : "6 months"
                                }
                              />
                              {!search.trim() && rankedSkills.length > 16 && (
                                <Button
                                  variant="ghost"
                                  onClick={() => setShowAll((value) => !value)}
                                >
                                  {showAll
                                    ? "Show top 16"
                                    : "Show all " +
                                      rankedSkills.length +
                                      " skills"}{" "}
                                  <ChevronDown aria-hidden="true" />
                                </Button>
                              )}
                            </>
                          ) : (
                            <p className="career-ranking-empty">
                              No matching measurable skills.{" "}
                              {search.trim() && <button type="button" className="career-link-button"
                                onClick={() => { setSearch(""); document.getElementById("career-skills-search")?.focus(); }}>
                                Clear search
                              </button>}
                            </p>
                          )}
                        </section>
                        {skillDetail}
                      </div>
                    ) : (
                      <div className="career-bubble-view" key="bubbles">
                        <details className="career-chart-options">
                          <summary>Chart options</summary>
                          <div className="career-visual-controls">
                            <div>
                              <label htmlFor="career-size-by">Size by</label>
                              <NativeSelect
                                id="career-size-by"
                                value={sizeBy}
                                onChange={(event) =>
                                  setSizeBy(event.target.value as BubbleSize)
                                }
                              >
                                <NativeSelectOption value="share">
                                  Posting share
                                </NativeSelectOption>
                                <NativeSelectOption value="change">
                                  Size of latest monthly change
                                </NativeSelectOption>
                              </NativeSelect>
                            </div>
                            <div>
                              <label htmlFor="career-color-by">Colour by</label>
                              <NativeSelect
                                id="career-color-by"
                                value={colorBy}
                                onChange={(event) =>
                                  setColorBy(event.target.value as BubbleColor)
                                }
                              >
                                <NativeSelectOption value="change">
                                  Latest change direction
                                </NativeSelectOption>
                                <NativeSelectOption value="share">
                                  Posting share
                                </NativeSelectOption>
                              </NativeSelect>
                            </div>
                          </div>
                        </details>
                        <section
                          className="career-universe-section"
                          aria-label="Interactive skill landscape"
                        >
                          <Suspense fallback={<div role="status" aria-label="Loading skill chart"><Skeleton className="h-[460px] w-full" /></div>}>
                            <SkillUniverse
                              skills={chartSkills}
                              selectedId={activeSkill?.skill_id ?? null}
                              onSelect={setSkillId}
                              sizeBy={sizeBy}
                              colorBy={colorBy}
                            />
                          </Suspense>
                          <div className="career-universe-legend">
                            {colorBy === "change" ? (
                              <>
                                <span data-tone="rising">Higher</span>
                                <span data-tone="falling">Lower</span>
                                <span data-tone="steady">Unchanged</span>
                                <span data-tone="unknown">No comparison</span>
                              </>
                            ) : (
                              <>
                                <span data-tone="high">30% or more</span>
                                <span data-tone="medium">10–29.9%</span>
                                <span data-tone="low">Below 10%</span>
                              </>
                            )}
                          </div>
                          <p className="career-method-mini">
                            Showing {chartSkills.length} of {skillRows.length}{" "}
                            skills. Bubble position means nothing; area follows
                            the chosen measure, and colour the latest monthly
                            change. Drag, zoom or use the arrow keys.{" "}
                            {skillRows.length > BUBBLE_LIMIT && !search.trim() && (
                              <button
                                type="button"
                                className="career-link-button"
                                onClick={() => setShowAllBubbles((value) => !value)}
                              >
                                {showAllBubbles
                                  ? `Show only the ${BUBBLE_LIMIT} most common`
                                  : `Show all ${skillRows.length}`}
                              </button>
                            )}
                          </p>
                        </section>
                        {skillDetail}
                      </div>
                    )}
                  </>
                )}
                {page === "my-skills" && (
                  <div className="career-my-skills-layout">
                    <section className="career-my-skills-card">
                      <h2>
                        {preferences.known_skill_ids.length === 0
                          ? "You haven't marked any skills yet"
                          : `${preferences.known_skill_ids.length} ${preferences.known_skill_ids.length === 1 ? "skill" : "skills"} marked`}
                      </h2>
                      <p>Mark skills you can use today. Nothing is graded.</p>
                      <FieldGroup>
                        <Field>
                          <FieldLabel htmlFor="career-known-search">
                            Add an observed skill
                          </FieldLabel>
                          <Input
                            id="career-known-search"
                            autoFocus={location.hash === "#career-known-search"}
                            type="search"
                            value={knownSearch}
                            onChange={(event) =>
                              setKnownSearch(event.target.value)
                            }
                            placeholder="Search at least two letters"
                          />
                        </Field>
                      </FieldGroup>
                      {knownSearch.trim().length >= 2 && (
                        <div
                          className="career-known-matches"
                          aria-live="polite"
                        >
                          {knownMatches.length ? (
                            knownMatches.map((skill) => (
                              <Button
                                key={skill.skill_id}
                                type="button"
                                variant="outline"
                                disabled={saving}
                                onClick={() => {
                                  onToggleSkill(skill.skill_id, skill.name);
                                  setJustAddedSkill(skill.skill_id);
                                  setKnownSearch("");
                                }}
                              >
                                {skill.name} <Plus aria-hidden="true" />
                              </Button>
                            ))
                          ) : (
                            <p>No new observed skills match.</p>
                          )}
                        </div>
                      )}
                      {namedKnownSkills.length > 0 && (
                        <ul className="career-known-list">
                          {namedKnownSkills.map((skill) => (
                            <li
                              key={skill.skill_id}
                              data-entering={skill.skill_id === justAddedSkill}
                            >
                              <span>{skill.name}</span>
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                disabled={saving}
                                onClick={() => onToggleSkill(skill.skill_id, skill.name)}
                                aria-label={
                                  "Remove " + skill.name + " from my skills"
                                }
                              >
                                Remove
                              </Button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </section>
                    <aside className="career-next-skills">
                      <span className="career-eyebrow">Worth a look</span>
                      <h2>
                        Common in {scopeName} postings, not yet marked by you
                      </h2>
                      <p>
                        {kind === "all" ? "Skills" : KIND_LABELS[kind]} that
                        appear often in these postings and that you have not
                        marked.
                      </p>
                      {batch && <LearningTaskShortlist
                        apiFetch={apiFetch}
                        batchId={batch.batch_id}
                        skills={priorities}
                        role={activeRole}
                        country={country}
                        period={period}
                      />}
                      {priorities.length ? (
                        <ol>
                          {priorities.map((skill) => {
                            const row = skill.periods.find(
                              (item) => item.period === period,
                            )!;
                            return (
                              <li key={skill.skill_id}>
                                <strong>{skill.name}</strong>
                                <span>
                                  {row.share_pct === null
                                    ? "Pending"
                                    : `In ${formatShare(row.share_pct)} of postings`}{" "}
                                  ({row.postings_mentioning_skill.toLocaleString()}{" "}
                                  of {row.total_postings.toLocaleString()})
                                </span>
                                <Link
                                  to={
                                    "/skills?" +
                                    new URLSearchParams({
                                      skill: skill.skill_id,
                                      period,
                                    }).toString()
                                  }
                                >
                                  Read example postings{" "}
                                  <ArrowRight aria-hidden="true" />
                                </Link>
                              </li>
                            );
                          })}
                        </ol>
                      ) : (
                        <p>No additional measurable skills for this period.</p>
                      )}
                    </aside>
                  </div>
                )}
                <footer className="career-method-note">
                  <BriefcaseBusiness aria-hidden="true" />
                  <div>
                    <strong>About these numbers</strong>
                    <p>
                      A &ldquo;mention&rdquo; means a skill&rsquo;s name appears in a
                      posting&rsquo;s description. It does not show that the employer
                      requires it, and the counts describe this dataset only, not
                      all jobs. {report.percentage_definition}.
                    </p>
                    <details>
                      <summary>Source and limitations</summary>
                      <p>
                        Dataset version: {report.source_version} ·{" "}
                        {report.data_start} to {report.data_end_exclusive}{" "}
                        (exclusive).{" "}
                        {safeExternalUrl(report.source_url) && (
                          <a
                            href={safeExternalUrl(report.source_url)!}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            Dataset source <ExternalLink aria-hidden="true" />
                          </a>
                        )}
                      </p>
                      {report.limitations.length > 0 && (
                        <p>{report.limitations.join(" ")}</p>
                      )}
                    </details>
                  </div>
                </footer>
              </>
            )}
          </>
        ))}
    </div>
  );
}
