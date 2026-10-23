import {
  deltaDirection,
  formatChange,
  formatDelta,
  formatShare,
} from "./careerFormat";

export type RankedSkill = {
  id: string;
  name: string;
  share: number;
  postings: number;
  total: number;
  change: number | null;
  /** Share by month, oldest first; null where the month is too small to compare. */
  history: Array<number | null>;
};

// A flat series should look flat: the vertical scale never spans less than this many points.
const SPARK_MIN_SPAN = 4;

function Sparkline({ values }: { values: Array<number | null> }) {
  const known = values.flatMap((value, index) =>
    value === null ? [] : [{ value, index }],
  );
  if (known.length < 2) return <span className="skill-ranking__spark" />;
  const width = 72;
  const height = 22;
  const low = Math.min(...known.map((point) => point.value));
  const high = Math.max(...known.map((point) => point.value));
  const span = Math.max(high - low, SPARK_MIN_SPAN);
  const floor = (low + high) / 2 - span / 2;
  const x = (index: number) =>
    2 + (index * (width - 4)) / Math.max(1, values.length - 1);
  const y = (value: number) => height - 3 - ((value - floor) / span) * (height - 6);
  const last = known[known.length - 1];
  return (
    <svg
      className="skill-ranking__spark"
      viewBox={`0 0 ${width} ${height}`}
      aria-hidden="true"
    >
      <polyline
        points={known.map((point) => `${x(point.index)},${y(point.value)}`).join(" ")}
      />
      <circle cx={x(last.index)} cy={y(last.value)} r="2.25" />
    </svg>
  );
}

/** Every skill in the view, longest bar first, with exact values beside each bar. */
export default function SkillRanking({
  skills,
  maxShare,
  selectedId,
  onSelect,
  changeLabel = "Change",
  historyLabel = "6 months",
}: {
  skills: RankedSkill[];
  maxShare: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Column names; the pooled view shows the latest month's change and every month. */
  changeLabel?: string;
  historyLabel?: string;
}) {
  return (
    <div className="skill-ranking">
      <div className="skill-ranking__head" aria-hidden="true">
        <span />
        <span>Skill</span>
        <span>Share of postings</span>
        <span>{changeLabel}</span>
        <span>{historyLabel}</span>
      </div>
      <ol>
        {skills.map((skill, index) => (
          <li key={skill.id}>
            <button
              type="button"
              data-selected={skill.id === selectedId}
              aria-pressed={skill.id === selectedId}
              aria-label={`${skill.name}: ${formatShare(skill.share)} of postings, ${skill.postings.toLocaleString()} of ${skill.total.toLocaleString()}; ${formatChange(skill.change)}`}
              onClick={() => onSelect(skill.id)}
            >
              <span className="skill-ranking__rank" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
              <span className="skill-ranking__name">{skill.name}</span>
              <span className="skill-ranking__bar" aria-hidden="true">
                <span
                  style={{
                    transform: `scaleX(${maxShare > 0 ? skill.share / maxShare : 0})`,
                  }}
                />
              </span>
              <span className="skill-ranking__share">
                {formatShare(skill.share)}
              </span>
              <span
                className="skill-ranking__change"
                data-direction={deltaDirection(skill.change)}
              >
                {formatDelta(skill.change)}
              </span>
              <Sparkline values={skill.history} />
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}
