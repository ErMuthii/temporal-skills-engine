import { useEffect, useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiBaseUrl } from "./apiBaseUrl";
import { ApiResponseError, readApi, useApiFetch } from "./authApi";
import {
  formatChange,
  formatMonth,
  formatShare,
  postingsLabel,
} from "./careerFormat";

type CourseRef = { course_id: string; title: string };
type GapSkill = {
  skill_id: string;
  name: string;
  category: string | null;
  share_pct: number;
  postings: number;
  change_percentage_points: number | null;
  comparison_state: string;
  status: "covered" | "gap" | "related";
  courses: CourseRef[];
  related: {
    course_title: string;
    line: string;
    similarity: number;
  } | null;
};
type GapReport = {
  gap_id: string;
  source_kind: "real" | "synthetic_example";
  programme: { institution: string; programme: string };
  market: {
    period: string;
    role: string | null;
    country: string | null;
    total_postings: number;
  };
  coverage: {
    top_n: number;
    covered: number;
    related: number;
    gaps: number;
    covered_pct: number;
    share_weighted_pct: number;
  };
  skills: GapSkill[];
  taught_rarely_named: Array<{
    skill_id: string;
    name: string;
    share_pct: number | null;
    courses: CourseRef[];
  }>;
  rare_share_pct: number;
  curriculum: {
    courses: Array<{
      course_id: string;
      title: string;
      skills_named: number;
      skills: Array<{ skill_id: string; name: string }>;
    }>;
  };
  explanation: {
    sentences: Array<{ text: string }>;
    caveats: string[];
  };
};
type Summary = { gap_id: string; programme: { programme: string }; period: string };

const roleNames: Record<string, string> = {
  software_engineering: "software engineering",
  data_ai: "data and AI",
  infrastructure: "cloud and infrastructure",
  cybersecurity: "cybersecurity",
  quality_assurance: "quality assurance",
  mobile_development: "mobile development",
};

function SkillRow({ skill }: { skill: GapSkill }) {
  return (
    <li>
      <strong>{skill.name}</strong>
      <span>In {formatShare(skill.share_pct)} of postings</span>
      <small>
        {skill.comparison_state === "comparable"
          ? formatChange(skill.change_percentage_points)
          : "No comparison"}
      </small>
      {skill.status === "covered" && (
        <em>Named in {skill.courses.map((c) => c.title).join("; ")}</em>
      )}
      {skill.status === "related" && skill.related && (
        <em>
          Close to a topic in {skill.related.course_title}: &ldquo;
          {skill.related.line}&rdquo; (similarity{" "}
          {skill.related.similarity.toFixed(2)})
        </em>
      )}
    </li>
  );
}

