import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { ChartNoAxesColumnIncreasing, Pause, Play } from "lucide-react";

const skills = [
  { name: "Python", color: "citron", shares: [31, 28, 25, 26, 30, 32] },
  { name: "SQL", color: "sky", shares: [27, 29, 27, 24, 24, 26] },
  { name: "TypeScript", color: "iris", shares: [23, 24, 25, 28, 26, 23] },
  { name: "AWS", color: "amber", shares: [20, 22, 21, 19, 21, 22] },
  { name: "Docker", color: "mint", shares: [16, 17, 19, 23, 21, 18] },
  { name: "Kubernetes", color: "sky", shares: [18, 20, 20, 20, 18, 17] },
  { name: "Git", color: "amber", shares: [14, 13, 12, 14, 16, 15] },
  { name: "React", color: "iris", shares: [13, 15, 17, 15, 14, 12] },
  { name: "PostgreSQL", color: "mint", shares: [10, 11, 14, 17, 15, 12] },
  { name: "Terraform", color: "citron", shares: [7, 10, 12, 13, 11, 9] },
];
const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"];
const monthDuration = 4000;
const period = months.length * monthDuration;
const scaleMax = 40;
const frameInterval = 1000 / 30;
const rankTransition = 220 / monthDuration;
const compactQuery = "(max-width: 900px)";
const motionQuery = "(prefers-reduced-motion: reduce)";
const trackCells = Array.from({ length: 26 }, (_, index) => index);
const emptyTrack = trackCells.map((cell) => <span key={cell}>·</span>);
const filledTrack = trackCells.map((cell) => (
  <span key={cell}>{"#@#%"[cell % 4]}</span>
));

// A periodic cubic spline keeps each bar and its velocity continuous at the loop seam.
function sampleShare(shares: number[], month: number) {
  const position = Math.floor(month);
  const fraction = month - position;
  const at = (index: number) => shares[(index + shares.length) % shares.length];
  const start = at(position);
  const end = at(position + 1);
  const startSlope = (end - at(position - 1)) / 2;
  const endSlope = (at(position + 2) - start) / 2;
  return (
    start +
    fraction *
      (startSlope +
        fraction *
          (3 * (end - start) -
            2 * startSlope -
            endSlope +
            fraction * (2 * (start - end) + startSlope + endSlope)))
  );
}

