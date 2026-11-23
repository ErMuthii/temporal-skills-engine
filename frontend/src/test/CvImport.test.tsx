import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import CvImport, { MAX_CV_BYTES, type CvProposal } from "../CvImport";

afterEach(cleanup);

const proposal: CvProposal = {
  batch_id: "batch-1",
  taxonomy_version: "local-skills/v5-test",
  sections_found: ["interests", "skills"],
  method: "Exact names and listed aliases from the batch vocabulary",
  detections: [
    {
      skill_id: "docker",
      name: "Docker",
      kind: "tool",
      sections: ["skills"],
      mention_count: 2,
      already_known: false,
      suggested: true,
      mentions: [
        {
          surface: "Docker",
          section: "skills",
          excerpt: "Python, Docker and Git",
        },
      ],
    },
    {
      skill_id: "python",
      name: "Python",
      kind: "language",
      sections: ["skills"],
      mention_count: 1,
      already_known: true,
      suggested: true,
      mentions: [
        {
          surface: "Python",
          section: "skills",
          excerpt: "Python, Docker and Git",
        },
      ],
    },
    {
      skill_id: "rust",
      name: "Rust",
      kind: "language",
      sections: ["interests"],
      mention_count: 1,
      already_known: false,
      suggested: false,
      mentions: [
        { surface: "Rust", section: "interests", excerpt: "learning Rust" },
      ],
    },
    {
      skill_id: "git",
      name: "Git",
      kind: "tool",
      sections: ["experience", "skills"],
      mention_count: 1,
      already_known: false,
      suggested: true,
      mentions: [
        {
          surface: "Git",
          section: "skills",
          excerpt: "Python, Docker and Git",
        },
      ],
    },
  ],
};

function ok(body: unknown) {
  return { ok: true, status: 200, json: async () => body } as Response;
}

function setup(
  fetcher = vi.fn(async () => ok(proposal)),
  onAddSkills = vi.fn(async () => true),
) {
  const view = render(
    <MemoryRouter>
      <CvImport
        apiFetch={fetcher}
        batchId="batch-1"
        saving={false}
        onAddSkills={onAddSkills}
      />
    </MemoryRouter>,
  );
  const input =
    view.container.querySelector<HTMLInputElement>("#career-cv-file")!;
  const upload = (file: File) =>
    fireEvent.change(input, { target: { files: [file] } });
  return { fetcher, onAddSkills, upload };
}

const cv = () =>
  new File(["Skills\nPython, Docker and Git"], "jane-cv.pdf", {
    type: "application/pdf",
  });

test("a CV's skills are proposed, interests start unticked and only ticked ones are added", async () => {
  const { fetcher, onAddSkills, upload } = setup();
  upload(cv());
  expect(
    await screen.findByRole("heading", { name: "4 skills named in your CV" }),
  ).toBeInTheDocument();
  const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toContain("/market/batches/batch-1/cv-skills");
  expect(init.method).toBe("POST");
  expect(init.body).toBeInstanceOf(File);

  expect(screen.getByRole("checkbox", { name: /Docker/ })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: /Git/ })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: /Rust/ })).not.toBeChecked();
  expect(
    screen.getByText(/Select any additional skills you can use today/),
  ).toBeInTheDocument();
  // Already-known skills are not offered again.
  expect(screen.queryByRole("checkbox", { name: /Python/ })).toBeNull();
  expect(
    screen.getByText("Already in your skills: Python."),
  ).toBeInTheDocument();
  expect(
    screen.getByText("Found under Experience, Skills"),
  ).toBeInTheDocument();
  const row = screen.getByRole("checkbox", { name: /Docker/ }).closest("li")!;
  expect(
    within(row).getByText("Docker", { selector: "mark" }),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByRole("checkbox", { name: /Git/ }));
  fireEvent.click(
    screen.getByRole("button", { name: "Add 1 skill to my profile" }),
  );
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Added 1 skill to your profile.",
  );
  expect(onAddSkills).toHaveBeenCalledWith(["docker"]);
  expect(
    screen.getByRole("link", { name: "Review them on My skills" }),
  ).toHaveAttribute("href", "/my-skills");
});