export default function CurriculumGap() {
  const apiFetch = useApiFetch();
  const [reports, setReports] = useState<Summary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [report, setReport] = useState<GapReport | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    void readApi<{ items: Summary[] }>(apiFetch, `${apiBaseUrl}/curriculum/gaps`)
      .then((result) => {
        if (active) setReports(result.items);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [apiFetch]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const query = selected ? `?gap_id=${selected}` : "";
    void readApi<GapReport>(apiFetch, `${apiBaseUrl}/curriculum/gap${query}`)
      .then((result) => {
        if (active) setReport(result);
      })
      .catch((cause: Error) => {
        if (active) {
          setReport(null);
          setError(cause);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [apiFetch, selected, retry]);

  const byStatus = (status: GapSkill["status"]) =>
    report?.skills.filter((skill) => skill.status === status) ?? [];

  return (
    <div className="career-dashboard career-page career-gap">
      <header className="career-page-head">
        <span className="career-eyebrow">Admin preview</span>
        <h1>How a curriculum compares with job postings</h1>
        <p>
          Which of the skills named most often in postings also appear in a
          programme&rsquo;s course outlines.
        </p>
      </header>
      {loading ? (
        <div className="career-loading" role="status" aria-label="Loading analysis">
          <Skeleton className="h-7 w-52" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : error && !(error instanceof ApiResponseError && error.status === 404) ? (
        <Alert variant="destructive">
          <AlertTitle>Curriculum analysis unavailable</AlertTitle>
          <AlertDescription>We could not load the analysis. Try the request again.</AlertDescription>
          <Button variant="outline" onClick={() => setRetry((value) => value + 1)}>Try again</Button>
        </Alert>
      ) : !report ? (
        <Alert>
          <AlertTitle>No analysis to show</AlertTitle>
          <AlertDescription>
            {error?.message ?? "No curriculum analysis has been prepared yet."}
          </AlertDescription>
        </Alert>
      ) : (
        <>
          {report.source_kind === "synthetic_example" && (
            <Alert className="curriculum-example" role="note">
              <AlertTitle>Synthetic example</AlertTitle>
              <AlertDescription>
                These outlines are invented for demonstration. Nothing on this
                page describes a real curriculum.
              </AlertDescription>
            </Alert>
          )}
          {reports.length > 1 && (
            <div className="career-control">
              <label htmlFor="career-gap-report">Analysis</label>
              <select
                id="career-gap-report"
                value={report.gap_id}
                onChange={(event) => setSelected(event.target.value)}
              >
                {reports.map((item) => (
                  <option key={item.gap_id} value={item.gap_id}>
                    {item.programme.programme} · {formatMonth(item.period)}
                  </option>
                ))}
              </select>
            </div>
          )}
          <p className="career-gap-scope">
            {report.programme.programme}, {report.programme.institution}.
            Compared with{" "}
            {report.market.role ? roleNames[report.market.role] : "digital tech"}{" "}
            postings in {formatMonth(report.market.period)} (
            {postingsLabel(report.market.total_postings)}).
          </p>
          <section className="career-explanation" aria-label="Summary">
            <h3>The short version</h3>
            <ul>
              {report.explanation.sentences.map((sentence) => (
                <li key={sentence.text}>{sentence.text}</li>
              ))}
            </ul>
            <details>
              <summary>How we checked these numbers</summary>
              <p>
                Every number was re-read from the analysis and compared with its
                sentence before it was shown.
              </p>
              <ul>
                {report.explanation.caveats.map((caveat) => (
                  <li key={caveat}>{caveat}</li>
                ))}
              </ul>
            </details>
          </section>
          <section className="career-gap-coverage" aria-labelledby="gap-coverage-title">
            <h2 id="gap-coverage-title">Coverage of the {report.coverage.top_n} most common skills</h2>
            <div
              className="career-gap-bar"
              role="img"
              aria-label={`${report.coverage.covered} named in the outlines, ${report.coverage.related} possibly covered, ${report.coverage.gaps} not named`}
            >
              <span data-kind="covered" style={{ flexGrow: report.coverage.covered }} />
              <span data-kind="related" style={{ flexGrow: report.coverage.related }} />
              <span data-kind="gap" style={{ flexGrow: report.coverage.gaps }} />
            </div>
            <dl>
              <div>
                <dt>Named in the outlines</dt>
                <dd>
                  {report.coverage.covered} of {report.coverage.top_n} (
                  {formatShare(report.coverage.covered_pct)})
                </dd>
              </div>
              <div>
                <dt>Possibly covered (please review)</dt>
                <dd>{report.coverage.related}</dd>
              </div>
              <div>
                <dt>Not named</dt>
                <dd>{report.coverage.gaps}</dd>
              </div>
              <div>
                <dt>Weighted by how often postings name each skill</dt>
                <dd>{formatShare(report.coverage.share_weighted_pct)}</dd>
              </div>
            </dl>
          </section>
          <div className="career-gap-columns">
            <section aria-label="Not named in the outlines">
              <h2>Not named in the outlines</h2>
              <ol className="career-gap-list">
                {byStatus("gap").map((skill) => (
                  <SkillRow key={skill.skill_id} skill={skill} />
                ))}
              </ol>
              {byStatus("gap").length === 0 && <p>Every common skill is named.</p>}
            </section>
            <section aria-label="Named in the outlines">
              <h2>Named in the outlines</h2>
              <ol className="career-gap-list">
                {byStatus("covered").map((skill) => (
                  <SkillRow key={skill.skill_id} skill={skill} />
                ))}
              </ol>
            </section>
          </div>
          {byStatus("related").length > 0 && (
            <section aria-label="Possibly covered">
              <h2>Possibly covered (please review)</h2>
              <p className="career-points-note">
                Not named, but close to a topic an outline covers. These are
                suggestions found by text similarity and are not counted as
                covered.
              </p>
              <ol className="career-gap-list">
                {byStatus("related").map((skill) => (
                  <SkillRow key={skill.skill_id} skill={skill} />
                ))}
              </ol>
            </section>
          )}
          {report.taught_rarely_named.length > 0 && (
            <section aria-label="Named in the outlines but rarely in postings">
              <h2>Named in the outlines, rarely in postings</h2>
              <p className="career-points-note">
                Skills the outlines name that appear in fewer than{" "}
                {formatShare(report.rare_share_pct)} of postings. That is not a
                judgement on teaching them.
              </p>
              <ul className="career-gap-list">
                {report.taught_rarely_named.map((item) => (
                  <li key={item.skill_id}>
                    <strong>{item.name}</strong>
                    <span>
                      {item.share_pct === null
                        ? "Not seen in these postings"
                        : `In ${formatShare(item.share_pct)} of postings`}
                    </span>
                    <em>Named in {item.courses.map((c) => c.title).join("; ")}</em>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <details className="career-gap-courses">
            <summary>Course by course ({report.curriculum.courses.length})</summary>
            <ul>
              {report.curriculum.courses.map((course) => (
                <li key={course.course_id}>
                  <strong>{course.title}</strong>
                  <span>
                    {course.skills_named === 0
                      ? "Names no tracked skill"
                      : course.skills.map((skill) => skill.name).join(", ")}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </div>
  );
}
