import { type ReactNode } from "react";

/** A thin line that fills with completed work; the numbers beside it carry the meaning. */
export function ProgressMeter({ done, total }: { done: number; total: number | null }) {
  const ratio = total && total > 0 ? Math.min(1, done / total) : 0;
  return (
    <span className="progress-meter" aria-hidden="true">
      <span style={{ transform: `scaleX(${ratio})` }} />
    </span>
  );
}

/** Review progress as "12 / 240" in the data voice, a progress line, and any detail below. */
export function ReviewProgress({
  done,
  total,
  label,
  detail,
}: {
  done: number;
  total: number | null | undefined;
  label: string;
  detail?: ReactNode;
}) {
  return (
    <div className="review__progress" aria-live="polite">
      <div className="review__progress-count">
        <strong>
          {done.toLocaleString()} / {total?.toLocaleString() ?? "–"}
        </strong>
        <span>{label}</span>
      </div>
      <ProgressMeter done={done} total={total ?? null} />
      {detail && <small>{detail}</small>}
    </div>
  );
}
