// What a learner would study, mirroring the backend taxonomy's `kind`. Reports built
// from taxonomies before local-skills/v5 carry `kind: null` and only appear under "all".
export type SkillKind =
  | "language"
  | "framework"
  | "tool"
  | "skill"
  | "concept"
  | "methodology"
  | "certification";
export type KindFilter = SkillKind | "all";

export const SKILL_KINDS: SkillKind[] = [
  "tool",
  "language",
  "framework",
  "skill",
  "concept",
  "methodology",
  "certification",
];

export const KIND_LABELS: Record<KindFilter, string> = {
  all: "All types",
  tool: "Tools & platforms",
  language: "Languages",
  framework: "Frameworks & libraries",
  skill: "Skill areas",
  concept: "Concepts & principles",
  methodology: "Methodologies",
  certification: "Certifications",
};

export const KIND_SINGULAR: Record<SkillKind, string> = {
  tool: "Tool or platform",
  language: "Language",
  framework: "Framework or library",
  skill: "Skill area",
  concept: "Concept or principle",
  methodology: "Methodology",
  certification: "Certification",
};

export function isKindFilter(value: string | null): value is KindFilter {
  return value === "all" || SKILL_KINDS.includes(value as SkillKind);
}

type Kinded = { kind?: SkillKind | null };

export function hasKinds(skills: Kinded[]): boolean {
  return skills.some((skill) => skill.kind);
}

// Hides rows only: every share keeps the full posting denominator.
export function filterByKind<T extends Kinded>(skills: T[], kind: KindFilter): T[] {
  return kind === "all" ? skills : skills.filter((skill) => skill.kind === kind);
}

export function countByKind(skills: Kinded[]): Record<KindFilter, number> {
  const counts = Object.fromEntries(
    ["all", ...SKILL_KINDS].map((kind) => [kind, 0]),
  ) as Record<KindFilter, number>;
  for (const skill of skills) {
    counts.all += 1;
    if (skill.kind) counts[skill.kind] += 1;
  }
  return counts;
}
