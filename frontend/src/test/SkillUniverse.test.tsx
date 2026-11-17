import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import SkillUniverse, { type UniverseSkill } from "../SkillUniverse";

afterEach(cleanup);

const skills: UniverseSkill[] = ["Python", "SQL", "AWS"].map((name, index) => ({
  id: name.toLowerCase(),
  name,
  share: 50 - index * 10,
  postings: 20 - index * 4,
  total: 40,
  change: index === 0 ? 1.2 : null,
}));

test("the chart is one tab stop and arrow keys move between bubbles", () => {
  const onSelect = vi.fn();
  render(
    <SkillUniverse
      skills={skills}
      selectedId={null}
      onSelect={onSelect}
      sizeBy="share"
      colorBy="change"
    />,
  );
  const bubbles = screen.getAllByRole("button", { name: /postings/ });
  expect(bubbles).toHaveLength(3);
  expect(bubbles.filter((bubble) => bubble.getAttribute("tabindex") === "0")).toHaveLength(1);

  bubbles[0].focus();
  fireEvent.keyDown(bubbles[0], { key: "ArrowRight" });
  expect(document.activeElement).toBe(bubbles[1]);
  fireEvent.keyDown(bubbles[1], { key: "End" });
  expect(document.activeElement).toBe(bubbles[2]);
  fireEvent.keyDown(bubbles[2], { key: "Home" });
  expect(document.activeElement).toBe(bubbles[0]);
  fireEvent.keyDown(bubbles[0], { key: "Enter" });
  expect(onSelect).toHaveBeenCalledWith("python");
});

test("bubble descriptions use words for change, not signed abbreviations", () => {
  render(
    <SkillUniverse
      skills={skills}
      selectedId={null}
      onSelect={() => undefined}
      sizeBy="share"
      colorBy="change"
    />,
  );
  expect(
    screen.getByRole("button", { name: /Python.*up 1\.2 percentage points versus the previous month/ }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /SQL.*no prior comparison/ })).toBeInTheDocument();
});
