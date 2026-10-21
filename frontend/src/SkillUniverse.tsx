import { useEffect, useMemo, useRef, useState } from "react";
import {
  drag,
  forceCollide,
  forceSimulation,
  forceX,
  forceY,
  select,
  zoom,
  zoomIdentity,
  type SimulationNodeDatum,
  type ZoomBehavior,
} from "d3";
import { Minus, Plus, Scan } from "lucide-react";
import { Button } from "@/components/ui/button";

export type UniverseSkill = {
  id: string;
  name: string;
  share: number;
  postings: number;
  total: number;
  change: number | null;
};

export type BubbleSize = "share" | "change";
export type BubbleColor = "change" | "share";

type OrbitNode = SimulationNodeDatum & UniverseSkill & { radius: number };
type Hovered = { skill: UniverseSkill; x: number; y: number };

function changeAtDisplayPrecision(value: number | null): number | null {
  if (value === null) return null;
  const rounded = Math.round(value * 10) / 10;
  return rounded === 0 ? 0 : rounded;
}

function changeWords(value: number): string {
  const rounded = changeAtDisplayPrecision(value);
  if (rounded === 0 || rounded === null) return "unchanged";
  return `${rounded > 0 ? "up" : "down"} ${Math.abs(rounded).toFixed(1)} percentage points`;
}

function bubbleTone(skill: UniverseSkill, mode: BubbleColor): string {
  if (mode === "share") {
    if (skill.share >= 30) return "high";
    if (skill.share >= 10) return "medium";
    return "low";
  }
  const change = changeAtDisplayPrecision(skill.change);
  return change === null
    ? "unknown"
    : change > 0
      ? "rising"
      : change < 0
        ? "falling"
        : "steady";
}

function shortLabel(name: string, radius: number): string {
  const maxLength = radius >= 52 ? 17 : radius >= 38 ? 12 : 8;
  return name.length > maxLength
    ? `${name.slice(0, maxLength - 1).trimEnd()}…`
    : name;
}

