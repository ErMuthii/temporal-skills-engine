import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Download, ExternalLink } from "lucide-react";
import { apiBaseUrl } from "./DashboardLayout";
import { readApi, useApiFetch } from "./authApi";
import { pathways, useSharedFilter } from "./CareerApp";
import {
  formatChange,
  formatMonth,
  formatPostedDate,
  formatShare,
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

type ReportSkill = {
  skill_id: string;
  name: string;
  kind: SkillKind | null;
  share_pct: number | null;
  postings: number;
  total_postings?: number;
  change_percentage_points?: number | null;
  known: boolean;
};
type NextSkill = ReportSkill & {
  explanation: {
    sentences: Array<{ text: string }>;
    writer?: { provider: string; model: string | null };
  };
  evidence: Array<{
    posting_key: string;
    title: string;
    company: string;
    source_url: string;
    posted_at: string;
    excerpt: string;
  }>;
};
export type SkillsReport = {
  report_id: string;
  generated_at: string;
  period: string;
  previous_period: string | null;
  filters: { role: string | null; role_label: string; country: string | null; kind: KindFilter };
  summary: {
    total_postings: number;
    sample_sufficient: boolean;
    skills_observed: number;
    known_observed: number;
    without_tracked_skills_pct: number | null;
  };
  next_skills: NextSkill[];
  top_skills: ReportSkill[];
  kind_highlights: Array<{ kind: SkillKind; skills: ReportSkill[] }>;
  known_skills: ReportSkill[];
  definition: string;
  caveats: string[];
  limitations: string[];
  provenance: {
    batch_id: string;
    source_url: string;
    source_version: string;
    taxonomy_version: string | null;
    extraction_method: string | null;
    data_start: string;
    data_end_exclusive: string;
    writer: string;
    writer_model: string | null;
  };
};
type Batch = { batch_id: string; status: string };

function sourceHost(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return "source";
  }
}

