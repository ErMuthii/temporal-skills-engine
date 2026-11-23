import type { ReactElement } from "react";
import { apiBaseUrl } from "./apiBaseUrl";
import { WorkspaceLoading } from "./components/WorkspaceFeedback";
import {
  createBrowserRouter,
  createMemoryRouter,
  Link,
  Navigate,
  RouterProvider,
  useLocation,
  type RouteObject,
} from "react-router-dom";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Button } from "@/components/ui/button";
import {
  AdminGate,
  CareerDashboard,
  CareerLayout,
  LoadingPage,
  SignedInGate,
  SignInScreen,
} from "./CareerApp";

function MissingPage({
  returnLabel = "Return home",
}: {
  returnLabel?: string;
}) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>
          <h1>Page not found</h1>
        </EmptyTitle>
        <EmptyDescription>
          This address does not match a page in Temporal Skills.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button render={<Link to="/" />} nativeButton={false} role="link">
          {returnLabel}
        </Button>
      </EmptyContent>
    </Empty>
  );
}
// The router resolves matched layout and page imports in parallel on deep links.
function lazyPage<T>(
  load: () => Promise<{ default: T }>,
  render: (Page: T) => ReactElement,
) {
  return async () => ({ element: render((await load()).default) });
}

function adminWorkbench(basePath: "/" | "/admin"): RouteObject {
  const queueRoutes = (["development", "training"] as const).flatMap((path) => {
    const queue = path === "development" ? "development" : "train_pool";
    return [
      {
        path: path + "/emails",
        lazy: lazyPage(
          () => import("./ReviewWorkspace"),
          (Page) => <Page key={basePath === "/" ? path : undefined} apiBaseUrl={apiBaseUrl} queue={queue} />,
        ),
      },
      {
        path: path + "/skills",
        lazy: lazyPage(
          () => import("./SkillWorkspace"),
          (Page) => <Page key={basePath === "/" ? path : undefined} apiBaseUrl={apiBaseUrl} queue={queue} />,
        ),
      },
    ];
  });
  return {
    hydrateFallbackElement: (
      <WorkspaceLoading>Loading workbench…</WorkspaceLoading>
    ),
    lazy: lazyPage(
      () => import("./DashboardLayout"),
      (Page) => <Page basePath={basePath} />,
    ),
    children: [
      {
        index: true,
        lazy: lazyPage(
          () => import("./Overview"),
          (Page) => <Page basePath={basePath} />,
        ),
      },
      ...queueRoutes,
      {
        path: "extraction",
        lazy: lazyPage(
          () => import("./ExtractionWorkspace"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} />,
        ),
      },
      {
        path: "global/eligibility",
        lazy: lazyPage(
          () => import("./EligibilityWorkspace"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} />,
        ),
      },
      {
        path: "global/vocabulary",
        lazy: lazyPage(
          () => import("./VocabularyReview"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} />,
        ),
      },
      {
        path: "global/vocabulary-audit",
        lazy: lazyPage(
          () => import("./VocabularyAudit"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} />,
        ),
      },
      {
        path: "global/development-skills",
        lazy: lazyPage(
          () => import("./TestSkillReview"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} mode="development" />,
        ),
      },
      {
        path: "global/test-skills",
        lazy: lazyPage(
          () => import("./TestSkillReview"),
          (Page) => <Page apiBaseUrl={apiBaseUrl} />,
        ),
      },
      {
        path: "*",
        element: (
          <MissingPage
            returnLabel={
              basePath === "/" ? "Return to overview" : "Return home"
            }
          />
        ),
      },
    ],
  };
}
const routes = [{ path: "/", ...adminWorkbench("/") }];

// Old links keep their skill, period and filters.
function RedirectToSkills() {
  const { search } = useLocation();
  return <Navigate to={{ pathname: "/skills", search }} replace />;
}

const applicationRoutes = [
  { path: "/sign-in/*", element: <SignInScreen mode="sign-in" /> },
  { path: "/sign-up/*", element: <SignInScreen mode="sign-up" /> },
  {
    element: <SignedInGate />,
    hydrateFallbackElement: (
      <LoadingPage standalone label="Loading workspace" />
    ),
    children: [
      {
        path: "/",
        element: <CareerLayout />,
        children: [
          { index: true, element: <CareerDashboard page="explore" /> },
          { path: "skills", element: <CareerDashboard page="skills" /> },
          // Skill landscape and Trends & evidence became one Skills page.
          { path: "landscape", element: <RedirectToSkills /> },
          { path: "trends", element: <RedirectToSkills /> },
          { path: "my-skills", element: <CareerDashboard page="my-skills" /> },
          {
            path: "gap",
            lazy: lazyPage(
              () => import("./CareerGap"),
              (Page) => <Page />,
            ),
          },
          // The one-month report became part of the gap report.
          { path: "report", element: <Navigate to="/gap" replace /> },
          {
            path: "curriculum",
            element: <AdminGate />,
            children: [
              {
                index: true,
                lazy: lazyPage(
                  () => import("./CurriculumGap"),
                  (Page) => <Page />,
                ),
              },
            ],
          },
        ],
      },
      {
        path: "/admin",
        element: <AdminGate />,
        children: [adminWorkbench("/admin")],
      },
    ],
  },
  { path: "*", element: <MissingPage /> },
];

export function createDashboardRouter(initialEntries?: string[]) {
  return initialEntries
    ? createMemoryRouter(routes, { initialEntries })
    : createBrowserRouter(routes);
}
let browserRouter: ReturnType<typeof createDashboardRouter> | undefined;
export default function App({
  router,
}: {
  router?: ReturnType<typeof createDashboardRouter>;
}) {
  browserRouter = router
    ? browserRouter
    : (browserRouter ?? createBrowserRouter(applicationRoutes));
  return <RouterProvider router={router ?? browserRouter!} />;
}
