import {
  KIND_LABELS,
  SKILL_KINDS,
  type KindFilter,
} from "./skillKinds";

/** One choice of skill type shared by every list and chart; empty types stay out of the way. */
export default function SkillKindSwitcher({
  value,
  counts,
  onChange,
}: {
  value: KindFilter;
  counts: Record<KindFilter, number>;
  onChange: (kind: KindFilter) => void;
}) {
  const options: KindFilter[] = [
    "all",
    ...SKILL_KINDS.filter((kind) => counts[kind] > 0 || kind === value),
  ];
  return (
    <section className="career-kind" aria-labelledby="career-kind-title">
      <h2 id="career-kind-title">Skill type</h2>
      <div
        className="career-kind-options"
        role="group"
        aria-labelledby="career-kind-title"
      >
        {options.map((kind) => (
          <button
            type="button"
            key={kind}
            aria-pressed={value === kind}
            onClick={() => onChange(kind)}
          >
            {KIND_LABELS[kind]}
            <span className="career-kind-count">
              {counts[kind]}
              <span className="sr-only">{counts[kind] === 1 ? " skill" : " skills"}</span>
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}
