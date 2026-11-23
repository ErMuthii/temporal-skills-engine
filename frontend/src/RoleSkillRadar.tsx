import { Combobox } from "@base-ui/react/combobox";
import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { easeCubicInOut } from "d3";
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { RoleFamily } from "./CareerApp";
import { postingsLabel } from "./careerFormat";

const groups = [
  { id: "programming", label: "Programming" },
  { id: "data", label: "Data" },
  { id: "infrastructure", label: "Infrastructure" },
  { id: "security", label: "Networks & security" },
  { id: "delivery", label: "Delivery & testing", plotLabel: "Delivery" },
  { id: "other", label: "Other" },
] as const;

export type RoleSkillCoverage = {
  group: (typeof groups)[number]["id"];
  marked: number;
  total: number;
};

type PreviewRole = {
  id: string;
  label: string;
  family: RoleFamily;
  pathway: string;
  postings: number;
  similarity: number;
  sharedSkills: string[];
  sharedCount: number;
  coverage: RoleSkillCoverage[];
};

const center = { x: 180, y: 121 };
const radius = 76;
const duration = 240;

function radarPoint(axis: number, distance: number) {
  const angle = (axis * 2 * Math.PI) / groups.length - Math.PI / 2;
  return {
    x: center.x + Math.cos(angle) * distance,
    y: center.y + Math.sin(angle) * distance,
  };
}

function pointList(points: Array<{ x: number; y: number }>) {
  return points.map(({ x, y }) => `${x},${y}`).join(" ");
}

function useRadarMorph(values: Array<number | null>) {
  const displayed = useRef(values);
  const [frame, setFrame] = useState(values);

  useEffect(() => {
    const previous = displayed.current;
    if (values.every((value, index) => value === previous[index])) return;
    const motion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    let request = 0;
    let start: number | undefined;

    function settle() {
      cancelAnimationFrame(request);
      displayed.current = values;
      setFrame(values);
    }

    function draw(now: number) {
      start ??= now;
      const progress = Math.min(1, (now - start) / duration);
      const eased = easeCubicInOut(progress);
      if (progress === 1) {
        settle();
        return;
      }
      displayed.current = values.map((value, index) => {
        const from = previous[index];
        return from === null || value === null
          ? value
          : from + (value - from) * eased;
      });
      setFrame(displayed.current);
      request = requestAnimationFrame(draw);
    }

    if (motion?.matches) {
      settle();
      return;
    }

    const handlePreference = (event: MediaQueryListEvent) => {
      if (event.matches) settle();
    };
    motion?.addEventListener("change", handlePreference);
    request = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(request);
      motion?.removeEventListener("change", handlePreference);
    };
  }, [values]);

  return frame;
}

function RadarPlot({ values }: { values: Array<number | null> }) {
  const fillId = useId();
  const frame = useRadarMorph(values);
  const vertices = frame.map((value, axis) =>
    value === null || values[axis] === null
      ? null
      : radarPoint(axis, value * radius),
  );

  return (
    <svg
      className="career-role-radar-plot"
      viewBox="0 0 360 246"
      aria-hidden="true"
    >
      <defs>
        <pattern id={fillId} width="5" height="5" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="0.8" className="career-role-radar-dot" />
        </pattern>
      </defs>
      {[1, 0.75, 0.5, 0.25].map((ring) => (
        <polygon
          key={ring}
          className="career-role-radar-guide"
          points={pointList(
            groups.map((_, axis) => radarPoint(axis, radius * ring)),
          )}
        />
      ))}
      {groups.map((group, axis) => {
        const end = radarPoint(axis, radius);
        const label = radarPoint(axis, radius + 13);
        const anchor =
          axis === 0 || axis === 3 ? "middle" : axis < 3 ? "start" : "end";
        return (
          <g key={group.id}>
            <line
              className="career-role-radar-guide"
              x1={center.x}
              y1={center.y}
              x2={end.x}
              y2={end.y}
            />
            <text
              x={label.x}
              y={label.y}
              textAnchor={anchor}
              dominantBaseline="central"
              className={
                values[axis] === null
                  ? "career-role-radar-muted-label"
                  : undefined
              }
            >
              {"plotLabel" in group ? group.plotLabel : group.label}
            </text>
          </g>
        );
      })}
      {/* A missing spoke leaves the adjoining edges open. Zero coverage has a vertex at the center. */}
      {vertices.map((point, axis) => {
        const next = vertices[(axis + 1) % vertices.length];
        return (
          point &&
          next && (
            <g key={groups[axis].id}>
              <polygon
                points={pointList([center, point, next])}
                fill={`url(#${fillId})`}
              />
              <line
                x1={point.x}
                y1={point.y}
                x2={next.x}
                y2={next.y}
                className="career-role-radar-edge"
              />
            </g>
          )
        );
      })}
      {vertices.map(
        (point, axis) =>
          point && (
            <circle
              key={groups[axis].id}
              className="career-role-radar-vertex"
              cx={point.x}
              cy={point.y}
              r="3.4"
            />
          ),
      )}
    </svg>
  );
}

