import {
  createBrowserRouter,
  createMemoryRouter,
  Link,
  RouterProvider,
} from "react-router-dom";
import DashboardLayout, { apiBaseUrl } from "./DashboardLayout";
import Overview from "./Overview";
import ReviewWorkspace from "./ReviewWorkspace";
import SkillWorkspace from "./SkillWorkspace";
import ExtractionWorkspace from "./ExtractionWorkspace";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Button } from "@/components/ui/button";

function MissingPage() {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>
          <h1>Page not found</h1>
        </EmptyTitle>
        <EmptyDescription>
          Choose a workspace from the sidebar or return to the overview.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button render={<Link to="/" />} nativeButton={false} role="link">
          Return to overview
        </Button>
      </EmptyContent>
    </Empty>
  );
}
const routes = [
  {
    path: "/",
    element: <DashboardLayout />,
    children: [
      { index: true, element: <Overview /> },
      {
        path: "development/emails",
        element: (
          <ReviewWorkspace
            key="development"
            apiBaseUrl={apiBaseUrl}
            queue="development"
          />
        ),
      },
      {
        path: "development/skills",
        element: (
          <SkillWorkspace
            key="development"
            apiBaseUrl={apiBaseUrl}
            queue="development"
          />
        ),
      },
      {
        path: "training/emails",
        element: (
          <ReviewWorkspace
            key="training"
            apiBaseUrl={apiBaseUrl}
            queue="train_pool"
          />
        ),
      },
      {
        path: "training/skills",
        element: (
          <SkillWorkspace
            key="training"
            apiBaseUrl={apiBaseUrl}
            queue="train_pool"
          />
        ),
      },
      {
        path: "extraction",
        element: <ExtractionWorkspace apiBaseUrl={apiBaseUrl} />,
      },
      { path: "*", element: <MissingPage /> },
    ],
  },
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
    : (browserRouter ?? createDashboardRouter());
  return <RouterProvider router={router ?? browserRouter!} />;
}