/** A printable summary of one month: what to learn next, why, and what the data can't say. */
export default function CareerReport() {
  const apiFetch = useApiFetch();
  const requested = new URLSearchParams(useLocation().search);
  const [scope] = useSharedFilter("scope", "all", requested.get("role"));
  const [country] = useSharedFilter("country", "", requested.get("country"));
  const [period] = useSharedFilter("period", "", requested.get("period"));
  const queryKind = requested.get("kind");
  const [kindValue] = useSharedFilter(
    "kind",
    "all",
    isKindFilter(queryKind) ? queryKind : null,
  );
  const kind: KindFilter = isKindFilter(kindValue) ? kindValue : "all";
  const role = pathways.some((item) => item.id === scope) ? scope : null;
  const [report, setReport] = useState<SkillsReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setReport(null);
    setError(null);
    void readApi<{ items: Batch[] }>(apiFetch, `${apiBaseUrl}/market/batches`)
      .then((result) => {
        const batch =
          result.items.find((item) => item.status === "completed") ?? result.items[0];
        if (!batch) throw new Error("The analysed postings are not available yet.");
        const query = new URLSearchParams({ kind });
        if (role) query.set("role", role);
        if (country) query.set("country", country);
        if (period) query.set("period", period);
        return readApi<SkillsReport>(
          apiFetch,
          `${apiBaseUrl}/market/batches/${batch.batch_id}/report?${query}`,
        );
      })
      .then((result) => {
        if (active) setReport(result);
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, role, country, period, kind, retry]);

  if (error)
    return (
      <Alert variant="destructive">
        <AlertTitle>Report unavailable</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
        <Button variant="outline" onClick={() => setRetry((value) => value + 1)}>
          Try again
        </Button>
      </Alert>
    );
  if (!report)
    return (
      <div className="skills-report" role="status" aria-label="Preparing your report">
        <Skeleton className="h-10 w-80 max-w-full" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );

  const month = formatMonth(report.period);
  const kindName = report.filters.kind === "all" ? "skills" : KIND_LABELS[report.filters.kind].toLowerCase();
  const scopeName = report.filters.role ? report.filters.role_label : "digital-tech";
  const worded = report.provenance.writer !== "template" && report.provenance.writer_model;
  return (
    <article className="skills-report" aria-labelledby="skills-report-title">
      <div className="report-actions">
        <Button onClick={() => window.print()}>
          <Download data-icon="inline-start" aria-hidden="true" />
          Download PDF
        </Button>
        <span>Opens your browser's print dialog; choose "Save as PDF".</span>
        <Link to="/my-skills">Change my skills</Link>
      </div>

      <header className="report-head">
        <span className="career-eyebrow">Skills report</span>
        <h1 id="skills-report-title">
          {pathways.find((item) => item.id === report.filters.role)?.name ?? "All digital tech"},{" "}
          {month}
        </h1>
        <p>
          {report.filters.country ?? "All locations"} ·{" "}
          {KIND_LABELS[report.filters.kind]} · Generated{" "}
          {formatPostedDate(report.generated_at)} · Report {report.report_id}
        </p>
        <dl className="report-facts">
          <div>
            <dt>Postings in {month}</dt>
            <dd>{report.summary.total_postings.toLocaleString()}</dd>
          </div>
          <div>
            <dt>{report.filters.kind === "all" ? "Skills" : KIND_LABELS[report.filters.kind]} observed</dt>
            <dd>{report.summary.skills_observed.toLocaleString()}</dd>
          </div>
          <div>
            <dt>Of those, marked by you</dt>
            <dd>{report.summary.known_observed.toLocaleString()}</dd>
          </div>
        </dl>
        {!report.summary.sample_sufficient && (
          <p className="report-warning">
            Fewer than 30 postings this month: month-to-month changes are not reported.
          </p>
        )}
      </header>

      <section className="report-section" aria-labelledby="report-next">
        <h2 id="report-next">Worth learning next</h2>
        <p className="report-lede">
          The most common {kindName} in {scopeName} postings for {month} that you have not
          marked as known. Each summary was checked against the data before it was included.
        </p>
        {report.next_skills.length === 0 ? (
          <p>Every measured {kindName.replace(/s$/, "")} in this view is already marked by you.</p>
        ) : (
          <ol className="report-next-list">
            {report.next_skills.map((skill) => {
              const quote = skill.evidence[0];
              return (
                <li key={skill.skill_id} className="report-card">
                  <div className="report-card-head">
                    <h3>{skill.name}</h3>
                    <span>
                      {skill.kind ? KIND_SINGULAR[skill.kind] : "Skill"} ·{" "}
                      {skill.share_pct === null ? "Pending" : formatShare(skill.share_pct)} of
                      postings · {formatChange(skill.change_percentage_points ?? null)}
                    </span>
                  </div>
                  <ul className="report-sentences">
                    {skill.explanation.sentences.map((sentence) => (
                      <li key={sentence.text}>{sentence.text}</li>
                    ))}
                  </ul>
                  {quote && (
                    <figure className="report-quote">
                      <blockquote>{quote.excerpt}</blockquote>
                      <figcaption>
                        {quote.title} · {quote.company} · {formatPostedDate(quote.posted_at)} ·{" "}
                        <a href={quote.source_url} target="_blank" rel="noopener noreferrer">
                          {sourceHost(quote.source_url)}
                          <span className="sr-only"> (opens in a new tab)</span>
                          <ExternalLink aria-hidden="true" />
                        </a>
                      </figcaption>
                    </figure>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </section>

      <section className="report-section" aria-labelledby="report-top">
        <h2 id="report-top">Most mentioned {kindName}</h2>
        <table className="report-table">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Skill</th>
              <th scope="col">Type</th>
              <th scope="col" className="report-num">Share</th>
              <th scope="col" className="report-num">Postings</th>
              <th scope="col">Change</th>
              <th scope="col">Marked</th>
            </tr>
          </thead>
          <tbody>
            {report.top_skills.map((skill, index) => (
              <tr key={skill.skill_id}>
                <td>{index + 1}</td>
                <th scope="row">{skill.name}</th>
                <td>{skill.kind ? KIND_SINGULAR[skill.kind] : "—"}</td>
                <td className="report-num">
                  {skill.share_pct === null ? "—" : formatShare(skill.share_pct)}
                </td>
                <td className="report-num">{skill.postings.toLocaleString()}</td>
                <td>{formatChange(skill.change_percentage_points ?? null)}</td>
                <td>{skill.known ? "Yes" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {report.kind_highlights.length > 0 && (
        <section className="report-section" aria-labelledby="report-kinds">
          <h2 id="report-kinds">By skill type</h2>
          <div className="report-kind-grid">
            {report.kind_highlights.map((group) => (
              <div key={group.kind}>
                <h3>{KIND_LABELS[group.kind]}</h3>
                <ol>
                  {group.skills.map((skill) => (
                    <li key={skill.skill_id}>
                      {skill.name}{" "}
                      <span>{skill.share_pct === null ? "" : formatShare(skill.share_pct)}</span>
                    </li>
                  ))}
                </ol>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="report-section" aria-labelledby="report-known">
        <h2 id="report-known">Skills you marked</h2>
        {report.known_skills.length === 0 ? (
          <p>
            You have not marked any skills yet. <Link to="/my-skills">Mark what you know</Link>{" "}
            to see it here.
          </p>
        ) : (
          <ul className="report-known">
            {report.known_skills.map((skill) => (
              <li key={skill.skill_id}>
                <strong>{skill.name}</strong>
                <span>
                  {skill.share_pct === null
                    ? `not measured in ${month} for this view`
                    : `${formatShare(skill.share_pct)} of postings`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="report-section report-about" aria-labelledby="report-about">
        <h2 id="report-about">About this report</h2>
        <p>
          Shares are {report.definition}. {worded
            ? `Summaries were worded by ${report.provenance.writer_model} and checked against the data; any that failed a check use the standard wording.`
            : "Summaries use standard wording generated from the data."}
        </p>
        <ul>
          {[...report.caveats, ...report.limitations].map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
        <dl className="report-provenance">
          <div>
            <dt>Source</dt>
            <dd>
              {sourceHost(report.provenance.source_url)} ({report.provenance.source_version})
            </dd>
          </div>
          <div>
            <dt>Data window</dt>
            <dd>
              {report.provenance.data_start} to before {report.provenance.data_end_exclusive}
            </dd>
          </div>
          <div>
            <dt>Skill vocabulary</dt>
            <dd>{report.provenance.taxonomy_version ?? "unknown"}</dd>
          </div>
          <div>
            <dt>Extraction</dt>
            <dd>
              {report.provenance.extraction_method ?? "unknown"} · batch{" "}
              {report.provenance.batch_id.slice(0, 12)}
            </dd>
          </div>
        </dl>
      </section>
    </article>
  );
}
