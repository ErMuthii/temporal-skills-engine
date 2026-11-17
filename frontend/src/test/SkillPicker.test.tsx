import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import SkillPicker from "../SkillPicker";

const terms = [
  {
    id: "skill:react",
    name: "React",
    aliases: ["ReactJS", "React.js"],
    category: "Web",
  },
  { id: "skill:angular", name: "Angular", aliases: [], category: "Web" },
  {
    id: "skill:angularjs",
    name: "AngularJS",
    aliases: ["Angular.js"],
    category: "Web",
  },
];

test("finds aliases without losing an existing mapping and supports unknown terms", () => {
  const onChange = vi.fn();
  render(
    <SkillPicker terms={terms} value="skill:angular" onChange={onChange} />,
  );
  const search = screen.getByLabelText("Search technologies and aliases");
  const mapping = screen.getByLabelText("Normalized skill");
  fireEvent.change(search, { target: { value: "ReactJS" } });
  expect(
    screen.getByRole("option", { name: "React · Web" }),
  ).toBeInTheDocument();
  expect(mapping).toHaveValue("skill:angular");
  expect(
    screen.queryByRole("option", { name: "AngularJS · Web" }),
  ).not.toBeInTheDocument();
  fireEvent.change(search, { target: { value: "unlisted language" } });
  expect(screen.getByRole("status")).toHaveTextContent(
    "No matching technology",
  );
  expect(mapping).toHaveValue("skill:angular");
  fireEvent.change(mapping, { target: { value: "unmapped" } });
  expect(onChange).toHaveBeenCalledWith("unmapped");
  fireEvent.change(search, { target: { value: "Angular.js" } });
  expect(
    screen.getByRole("option", { name: "AngularJS · Web" }),
  ).toBeInTheDocument();
});
