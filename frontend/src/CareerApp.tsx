import { SignIn, SignUp, UserButton, useAuth } from "@clerk/react";
import {
  createContext,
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
import { apiBaseUrl } from "./DashboardLayout";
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
import CvImport from "./CvImport";
import SkillKindSwitcher from "./SkillKindSwitcher";
import SkillRanking, { type RankedSkill } from "./SkillRanking";
import SkillUniverse, {
  type BubbleColor,
  type BubbleSize,
  type UniverseSkill,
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
export type CareerPage = "explore" | "landscape" | "trends" | "my-skills";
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
type Evidence = {
  posting_key: string;
  title: string;
  company: string;
  source_url: string;
  posted_at: string;
  country: string | null;
  excerpt: string;
  surface: string;
  start_char?: number;
  end_char?: number;
  excerpt_start_char?: number;
  excerpt_has_more_before?: boolean;
  excerpt_has_more_after?: boolean;
};

/** The excerpt with the matched skill highlighted and ellipses where text continues. */
function ExcerptText({ item }: { item: Evidence }) {
  const { excerpt, start_char, end_char, excerpt_start_char } = item;
  const from =
    start_char !== undefined && excerpt_start_char !== undefined
      ? start_char - excerpt_start_char
      : -1;
  const to =
    end_char !== undefined && excerpt_start_char !== undefined
      ? end_char - excerpt_start_char
      : -1;
  const before = item.excerpt_has_more_before ? "…" : "";
  const after = item.excerpt_has_more_after ? "…" : "";
  if (from < 0 || to <= from || to > excerpt.length)
    return (
      <>
        {before}
        {excerpt}
        {after}
      </>
    );
  return (
    <>
      {before}
      {excerpt.slice(0, from)}
      <mark>{excerpt.slice(from, to)}</mark>
      {excerpt.slice(to)}
      {after}
    </>
  );
}

/** A written change with a direction arrow; the arrow is decoration, the words carry it. */
function ChangeText({
  value,
  versusPrior = false,
}: {
  value: number | null;
  versusPrior?: boolean;
}) {
  const direction = deltaDirection(value);
  return (
    <span className="career-change" data-direction={direction}>
      {(direction === "up" || direction === "down") && (
        <span aria-hidden="true">{direction === "up" ? "▲ " : "▼ "}</span>
      )}
      {versusPrior ? formatChangeVersusPrior(value) : formatChange(value)}
    </span>
  );
}

function safeExternalUrl(value: string): string | null {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:"
      ? parsed.href
      : null;
  } catch {
    return null;
  }
}

function LoadingPage({
  label,
  standalone = false,
}: {
  label: string;
  standalone?: boolean;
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
      <Skeleton className="h-12 w-full" />
      <div className="career-loading__rows">
        {[0, 1, 2, 3, 4].map((row) => (
          <Skeleton key={row} className="h-10 w-full" />
        ))}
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
  if (!isLoaded) return <LoadingPage label="Checking sign-in" standalone />;
  if (!isSignedIn) return <Navigate to="/sign-in" replace />;
  return <Outlet />;
}

export function SignInScreen({ mode }: { mode: "sign-in" | "sign-up" }) {
  const { isLoaded, isSignedIn } = useAuth();
  if (!isLoaded) return <LoadingPage label="Loading sign-in" standalone />;
  if (isSignedIn) return <Navigate to="/" replace />;
  return (
    <main className="career-auth-screen">
      <section className="career-auth-intro">
        <span className="career-wordmark">Temporal Skills</span>
        <h1>See what the job data actually says.</h1>
        <p>
          Which technical skills do employers name most? Which are rising or
          falling? Every number links back to a real job posting.
        </p>
        <p className="career-auth-note">
          Sign in to explore. No CV needed.
        </p>
      </section>
      <div className="career-auth-widget">
        {mode === "sign-in" ? (
          <SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" />
        ) : (
          <SignUp routing="path" path="/sign-up" signInUrl="/sign-in" />
        )}
      </div>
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
    // A link such as /trends?role=... wins once, then the shared value takes over.
    if (update && queryValue !== null) update(key, () => queryValue);
  }, []);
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
  const { pathname } = useLocation();
  useEffect(() => setMenuOpen(false), [pathname]);
  return (
    <SharedFiltersProvider>
    <div className="career-shell">
      <a className="skip-link" href="#career-main">
        Skip to content
      </a>
      <header className="career-topbar">
        <Link className="career-brand" to="/" aria-label="Temporal Skills home">
          <span className="career-wordmark" aria-hidden="true">
            Temporal Skills
          </span>
        </Link>
        <button
          type="button"
          className="career-menu-button"
          aria-expanded={menuOpen}
          aria-controls="career-nav"
          onClick={() => setMenuOpen((open) => !open)}
          onKeyDown={(event) => {
            if (event.key === "Escape") setMenuOpen(false);
          }}
        >
          {menuOpen ? "Close" : "Menu"}
        </button>
        <nav
          id="career-nav"
          aria-label="Student navigation"
          className="career-nav"
          data-open={menuOpen}
        >
          <NavLink to="/" end>
            Explore
          </NavLink>
          <NavLink to="/landscape">Skill landscape</NavLink>
          <NavLink to="/trends">Trends &amp; evidence</NavLink>
          <NavLink to="/my-skills">My skills</NavLink>
          <NavLink to="/gap">My gap</NavLink>
          <NavLink to="/report">Report</NavLink>
          {isAdmin && (
            <NavLink to="/curriculum" className="career-nav-admin">
              Curriculum gap
            </NavLink>
          )}
          {isAdmin && <Link to="/admin">Admin workbench</Link>}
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
        // Confirmed CV skills join the ones marked by hand; nothing is removed.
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
      onToggleSkill={(skillId) => {
        const known = new Set(preferences.known_skill_ids);
        if (known.has(skillId)) known.delete(skillId);
        else known.add(skillId);
        const previous = preferences;
        const next = { ...preferences, known_skill_ids: [...known] };
        // Show the change at once; the saved profile replaces it, or the old one returns on failure.
        setPreferences(next);
        void save(next).then((saved) => {
          if (!saved) setPreferences(previous);
        });
      }}
      apiFetch={apiFetch}
    />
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
    "/trends?" +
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
          <h2 id="career-changing-title">What changed in {formatMonth(period)}</h2>
          <p>
            {previous
              ? `Compared with ${formatMonth(previous.period)}, across ${scopeName} postings.${kindNote} ${POINTS_NOTE}`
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
            month, so only the most common skills are shown.
          </p>
        )}
        {column(
          "Most common",
          movers.common,
          kind === "all"
            ? "No skills in this view."
            : `No ${KIND_LABELS[kind].toLowerCase()} in this view.`,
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

function SkillTrendChart({
  skill,
  selectedPeriod,
  onSelectPeriod,
}: {
  skill: SkillTrend;
  selectedPeriod: string;
  onSelectPeriod: (period: string) => void;
}) {
  const months = [...skill.periods]
    .sort((a, b) => a.period.localeCompare(b.period))
    .slice(-4);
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

  return (
    <figure className="career-trend-chart">
      <svg
        viewBox="0 0 684 222"
        role="img"
        aria-label={`${skill.name} posting mention share by month; ${months.map((item) => `${formatMonth(item.period)} ${usable(item) ? formatShare(item.share_pct ?? 0) : "insufficient sample"}`).join(", ")}`}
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
        {months.map((item, index) => (
          <g key={item.period}>
            {usable(item) && (
              <circle
                className="career-trend-point"
                data-selected={item.period === selectedPeriod}
                cx={xFor(index)}
                cy={yFor(item.share_pct ?? 0)}
                r={item.period === selectedPeriod ? 7 : 5}
              />
            )}
            <text
              className="career-trend-axis"
              x={xFor(index)}
              y="211"
              textAnchor="middle"
            >
              {formatShortMonth(item.period)}
            </text>
          </g>
        ))}
      </svg>
      <figcaption>
        Share of eligible postings mentioning {skill.name} in the latest four
        months. Months with fewer than 30 postings are omitted from comparison;
        this is not a forecast.
      </figcaption>
      <div
        className="career-trend-observations"
        aria-label="Monthly observations"
      >
        {months.map((item) => (
          <button
            type="button"
            key={item.period}
            data-selected={item.period === selectedPeriod}
            onClick={() => onSelectPeriod(item.period)}
            aria-pressed={item.period === selectedPeriod}
            disabled={!usable(item)}
          >
            <span>{formatShortMonth(item.period)}</span>
            <strong>
              {usable(item) ? formatShare(item.share_pct ?? 0) : "Small sample"}
            </strong>
            <small>
              {usable(item)
                ? `${item.postings_mentioning_skill.toLocaleString()} of ${item.total_postings.toLocaleString()} postings`
                : `${item.total_postings.toLocaleString()} postings`}
            </small>
          </button>
        ))}
      </div>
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
  onToggleSkill: (skillId: string) => void;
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
  const [skillId, setSkillId] = useState<string | null>(requested.get("skill"));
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
  const detailHeadingRef = useRef<HTMLHeadingElement>(null);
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
    void readApi<TrendReport>(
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
    void readApi<TrendReport>(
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
        .sort((a, b) => {
          const aRow = a.periods.find((item) => item.period === period);
          const bRow = b.periods.find((item) => item.period === period);
          return (
            (bRow?.share_pct ?? -1) - (aRow?.share_pct ?? -1) ||
            (bRow?.postings_mentioning_skill ?? 0) -
              (aRow?.postings_mentioning_skill ?? 0)
          );
        })
        .filter((skill) =>
          skill.periods.some(
            (item) =>
              item.period === period && item.postings_mentioning_skill > 0,
          ),
        ),
    [kindSkills, period],
  );
  // Counts follow the month on screen, so a type with nothing to show is left out.
  const kindCounts = useMemo(
    () =>
      countByKind(
        (report?.skills ?? []).filter((skill) =>
          skill.periods.some(
            (item) =>
              item.period === period && item.postings_mentioning_skill > 0,
          ),
        ),
      ),
    [report, period],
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
  // The trends page always shows a skill, so its summary and excerpts load for it too.
  const focusId = page === "trends" ? (activeSkill?.skill_id ?? null) : skillId;
  useEffect(() => {
    if (!batch || !focusId || !period) {
      setEvidence(null);
      return;
    }
    let active = true;
    setEvidence(null);
    setEvidenceError(null);
    setEvidenceLimit(EVIDENCE_PREVIEW);
    const query = new URLSearchParams({ period });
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
  }, [apiFetch, batch, country, period, activeRole, focusId]);

  useEffect(() => {
    if (!batch || !focusId || !period) {
      setExplanation(null);
      return;
    }
    let active = true;
    setExplanation(null);
    setExplanationError(null);
    const query = new URLSearchParams({ period });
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
  }, [apiFetch, batch, country, period, activeRole, focusId]);
  const visibleMatches = useMemo(
    () =>
      visibleSkills.filter((skill) =>
        skill.name
          .toLocaleLowerCase()
          .includes(search.trim().toLocaleLowerCase()),
      ),
    [visibleSkills, search],
  );
  const displayedSkills =
    showAll || search.trim() ? visibleMatches : visibleMatches.slice(0, 10);
  useEffect(() => {
    if (!selectedSkill || page !== "trends") return;
    const frame = requestAnimationFrame(() => {
      detailHeadingRef.current?.focus({ preventScroll: true });
      detailHeadingRef.current?.scrollIntoView?.({
        block: "start",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [selectedSkill?.skill_id, page]);
  useEffect(() => {
    if (!selectedSkill || page !== "landscape") return;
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
            value={period}
            onChange={(event) => {
              setPeriod(event.target.value);
              setSkillId(null);
            }}
          >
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
        const row = skill.periods.find((item) => item.period === period);
        return row?.share_pct === null || row?.share_pct === undefined
          ? []
          : [
              {
                id: skill.skill_id,
                name: skill.name,
                share: row.share_pct,
                postings: row.postings_mentioning_skill,
                total: row.total_postings,
                change: row.change_percentage_points,
              },
            ];
      }),
    [visibleMatches, period],
  );
  const BUBBLE_LIMIT = 24;
  const periodIndex = report?.periods.findIndex((item) => item.period === period) ?? -1;
  const historyPeriods =
    report && periodIndex >= 0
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
      <h3>The short version</h3>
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
  const selectionPanel =
    skillId && selectedSkill ? (
      <section
        key={selectedSkill.skill_id}
        className="career-selection-panel"
        aria-live="polite"
      >
        <div className="career-section-heading">
          <div>
            <span className="career-eyebrow">
              Selected{" "}
              {selectedSkill.kind
                ? KIND_SINGULAR[selectedSkill.kind].toLowerCase()
                : "skill"}
            </span>
            <h2 ref={selectionHeadingRef} tabIndex={-1}>
              {selectedSkill.name}
            </h2>
          </div>
          <Button
            variant="ghost"
            onClick={() => setSkillId(null)}
          >
            Close
          </Button>
        </div>
        {explanationError && (
          <p>
            {formatShare(
              selectedSkill.periods.find(
                (item) => item.period === period,
              )?.share_pct ?? 0,
            )}{" "}
            of postings mention this skill (
            <ChangeText
              versusPrior
              value={
                selectedSkill.periods.find((item) => item.period === period)
                  ?.change_percentage_points ?? null
              }
            />
            ).
          </p>
        )}
        <div className="career-selection-actions">
          <Button
            render={
              <Link
                to={
                  "/trends?" +
                  new URLSearchParams({
                    skill: skillId,
                    period,
                    ...(scope === "all" ? {} : { role: scope }),
                    ...(country ? { country } : {}),
                    ...(kind === "all" ? {} : { kind }),
                  }).toString()
                }
              />
            }
            nativeButton={false}
          >
            Open full trend and evidence{" "}
            <ArrowRight data-icon="inline-end" />
          </Button>
        </div>
        {explanationBlock}
        <h3>Source excerpts</h3>
        {evidenceList}
      </section>
    ) : null;
  const pageTitle =
    page === "explore"
      ? "What are employers asking for right now?"
      : page === "landscape"
        ? "Skill landscape"
        : page === "trends"
          ? "Trends & evidence"
          : "My skills";
  const pageIntro =
    page === "explore"
      ? "Which technical skills job postings name, and how that is changing month to month."
      : page === "landscape"
        ? "Every skill in the chosen month, ranked by how many postings name it."
        : page === "trends"
          ? "How often a skill appears each month, with real postings behind the numbers."
          : "Mark what you already know to see what is common but still unfamiliar.";
  const activePeriods = report?.periods.filter((item) => item.total_postings > 0) ?? [];
  const facts =
    report && chosenPeriod && chosenPeriod.total_postings > 0
      ? [
          {
            label: `Postings in ${formatShortMonth(period)} ${period.slice(0, 4)}`,
            value: chosenPeriod.total_postings.toLocaleString(),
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
          <strong>{period ? formatMonth(period) : "Latest month"}</strong>
        </p>
        <div className="career-filter-actions">
          <Button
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
  return (
    <div className="career-dashboard career-page" data-page={page}>
      <header className="career-page-head">
        <h1>{pageTitle}</h1>
        <p>{pageIntro}</p>
        {facts && (
          <dl className="career-fact-strip">
            {facts.map((fact) => (
              <div key={fact.label}>
                <dt>{fact.label}</dt>
                <dd>{fact.value}</dd>
              </div>
            ))}
          </dl>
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
          <section className="career-focus" aria-labelledby="career-focus-title">
            <h2 id="career-focus-title">Focus on</h2>
            <div
              className="career-focus-chips"
              role="group"
              aria-label="Choose an area to focus on"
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
            {hasSession && (
              <p className="career-focus-note">
                Saved to your profile.{" "}
                <Link to="/?restart=1">Reset my choices</Link>
              </p>
            )}
          </section>
          {batch && (
            <CvImport
              apiFetch={apiFetch}
              batchId={batch.batch_id}
              saving={saving}
              onAddSkills={onAddSkills}
            />
          )}
          {kindSwitcher}
          {batchLoading || reportLoading ? (
            <LoadingPage label="Loading what is changing" />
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
          ) : !chosenPeriod || chosenPeriod.total_postings === 0 ? (
            <Empty className="career-empty">
              <EmptyHeader>
                <EmptyTitle>No postings for this focus</EmptyTitle>
                <EmptyDescription>
                  Choose another area above.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : chosenPeriod.state !== "complete" ? (
            <Alert>
              <AlertTitle>Analysis in progress</AlertTitle>
              <AlertDescription>
                Percentages are withheld until extraction finishes for this
                month.
              </AlertDescription>
            </Alert>
          ) : (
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
          <div className="career-start-action">
            <Button
              size="lg"
              render={<Link to="/landscape" />}
              nativeButton={false}
              role="link"
            >
              Explore every skill <ArrowRight data-icon="inline-end" />
            </Button>
            <Button
              variant="outline"
              size="lg"
              render={<Link to="/trends" />}
              nativeButton={false}
              role="link"
            >
              Compare months
            </Button>
          </div>
          <p className="career-start-hint">
            Already know some skills? <Link to="/my-skills">Mark them</Link> to
            see what is still unfamiliar.
          </p>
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
      {page !== "explore" &&
        (batchLoading || reportLoading ? (
          <LoadingPage label="Loading market analysis" />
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
            {filterBar}
            {kindSwitcher}
            <p className="career-points-note">{POINTS_NOTE}</p>
            {!chosenPeriod || chosenPeriod.total_postings === 0 ? (
              <Empty className="career-empty">
                <EmptyHeader>
                  <EmptyTitle>No postings for these filters</EmptyTitle>
                  <EmptyDescription>
                    Choose another period or geography.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : (
              <>
                {chosenPeriod.state !== "complete" && (
                  <Alert>
                    <AlertTitle>Analysis in progress</AlertTitle>
                    <AlertDescription>
                      Percentages are withheld until extraction finishes for
                      this period. Counts are preliminary.
                    </AlertDescription>
                  </Alert>
                )}
                {!chosenPeriod.sample_sufficient && (
                  <Alert>
                    <AlertTitle>Small sample</AlertTitle>
                    <AlertDescription>
                      Fewer than 30 postings: month-to-month comparisons are not
                      reported.
                    </AlertDescription>
                  </Alert>
                )}
                {page === "landscape" && (
                  <>
                    <div className="career-landscape-bar">
                      <div
                        className="career-view-toggle"
                        role="group"
                        aria-label="Landscape view"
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
                          <FieldLabel htmlFor="career-landscape-search">
                            Find a skill
                          </FieldLabel>
                          <Input
                            id="career-landscape-search"
                            type="search"
                            value={search}
                            onChange={(event) => setSearch(event.target.value)}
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
                                Share of {formatMonth(period)} postings that name
                                each skill. Select one for its summary and
                                postings.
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
                                selectedId={skillId}
                                onSelect={setSkillId}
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
                              No matching measurable skills. Try a broader
                              search.
                            </p>
                          )}
                        </section>
                        {selectionPanel ?? (
                          <aside className="career-selection-placeholder">
                            <p>
                              Select a skill to see a plain-language summary and
                              real postings that mention it.
                            </p>
                          </aside>
                        )}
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
                              Size of monthly change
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
                              Change direction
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
                        <SkillUniverse
                          skills={chartSkills}
                          selectedId={skillId}
                          onSelect={setSkillId}
                          sizeBy={sizeBy}
                          colorBy={colorBy}
                        />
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
                          skills. Bubble position means nothing; area follows the
                          chosen measure. Drag, zoom or use the arrow keys.{" "}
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
                      {selectionPanel}
                      <section
                        className="career-exact-index"
                        aria-labelledby="career-exact-title"
                      >
                        <div className="career-section-heading">
                          <div>
                            <h2 id="career-exact-title">
                              Every skill, exact values
                            </h2>
                            <p>
                              Bubble sizes are an overview; use this list for
                              precise comparison and keyboard access.
                            </p>
                          </div>
                        </div>
                        {skillRows.length ? (
                          <>
                            <ol>
                              {(showAll || search.trim()
                                ? skillRows
                                : skillRows.slice(0, 16)
                              ).map((skill) => (
                                <li key={skill.id}>
                                  <button
                                    type="button"
                                    onClick={() => setSkillId(skill.id)}
                                  >
                                    <span>{skill.name}</span>
                                    <strong>{formatShare(skill.share)}</strong>
                                    <small>
                                      {skill.postings.toLocaleString()} of{" "}
                                      {skill.total.toLocaleString()} postings ·{" "}
                                      <ChangeText value={skill.change} />
                                    </small>
                                  </button>
                                </li>
                              ))}
                            </ol>
                            {!search.trim() && skillRows.length > 16 && (
                              <Button
                                variant="ghost"
                                onClick={() => setShowAll((value) => !value)}
                              >
                                {showAll
                                  ? "Show top 16"
                                  : "Show all " +
                                    skillRows.length +
                                    " skills"}{" "}
                                <ChevronDown aria-hidden="true" />
                              </Button>
                            )}
                          </>
                        ) : (
                          <p>
                            No matching measurable skills. Try a broader search.
                          </p>
                        )}
                      </section>
                      </div>
                    )}
                  </>
                )}
                {page === "trends" && (
                  <>
                    <div className="career-trends-search">
                      <FieldGroup>
                        <Field>
                          <FieldLabel htmlFor="career-trend-search">
                            Find a skill
                          </FieldLabel>
                          <Input
                            id="career-trend-search"
                            type="search"
                            value={search}
                            onChange={(event) => {
                              setSearch(event.target.value);
                              setShowAll(false);
                            }}
                            placeholder="Search observed skills"
                          />
                        </Field>
                      </FieldGroup>
                      <span>{visibleMatches.length} matches</span>
                    </div>
                    <div className="career-trends-layout">
                      <section
                        className="career-trends-list"
                        aria-labelledby="career-trends-list-title"
                      >
                        <h2 id="career-trends-list-title">Observed skills</h2>
                        {visibleMatches.length ? (
                          <ol>
                            {displayedSkills.map((skill) => {
                              const row = skill.periods.find(
                                (item) => item.period === period,
                              )!;
                              return (
                                <li key={skill.skill_id}>
                                  <button
                                    type="button"
                                    data-selected={
                                      activeSkill?.skill_id === skill.skill_id
                                    }
                                    onClick={() => setSkillId(skill.skill_id)}
                                  >
                                    <strong>{skill.name}</strong>
                                    <span>
                                      {row.share_pct === null
                                        ? "Pending"
                                        : formatShare(row.share_pct)}
                                    </span>
                                    <small>
                                      {row.postings_mentioning_skill.toLocaleString()}{" "}
                                      of {row.total_postings.toLocaleString()}{" "}
                                      postings ·{" "}
                                      <ChangeText
                                        value={row.change_percentage_points}
                                      />
                                    </small>
                                  </button>
                                </li>
                              );
                            })}
                          </ol>
                        ) : (
                          <p>No matching skills.</p>
                        )}
                        {!search.trim() && visibleMatches.length > 10 && (
                          <Button
                            variant="ghost"
                            onClick={() => setShowAll((value) => !value)}
                          >
                            {showAll
                              ? "Show top 10"
                              : "Show all " + visibleMatches.length}
                            <ChevronDown aria-hidden="true" />
                          </Button>
                        )}
                      </section>
                      <div className="career-trends-detail">
                        {activeSkill ? (
                          <>
                            <section className="career-trend-section">
                              <div className="career-section-heading">
                                <div>
                                  <span className="career-eyebrow">
                                    Monthly pattern
                                  </span>
                                  <h2 ref={detailHeadingRef} tabIndex={-1}>
                                    {activeSkill.name}
                                  </h2>
                                  <p>
                                    Share of eligible postings that mention the
                                    skill.
                                  </p>
                                </div>
                              </div>
                              <SkillTrendChart
                                skill={activeSkill}
                                selectedPeriod={period}
                                onSelectPeriod={setPeriod}
                              />
                            </section>
                            {focusId && (
                              <section className="career-trend-section">
                                {explanationBlock}
                              </section>
                            )}
                            <section className="career-evidence">
                              <div className="career-section-heading">
                                <div>
                                  <h2>Source evidence</h2>
                                  <p>
                                    Real posting excerpts from{" "}
                                    {formatMonth(period)}, one per posting.
                                  </p>
                                </div>
                              </div>
                              {evidenceList}
                            </section>
                          </>
                        ) : (
                          <p>No skill trend is available for this period.</p>
                        )}
                      </div>
                    </div>
                  </>
                )}
                {page === "my-skills" && (
                  <div className="career-my-skills-layout">
                    <section className="career-my-skills-card">
                      <span className="career-eyebrow">Your skills</span>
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
                                  onToggleSkill(skill.skill_id);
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
                      {namedKnownSkills.length ? (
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
                                onClick={() => onToggleSkill(skill.skill_id)}
                                aria-label={
                                  "Remove " + skill.name + " from my skills"
                                }
                              >
                                Remove
                              </Button>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="career-known-note">
                          Nothing marked yet. Search above to add a skill.
                        </p>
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
                                    "/trends?" +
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
