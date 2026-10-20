import { displayedChange } from "./careerFormat";

type SkillRow = {
  period: string;
  postings_mentioning_skill: number;
  total_postings: number;
  share_pct: number | null;
  change_percentage_points: number | null;
  comparison_state: string;
};
type SkillLike = { skill_id: string; name: string; periods: SkillRow[] };

export type MoverRow = {
  id: string;
  name: string;
  share: number;
  postings: number;
  total: number;
  change: number | null;
};

export const MOVER_MIN_POSTINGS = 30;
const MOVER_LIMIT = 5;

function toRow(skill: SkillLike, row: SkillRow): MoverRow | null {
  return row.share_pct === null
    ? null
    : {
        id: skill.skill_id,
        name: skill.name,
        share: row.share_pct,
        postings: row.postings_mentioning_skill,
        total: row.total_postings,
        change: row.change_percentage_points,
      };
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2
    ? sorted[middle]
    : (sorted[middle - 1] + sorted[middle]) / 2;
}

/**
 * Skills that rose or fell most since the previous month, and the most common ones.
 * A skill only counts as a mover when the report says its comparison is valid and at least
 * MOVER_MIN_POSTINGS postings mention it, so a tiny skill's jump cannot top the list.
 */
export function computeMovers(skills: SkillLike[], period: string) {
  const rows = skills.flatMap((skill) => {
    const row = skill.periods.find((item) => item.period === period);
    const mapped = row ? toRow(skill, row) : null;
    return row && mapped ? [{ row, mapped }] : [];
  });
  const eligible = rows.filter(
    ({ row, mapped }) =>
      row.comparison_state === "comparable" &&
      mapped.change !== null &&
      mapped.postings >= MOVER_MIN_POSTINGS,
  );
  const byMovement = (a: MoverRow, b: MoverRow) =>
    Math.abs(b.change ?? 0) - Math.abs(a.change ?? 0) ||
    b.postings - a.postings ||
    a.name.localeCompare(b.name);
  const moved = (direction: 1 | -1) =>
    eligible
      .map(({ mapped }) => mapped)
      .filter((item) => Math.sign(displayedChange(item.change) ?? 0) === direction)
      .sort(byMovement)
      .slice(0, MOVER_LIMIT);
  return {
    rising: moved(1),
    falling: moved(-1),
    common: rows
      .map(({ mapped }) => mapped)
      .sort((a, b) => b.share - a.share || a.name.localeCompare(b.name))
      .slice(0, MOVER_LIMIT),
    comparableCount: eligible.length,
    // How far a typical skill moved, so small changes are not over-read.
    typicalMove:
      eligible.length >= 5
        ? median(eligible.map(({ mapped }) => Math.abs(mapped.change ?? 0)))
        : null,
  };
}
