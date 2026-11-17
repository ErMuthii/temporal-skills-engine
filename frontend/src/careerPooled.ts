// Pooled shares for the Skills page: every month with postings combined (ADR 0002).
// A posting belongs to one month, so summing monthly counts gives distinct postings. Shares
// are withheld unless every month with postings has complete extraction and the pooled
// filter has at least the minimum sample, the same rules as the backend's pooled profile.

export const POOLED_MIN_POSTINGS = 30;

type PeriodRow = {
  period: string;
  total_postings: number;
  state: "complete" | "partial" | "no_data";
};
type SkillPeriodRow = {
  period: string;
  postings_mentioning_skill: number;
  change_percentage_points: number | null;
  comparison_state: string;
};
type SkillLike = { skill_id: string; periods: SkillPeriodRow[] };

export type PooledSkill = {
  postings: number;
  share: number | null;
  /** The most recent valid month-on-month change, kept as context. */
  latestChange: { period: string; points: number } | null;
};

export type Pooled = {
  state: "complete" | "partial" | "insufficient_sample" | "no_data";
  total: number;
  start: string | null;
  end: string | null;
  skills: Map<string, PooledSkill>;
};

export function latestChange(skill: SkillLike): PooledSkill["latestChange"] {
  for (const row of [...skill.periods].reverse()) {
    if (
      row.comparison_state === "comparable" &&
      row.change_percentage_points !== null
    )
      return { period: row.period, points: row.change_percentage_points };
  }
  return null;
}

export function pooledSkills(report: {
  periods: PeriodRow[];
  skills: SkillLike[];
}): Pooled {
  const months = report.periods.filter((item) => item.total_postings > 0);
  const total = months.reduce((sum, item) => sum + item.total_postings, 0);
  const state: Pooled["state"] =
    months.length === 0
      ? "no_data"
      : months.some((item) => item.state !== "complete")
        ? "partial"
        : total < POOLED_MIN_POSTINGS
          ? "insufficient_sample"
          : "complete";
  const included = new Set(months.map((item) => item.period));
  const skills = new Map<string, PooledSkill>();
  for (const skill of report.skills) {
    const postings = skill.periods
      .filter((row) => included.has(row.period))
      .reduce((sum, row) => sum + row.postings_mentioning_skill, 0);
    if (postings === 0) continue;
    skills.set(skill.skill_id, {
      postings,
      share: state === "complete" ? (100 * postings) / total : null,
      latestChange: latestChange(skill),
    });
  }
  return {
    state,
    total,
    start: months[0]?.period ?? null,
    end: months[months.length - 1]?.period ?? null,
    skills,
  };
}

/** The latest month whose extraction is complete; summaries are written per month. */
export function latestCompletePeriod(periods: PeriodRow[]): string | null {
  return (
    [...periods]
      .reverse()
      .find((item) => item.total_postings > 0 && item.state === "complete")
      ?.period ?? null
  );
}