export function SkillTrendBackdrop() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    function draw() {
      if (!canvas || !ctx) return;
      const { clientWidth: width, clientHeight: height } = canvas;
      if (!width || !height) return;
      const density = Math.min(window.devicePixelRatio, 2);
      canvas.width = Math.round(width * density);
      canvas.height = Math.round(height * density);
      ctx.scale(density, density);

      for (let x = 3; x < width; x += 6) {
        const progress = x / width;
        const rising = 0.88 - 0.72 * progress + 0.14 * Math.sin(progress * 5.7);
        const falling = 0.27 + 0.57 * progress - 0.1 * Math.sin(progress * 6.5);
        for (let y = 3; y < height; y += 6) {
          const position = y / height;
          const lift = Math.exp(-((position - rising) ** 2) / 0.017);
          const drop = Math.exp(-((position - falling) ** 2) / 0.009);
          const weight = Math.max(lift * 0.9, drop * 0.58);
          if (weight < 0.07) continue;
          ctx.fillStyle = lift > drop ? "#c3e84f" : "#a3ad92";
          ctx.globalAlpha = weight * 0.31;
          ctx.beginPath();
          ctx.arc(x, y, 0.35 + weight * 1.5, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    draw();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="career-auth-backdrop" aria-hidden="true">
      <canvas ref={canvasRef} />
    </div>
  );
}

export default function SkillTrendPreview() {
  const titleId = useId();
  const figureRef = useRef<HTMLElement>(null);
  const elapsedRef = useRef(0);
  const [elapsed, setElapsed] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [inView, setInView] = useState(
    typeof IntersectionObserver === "undefined",
  );
  const [compact, setCompact] = useState(
    () => window.matchMedia?.(compactQuery).matches ?? false,
  );
  const [reducedMotion, setReducedMotion] = useState(
    () => window.matchMedia?.(motionQuery).matches ?? false,
  );

  useEffect(() => {
    const motion = window.matchMedia?.(motionQuery);
    const size = window.matchMedia?.(compactQuery);
    const onMotion = (event: MediaQueryListEvent) =>
      setReducedMotion(event.matches);
    const onSize = (event: MediaQueryListEvent) => setCompact(event.matches);
    motion?.addEventListener("change", onMotion);
    size?.addEventListener("change", onSize);
    const figure = figureRef.current;
    const observer =
      figure && typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            ([entry]) =>
              setInView(
                entry.isIntersecting && entry.intersectionRatio >= 0.35,
              ),
            { threshold: 0.35 },
          )
        : null;
    if (figure) observer?.observe(figure);
    return () => {
      motion?.removeEventListener("change", onMotion);
      size?.removeEventListener("change", onSize);
      observer?.disconnect();
    };
  }, []);

  useEffect(() => {
    if (!playing || reducedMotion || !inView) return;
    let request = 0;
    let previous: number | undefined;

    function tick(now: number) {
      previous ??= now;
      const delta = now - previous;
      if (delta >= frameInterval - 0.5) {
        elapsedRef.current =
          (elapsedRef.current + Math.min(delta, 100)) % period;
        previous = now;
        setElapsed(elapsedRef.current);
      }
      request = requestAnimationFrame(tick);
    }

    function syncVisibility() {
      cancelAnimationFrame(request);
      previous = undefined;
      if (!document.hidden) request = requestAnimationFrame(tick);
    }

    syncVisibility();
    document.addEventListener("visibilitychange", syncVisibility);
    return () => {
      cancelAnimationFrame(request);
      document.removeEventListener("visibilitychange", syncVisibility);
    };
  }, [inView, playing, reducedMotion]);

  const month = elapsed / monthDuration;
  const monthIndex = Math.floor(month);
  const visibleSkills = compact ? skills.slice(0, 6) : skills;
  const rows = visibleSkills.map((skill) => ({
    ...skill,
    share: sampleShare(skill.shares, month),
    change:
      sampleShare(skill.shares, month) -
      sampleShare(skill.shares, month - 0.25),
    before: sampleShare(skill.shares, month - rankTransition),
    after: sampleShare(skill.shares, month + rankTransition),
  }));
  const ranked = [...rows].sort((a, b) => b.share - a.share);

  function handlePlayback() {
    if (reducedMotion) {
      elapsedRef.current = ((monthIndex + 1) * monthDuration) % period;
      setElapsed(elapsedRef.current);
    } else {
      setPlaying((value) => !value);
    }
  }

  return (
    <figure
      className="career-auth-trend"
      ref={figureRef}
      aria-labelledby={titleId}
    >
      <figcaption className="career-auth-trend-header">
        <div className="career-auth-trend-caption">
          <ChartNoAxesColumnIncreasing size={19} aria-hidden="true" />
          <div>
            <h2 id={titleId}>Skills in tech job postings</h2>
            <p>Share of postings mentioning each skill</p>
          </div>
        </div>
        <span className="career-auth-trend-sample">Sample data</span>
      </figcaption>
      <div className="career-auth-trend-axis" aria-hidden="true">
        <span>Rank</span>
        <span>Skill</span>
        <span className="career-auth-trend-scale">
          <span>0%</span>
          <span>{scaleMax}%</span>
        </span>
        <span>Share</span>
      </div>
      <ol
        className="career-auth-trend-rows"
        role="list"
        style={{ "--row-count": rows.length } as CSSProperties}
      >
        {rows.map((row, rowIndex) => {
          const rank = ranked.indexOf(row);
          // Ease around a timed rank crossing, even when the bars move at different speeds.
          const position = rows.reduce((sum, other, otherIndex) => {
            if (row === other) return sum;
            const before = other.before - row.before;
            const after = other.after - row.after;
            const winsTie = otherIndex < rowIndex;
            const wasAhead = before > 0 || (before === 0 && winsTie);
            const willLead = after > 0 || (after === 0 && winsTie);
            if (wasAhead === willLead) return sum + Number(wasAhead);
            const progress = after / (after - before);
            const eased = progress * progress * (3 - 2 * progress);
            return sum + (willLead ? eased : 1 - eased);
          }, 0);
          const direction =
            row.change > 0.09 ? "up" : row.change < -0.09 ? "down" : "steady";
          const crossing = !reducedMotion && position % 1 !== 0;
          return (
            <li
              key={row.name}
              data-skill={row.name}
              data-tone={row.color}
              data-direction={direction}
              data-crossing={crossing || undefined}
              style={
                {
                  "--rank": reducedMotion ? rank : position,
                  "--bar-share": `${(row.share / scaleMax) * 100}%`,
                } as CSSProperties
              }
            >
              <span
                className="career-auth-trend-rank"
                aria-label={`Rank ${rank + 1}`}
              >
                {String(rank + 1).padStart(2, "0")}
              </span>
              <span className="career-auth-trend-skill">{row.name}</span>
              <span className="career-auth-trend-bar" aria-hidden="true">
                <span>{emptyTrack}</span>
                <span>{filledTrack}</span>
              </span>
              <span className="career-auth-trend-share">
                {row.share.toFixed(1)}%
              </span>
              <span className="career-auth-trend-direction" aria-hidden="true">
                {direction === "up" ? "↑" : direction === "down" ? "↓" : "–"}
              </span>
              <span className="sr-only">
                ,{" "}
                {direction === "steady"
                  ? "steady"
                  : direction === "up"
                    ? "rising"
                    : "falling"}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="career-auth-trend-footer">
        <ol className="career-auth-trend-months" aria-label="Sample months">
          {months.map((label, index) => (
            <li
              key={label}
              aria-current={monthIndex === index ? "true" : undefined}
            >
              <span>{label}</span>
            </li>
          ))}
        </ol>
        <button type="button" onClick={handlePlayback}>
          {reducedMotion ? (
            "Next month"
          ) : playing ? (
            <>
              <Pause size={13} aria-hidden="true" /> Pause
            </>
          ) : (
            <>
              <Play size={13} aria-hidden="true" /> Play
            </>
          )}
        </button>
      </div>
      {reducedMotion && (
        <span role="status" className="sr-only">
          Sample month {months[monthIndex]}
        </span>
      )}
    </figure>
  );
}
