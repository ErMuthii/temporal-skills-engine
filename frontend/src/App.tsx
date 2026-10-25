import CareerGap from "./CareerGap";
import {
  createBrowserRouter,
  createMemoryRouter,
  Link,
  Navigate,
  RouterProvider,
  useLocation,
} from "react-router-dom";
import DashboardLayout, { apiBaseUrl } from "./DashboardLayout";
import Overview from "./Overview";
import ReviewWorkspace from "./ReviewWorkspace";
import SkillWorkspace from "./SkillWorkspace";
import ExtractionWorkspace from "./ExtractionWorkspace";
import EligibilityWorkspace from "./EligibilityWorkspace";
import VocabularyReview from "./VocabularyReview";
import VocabularyAudit from "./VocabularyAudit";
import TestSkillReview from "./TestSkillReview";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Button } from "@/components/ui/button";
import CurriculumGap from "./CurriculumGap";
import {
  AdminGate,
  CareerDashboard,
  CareerLayout,
  SignedInGate,
  SignInScreen,
} from "./CareerApp";

function MissingPage({ returnLabel = "Return home" }: { returnLabel?: string }) {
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
      { path: "global/eligibility", element: <EligibilityWorkspace apiBaseUrl={apiBaseUrl} /> },
      { path: "global/vocabulary", element: <VocabularyReview apiBaseUrl={apiBaseUrl} /> },
      { path: "global/vocabulary-audit", element: <VocabularyAudit apiBaseUrl={apiBaseUrl} /> },
      { path: "global/development-skills", element: <TestSkillReview apiBaseUrl={apiBaseUrl} mode="development" /> },
      { path: "global/test-skills", element: <TestSkillReview apiBaseUrl={apiBaseUrl} /> },
      { path: "*", element: <MissingPage returnLabel="Return to overview" /> },
    ],
  },
];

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
          { path: "gap", element: <CareerGap /> },
          // The one-month report became part of the gap report.
          { path: "report", element: <Navigate to="/gap" replace /> },
          {
            path: "curriculum",
            element: <AdminGate />,
            children: [{ index: true, element: <CurriculumGap /> }],
          },
        ],
      },
      {
        path: "/admin",
        element: <AdminGate />,
        children: [
          {
            element: <DashboardLayout basePath="/admin" />,
            children: [
              { index: true, element: <Overview basePath="/admin" /> },
              { path: "development/emails", element: <ReviewWorkspace apiBaseUrl={apiBaseUrl} queue="development" /> },
              { path: "development/skills", element: <SkillWorkspace apiBaseUrl={apiBaseUrl} queue="development" /> },
              { path: "training/emails", element: <ReviewWorkspace apiBaseUrl={apiBaseUrl} queue="train_pool" /> },
              { path: "training/skills", element: <SkillWorkspace apiBaseUrl={apiBaseUrl} queue="train_pool" /> },
              { path: "extraction", element: <ExtractionWorkspace apiBaseUrl={apiBaseUrl} /> },
              { path: "global/eligibility", element: <EligibilityWorkspace apiBaseUrl={apiBaseUrl} /> },
              { path: "global/vocabulary", element: <VocabularyReview apiBaseUrl={apiBaseUrl} /> },
              { path: "global/vocabulary-audit", element: <VocabularyAudit apiBaseUrl={apiBaseUrl} /> },
              { path: "global/development-skills", element: <TestSkillReview apiBaseUrl={apiBaseUrl} mode="development" /> },
              { path: "global/test-skills", element: <TestSkillReview apiBaseUrl={apiBaseUrl} /> },
              { path: "*", element: <MissingPage /> },
            ],
          },
        ],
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