export default function RoleSkillRadar({
  roles,
  currentRole,
  saving,
  onUseRole,
}: {
  roles: [PreviewRole, ...PreviewRole[]];
  currentRole: string | null;
  saving: boolean;
  onUseRole: (family: RoleFamily, roleId: string) => void;
}) {
  const titleId = useId();
  const pickerId = useId();
  const [selection, setSelection] = useState<string | null>(null);
  const role =
    roles.find((item) => item.id === selection) ??
    roles.find((item) => item.id === currentRole) ??
    roles[0];
  const counts = useMemo(
    () =>
      groups.map((group) => {
        const count = role.coverage.find((item) => item.group === group.id);
        return {
          ...group,
          marked: count?.marked ?? 0,
          total: count?.total ?? 0,
        };
      }),
    [role.coverage],
  );
  const values = useMemo(
    () => counts.map(({ marked, total }) => (total ? marked / total : null)),
    [counts],
  );
  const topRoles = roles.slice(0, 3);

  return (
    <section className="career-role-radar" aria-labelledby={titleId}>
      <h3 id={titleId}>Skill overlap by group</h3>
      <div className="career-role-radar-controls">
        <div className="career-role-picker">
          <label htmlFor={pickerId}>
            Search {roles.length} {roles.length === 1 ? "role" : "roles"}
          </label>
          <Combobox.Root
            items={roles}
            value={role}
            itemToStringLabel={(item) => item.label}
            itemToStringValue={(item) => item.id}
            isItemEqualToValue={(item, value) => item.id === value.id}
            onValueChange={(item) => {
              if (item) setSelection(item.id);
            }}
            autoHighlight
          >
            <Combobox.InputGroup className="career-role-picker-field">
              <Combobox.Input
                id={pickerId}
                placeholder="Search role titles"
                render={<Input />}
              />
              <Combobox.Trigger
                render={
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Show all roles"
                  />
                }
              >
                <ChevronDown aria-hidden="true" />
              </Combobox.Trigger>
            </Combobox.InputGroup>
            <Combobox.Portal>
              <Combobox.Positioner
                className="career-role-picker-positioner"
                sideOffset={6}
                align="start"
              >
                <Combobox.Popup className="career-role-picker-popup">
                  <Combobox.Empty className="career-role-picker-empty">
                    No matching roles
                  </Combobox.Empty>
                  <Combobox.List className="career-role-picker-options">
                    {(item: PreviewRole) => (
                      <Combobox.Item
                        key={item.id}
                        value={item}
                        className="career-role-picker-option"
                      >
                        <span>{item.label}</span>
                        <Combobox.ItemIndicator>
                          <Check aria-hidden="true" />
                        </Combobox.ItemIndicator>
                      </Combobox.Item>
                    )}
                  </Combobox.List>
                </Combobox.Popup>
              </Combobox.Positioner>
            </Combobox.Portal>
          </Combobox.Root>
        </div>
        {topRoles.length > 1 && (
          <div className="career-role-shortcuts">
            <span>Top matches</span>
            <ToggleGroup
              aria-label="Top matching roles"
              value={[role.id]}
              onValueChange={([id]) => {
                if (id) setSelection(id);
              }}
            >
              {topRoles.map((item) => (
                <Toggle
                  key={item.id}
                  value={item.id}
                  className="career-role-shortcut"
                >
                  {item.label}
                </Toggle>
              ))}
            </ToggleGroup>
          </div>
        )}
      </div>
      <div className="career-role-radar-summary">
        <div>
          <h4>{role.label}</h4>
          <p>
            {role.pathway} · {postingsLabel(role.postings)} · Similarity{" "}
            {role.similarity.toFixed(2)}
          </p>
        </div>
        {currentRole === role.id ? (
          <span className="career-mygap-current">Current report target</span>
        ) : (
          <Button
            type="button"
            size="lg"
            disabled={saving}
            onClick={() => onUseRole(role.family, role.id)}
          >
            Use as report target
          </Button>
        )}
      </div>
      <div className="career-role-radar-body">
        <RadarPlot values={values} />
        <div className="career-role-radar-detail">
          <p>
            Skills you marked among the role’s most frequently named skills
            across all locations.
          </p>
          <dl className="career-role-radar-counts">
            {counts.map(({ id, label, marked, total }) => (
              <div key={id}>
                <dt>{label}</dt>
                <dd>
                  {total ? `${marked} of ${total}` : "No comparable skills"}
                </dd>
              </div>
            ))}
          </dl>
          {role.sharedSkills.length > 0 && (
            <p>
              <strong>Shared skills</strong> {role.sharedSkills.join(", ")}
              {role.sharedCount > role.sharedSkills.length &&
                ` and ${role.sharedCount - role.sharedSkills.length} more`}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