test("the CV review fits within the profile's remaining capacity", async () => {
  const { upload, onAddSkills } = setup(
    vi.fn(async () => ok({ ...proposal, selection_limit: 1 })),
  );
  upload(cv());
  const docker = await screen.findByRole("checkbox", { name: /Docker/ });
  const git = screen.getByRole("checkbox", { name: /Git/ });
  expect(docker).toBeChecked();
  expect(git).toBeDisabled();
  fireEvent.click(docker);
  expect(git).toBeEnabled();
  fireEvent.click(git);
  fireEvent.click(screen.getByRole("button", { name: "Add 1 skill to my profile" }));
  expect(onAddSkills).toHaveBeenCalledWith(["git"]);
});

test("an oversized file is refused before anything is sent", async () => {
  const { fetcher, upload } = setup();
  const big = new File(["x"], "huge.pdf");
  Object.defineProperty(big, "size", { value: MAX_CV_BYTES + 1 });
  upload(big);
  expect(await screen.findByText(/limited to 5 MB/)).toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
});

test("the API's reason is shown when a CV cannot be read", async () => {
  const fetcher = vi.fn(
    async () =>
      ({
        ok: false,
        status: 415,
        json: async () => ({ detail: "This PDF has no selectable text" }),
      }) as Response,
  );
  const { upload } = setup(fetcher);
  upload(cv());
  expect(
    await screen.findByText("This PDF has no selectable text"),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Choose a CV" })).toBeEnabled();
});

test("a failed save keeps the proposals so nothing has to be ticked again", async () => {
  const { upload } = setup(
    undefined,
    vi.fn(async () => false),
  );
  upload(cv());
  fireEvent.click(
    await screen.findByRole("button", { name: "Add 2 skills to my profile" }),
  );
  expect(await screen.findByRole("checkbox", { name: /Docker/ })).toBeChecked();
  expect(screen.queryByRole("status")).toBeNull();
});

test("a CV with no tracked skills says so and points to adding skills by hand", async () => {
  const { upload } = setup(
    vi.fn(async () => ok({ ...proposal, detections: [] })),
  );
  upload(cv());
  expect(
    await screen.findByRole("heading", {
      name: "No tracked skills were named in this CV",
    }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "My skills" })).toHaveAttribute(
    "href",
    "/my-skills",
  );
  expect(screen.queryByRole("button", { name: /Add/ })).toBeNull();
});

test("model-found skills are marked and untracked names are listed but cannot be added", async () => {
  const withModel = {
    ...proposal,
    detections: [
      ...proposal.detections,
      {
        skill_id: "terraform",
        name: "Terraform",
        kind: "tool",
        sections: ["projects"],
        mention_count: 1,
        already_known: false,
        suggested: true,
        found_by: ["model"],
        mentions: [{ surface: "Terraforms", section: "projects", excerpt: "wrote Terraforms" }],
      },
    ],
    untracked: [
      { name: "Dagster", section: "experience", score: 0.98, excerpt: "ran Dagster jobs" },
    ],
    model: { state: "ready", elapsed_ms: 420 },
  };
  const { upload } = setup(vi.fn(async () => ok(withModel)));
  upload(cv());
  await screen.findByText("Terraform");
  const terraform = screen.getByText("Terraform").closest("li")!;
  expect(terraform).toHaveTextContent("Found by the skill model");
  const untracked = screen.getByRole("note");
  expect(untracked).toHaveTextContent("Skills without a profile match");
  expect(untracked).toHaveTextContent("Dagster · found under Experience");
  expect(within(untracked).queryByRole("checkbox")).not.toBeInTheDocument();
});

test("the page says when the skill model was unavailable", async () => {
  const { upload } = setup(
    vi.fn(async () => ok({ ...proposal, model: { state: "timeout", elapsed_ms: null } })),
  );
  upload(cv());
  expect(
    await screen.findByText(/Only exact names were matched this time, because the skill model took too long/),
  ).toBeInTheDocument();
});