export default function SkillUniverse({
  skills,
  selectedId,
  onSelect,
  sizeBy,
  colorBy,
}: {
  skills: UniverseSkill[];
  selectedId: string | null;
  onSelect: (skillId: string) => void;
  sizeBy: BubbleSize;
  colorBy: BubbleColor;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const layerRef = useRef<SVGGElement>(null);
  const nodeRefs = useRef(new Map<string, SVGGElement>());
  const previousPositions = useRef(new Map<string, { x: number; y: number }>());
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const [width, setWidth] = useState(1100);
  const [hovered, setHovered] = useState<Hovered | null>(null);
  // The first tooltip fades in; moving straight to a neighbouring bubble shows the next one at once.
  const tooltipOpen = useRef(false);
  const tooltipClosedAt = useRef(0);
  const [tooltipInstant, setTooltipInstant] = useState(false);
  const [roving, setRoving] = useState<string | null>(null);
  const height = Math.max(460, Math.min(740, width * 0.59));

  useEffect(() => {
    if (!hostRef.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const measured = Math.round(entry.contentRect.width);
      if (measured > 0) setWidth(measured);
    });
    observer.observe(hostRef.current);
    return () => observer.disconnect();
  }, []);

  const nodes = useMemo(() => {
    const area = width * height * 0.49;
    const weights = skills.map((skill) =>
      sizeBy === "share" ? skill.share : Math.abs(skill.change ?? 0),
    );
    const totalWeight =
      weights.reduce((sum, value) => sum + Math.max(value, 0.2), 0) || 1;
    return skills.map((skill, index): OrbitNode => {
      const weight = Math.max(weights[index], 0.2);
      const radius = Math.min(
        width < 540 ? 60 : 86,
        Math.max(11, Math.sqrt(((weight / totalWeight) * area) / Math.PI)),
      );
      const old = previousPositions.current.get(skill.id);
      const angle = index * 2.399963229728653;
      const distance =
        Math.sqrt(index / Math.max(1, skills.length)) *
        Math.min(width, height) *
        0.39;
      return {
        ...skill,
        radius,
        x: old?.x ?? width / 2 + Math.cos(angle) * distance,
        y: old?.y ?? height / 2 + Math.sin(angle) * distance,
      };
    });
  }, [skills, sizeBy, width, height]);

  useEffect(() => {
    const svg = svgRef.current;
    const layer = layerRef.current;
    if (!svg || !layer) return;
    const behavior = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.55, 5])
      .filter((event: Event) => {
        const target = event.target;
        return !(
          target instanceof Element && target.closest(".skill-universe-node")
        );
      })
      .on("zoom", (event) =>
        layer.setAttribute("transform", event.transform.toString()),
      );
    zoomRef.current = behavior;
    select(svg).call(behavior);
    return () => {
      select(svg).on(".zoom", null);
      zoomRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!nodes.length) return;
    const reducedMotion =
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const simulation = forceSimulation(nodes)
      .force("x", forceX<OrbitNode>(width / 2).strength(0.035))
      .force("y", forceY<OrbitNode>(height / 2).strength(0.045))
      .force(
        "collide",
        forceCollide<OrbitNode>()
          .radius((node) => node.radius + 2)
          .strength(0.95)
          .iterations(2),
      )
      // A firm settle (about a second) rather than a long drift after every filter change.
      .alphaDecay(0.12)
      .velocityDecay(0.55);
    const paint = () => {
      for (const node of nodes) {
        node.x = Math.max(
          node.radius + 4,
          Math.min(width - node.radius - 4, node.x ?? width / 2),
        );
        node.y = Math.max(
          node.radius + 4,
          Math.min(height - node.radius - 4, node.y ?? height / 2),
        );
        nodeRefs.current
          .get(node.id)
          ?.setAttribute("transform", `translate(${node.x}, ${node.y})`);
        previousPositions.current.set(node.id, { x: node.x, y: node.y });
      }
    };
    if (reducedMotion) {
      simulation.stop();
      for (let index = 0; index < 140; index += 1) simulation.tick();
      paint();
    } else {
      simulation.on("tick", paint);
      paint();
    }
    const layer = layerRef.current;
    if (layer && !reducedMotion) {
      select(layer)
        .selectAll<SVGGElement, OrbitNode>(".skill-universe-node")
        .data(nodes)
        .call(
          drag<SVGGElement, OrbitNode>()
            .on("start", (event, node) => {
              if (!event.active) simulation.alphaTarget(0.18).restart();
              node.fx = node.x;
              node.fy = node.y;
            })
            .on("drag", (event, node) => {
              node.fx = event.x;
              node.fy = event.y;
            })
            .on("end", (event, node) => {
              if (!event.active) simulation.alphaTarget(0);
              node.fx = null;
              node.fy = null;
            }),
        );
    }
    return () => {
      simulation.stop();
      if (layer)
        select(layer).selectAll(".skill-universe-node").on(".drag", null);
    };
  }, [nodes, width, height]);

  // One tab stop for the whole chart; arrow keys move between bubbles in list order.
  const tabStop =
    nodes.find((node) => node.id === roving)?.id ??
    nodes.find((node) => node.id === selectedId)?.id ??
    nodes[0]?.id;
  function moveFocus(from: number, key: string) {
    const last = nodes.length - 1;
    const target =
      key === "ArrowRight" || key === "ArrowDown"
        ? Math.min(last, from + 1)
        : key === "ArrowLeft" || key === "ArrowUp"
          ? Math.max(0, from - 1)
          : key === "Home"
            ? 0
            : key === "End"
              ? last
              : null;
    if (target === null) return false;
    const id = nodes[target].id;
    setRoving(id);
    nodeRefs.current.get(id)?.focus();
    return true;
  }

  function adjustZoom(factor: number) {
    const svg = svgRef.current;
    const behavior = zoomRef.current;
    if (svg && behavior) select(svg).call(behavior.scaleBy, factor);
  }

  function resetZoom() {
    const svg = svgRef.current;
    const behavior = zoomRef.current;
    if (svg && behavior) select(svg).call(behavior.transform, zoomIdentity);
  }

  function openTooltip(next: Hovered) {
    if (!tooltipOpen.current) {
      tooltipOpen.current = true;
      setTooltipInstant(performance.now() - tooltipClosedAt.current < 400);
    }
    setHovered(next);
  }

  function closeTooltip() {
    tooltipOpen.current = false;
    tooltipClosedAt.current = performance.now();
    setHovered(null);
  }

  function showTooltip(
    skill: UniverseSkill,
    event: React.PointerEvent<SVGGElement>,
  ) {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return;
    openTooltip({
      skill,
      x: Math.max(110, Math.min(rect.width - 110, event.clientX - rect.left)),
      y: Math.max(75, event.clientY - rect.top),
    });
  }

  if (!skills.length)
    return (
      <p className="skill-universe-empty">
        No measurable skills are available for these filters.
      </p>
    );

  return (
    <div className="skill-universe" ref={hostRef}>
      <div className="skill-universe-tools" aria-label="Bubble view controls">
        <Button
          type="button"
          size="icon-sm"
          variant="outline"
          aria-label="Zoom in"
          onClick={() => adjustZoom(1.35)}
        >
          <Plus />
        </Button>
        <Button
          type="button"
          size="icon-sm"
          variant="outline"
          aria-label="Zoom out"
          onClick={() => adjustZoom(1 / 1.35)}
        >
          <Minus />
        </Button>
        <Button
          type="button"
          size="icon-sm"
          variant="outline"
          aria-label="Reset zoom and position"
          onClick={resetZoom}
        >
          <Scan />
        </Button>
      </div>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${width} ${height}`}
        aria-label="Interactive skill bubbles. Use the arrow keys to move between bubbles and Enter to open one, or drag, pan and zoom with a pointer."
        role="group"
      >
        <g ref={layerRef}>
          {nodes.map((node, nodeIndex) => (
            <g
              key={node.id}
              ref={(element) => {
                if (element) nodeRefs.current.set(node.id, element);
                else nodeRefs.current.delete(node.id);
              }}
              className="skill-universe-node"
              data-tone={bubbleTone(node, colorBy)}
              data-selected={selectedId === node.id}
              transform={`translate(${node.x ?? width / 2}, ${node.y ?? height / 2})`}
              role="button"
              tabIndex={node.id === tabStop ? 0 : -1}
              aria-label={`${node.name}: ${node.share.toFixed(1)}% of ${node.total.toLocaleString()} postings, ${node.postings.toLocaleString()} postings mentioning it; ${node.change === null ? "no prior comparison" : `${changeWords(node.change)} versus the previous month`}`}
              onClick={() => onSelect(node.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(node.id);
                } else if (moveFocus(nodeIndex, event.key)) {
                  event.preventDefault();
                }
              }}
              onPointerEnter={(event) => showTooltip(node, event)}
              onPointerMove={(event) => showTooltip(node, event)}
              onPointerLeave={closeTooltip}
              onFocus={() => {
                setRoving(node.id);
                openTooltip({
                  skill: node,
                  x: node.x ?? width / 2,
                  y: node.y ?? height / 2,
                });
              }}
              onBlur={closeTooltip}
            >
              <circle r={node.radius} />
              {node.radius >= 25 && (
                <text
                  className="skill-universe-label"
                  textAnchor="middle"
                  y={node.radius >= 37 ? -3 : 4}
                  aria-hidden="true"
                >
                  {shortLabel(node.name, node.radius)}
                </text>
              )}
              {node.radius >= 37 && (
                <text
                  className="skill-universe-value"
                  textAnchor="middle"
                  y="19"
                  aria-hidden="true"
                >
                  {node.change !== null && Math.round(node.change * 10) !== 0 && (
                    <tspan className="skill-universe-arrow">
                      {node.change > 0 ? "▲ " : "▼ "}
                    </tspan>
                  )}
                  {node.share.toFixed(1)}%
                </text>
              )}
            </g>
          ))}
        </g>
      </svg>
      {hovered && (
        <div
          className="skill-universe-tooltip"
          data-instant={tooltipInstant}
          style={{ left: hovered.x, top: hovered.y }}
          aria-hidden="true"
        >
          <strong>{hovered.skill.name}</strong>
          <span>
            {hovered.skill.share.toFixed(1)}% ·{" "}
            {hovered.skill.postings.toLocaleString()} of{" "}
            {hovered.skill.total.toLocaleString()} postings
          </span>
          <small>
            {hovered.skill.change !== null &&
              Math.round(hovered.skill.change * 10) !== 0 &&
              (hovered.skill.change > 0 ? "▲ " : "▼ ")}
            {hovered.skill.change === null
              ? "No comparable prior month"
              : `${changeWords(hovered.skill.change)} vs prior month`}
          </small>
        </div>
      )}
    </div>
  );
}
