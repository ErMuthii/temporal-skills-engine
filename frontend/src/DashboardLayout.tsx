import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/react";
import {
  Link,
  Outlet,
  useBeforeUnload,
  useBlocker,
  useLocation,
} from "react-router-dom";
import {
  Activity,
  ArrowRight,
  ChevronDown,
  ClipboardCheck,
  Database,
  FlaskConical,
  LayoutDashboard,
  LockKeyhole,
  Mail,
  ShieldCheck,
  BriefcaseBusiness,
  Tags,
  X,
} from "lucide-react";
import { DraftProvider } from "./draftProtection";
import TemporalMark from "./components/TemporalMark";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { Separator } from "@/components/ui/separator";
import { TooltipProvider } from "@/components/ui/tooltip";
import { apiBaseUrl } from "./apiBaseUrl";
import { useApiFetch } from "./authApi";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";

export const navigation = [
  {
    title: "Global corpus",
    icon: BriefcaseBusiness,
    items: [
      { title: "Role eligibility", path: "/global/eligibility", icon: BriefcaseBusiness },
      { title: "Skill candidates", path: "/global/vocabulary", icon: Tags },
      { title: "Vocabulary audit", path: "/global/vocabulary-audit", icon: ClipboardCheck },
      { title: "Skill development review", path: "/global/development-skills", icon: Tags },
      { title: "Blind skill test", path: "/global/test-skills", icon: FlaskConical },
    ],
  },
  {
    title: "Development data",
    icon: Database,
    items: [
      { title: "Email boundaries", path: "/development/emails", icon: Mail },
      { title: "Technical skills", path: "/development/skills", icon: Tags },
    ],
  },
  {
    title: "Training data",
    icon: FlaskConical,
    items: [
      { title: "Email boundaries", path: "/training/emails", icon: Mail },
      { title: "Technical skills", path: "/training/skills", icon: Tags },
    ],
  },
  {
    title: "Extraction",
    icon: Activity,
    items: [
      { title: "Run & inspect results", path: "/extraction", icon: Activity },
    ],
  },
];

type Health = {
  state: "checking" | "connected" | "unavailable";
  environment?: string;
};
function Connection({ health }: { health: Health }) {
  return (
    <span className="connection-state" data-state={health.state} role="status">
      <Activity aria-hidden="true" />
      {health.state === "checking"
        ? "Checking API…"
        : health.state === "connected"
          ? `API connected · ${health.environment}`
          : "API unavailable"}
    </span>
  );
}

function DashboardSidebar({ health, basePath }: { health: Health; basePath: string }) {
  const { pathname } = useLocation();
  const adminPath = (path: string) => `${basePath === "/" ? "" : basePath}${path}`;
  const { isMobile, setOpenMobile } = useSidebar();
  const closeMobile = () => {
    if (isMobile) setOpenMobile(false);
  };
  return (
    <Sidebar collapsible="offcanvas">
      <SidebarHeader>
        <div className="brand">
          <TemporalMark className="brand-symbol" />
          <div>
            <strong>
              Temporal Skills
              <br />
              Engine
            </strong>
            <small>Development workbench</small>
          </div>
          {isMobile && (
            <Button
              variant="ghost"
              size="icon"
              aria-label="Close navigation"
              onClick={() => setOpenMobile(false)}
            >
              <X />
            </Button>
          )}
        </div>
      </SidebarHeader>
      <SidebarContent>
        <nav aria-label="Development dashboard navigation">
          <SidebarGroup>
            <SidebarMenu>
              <SidebarMenuItem>
                <SidebarMenuButton
                  render={<Link to={basePath} onClick={closeMobile} />}
                  isActive={pathname === basePath}
                  aria-current={pathname === basePath ? "page" : undefined}
                >
                  <LayoutDashboard />
                  <span>Overview</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarGroup>
          {navigation.map((group) => (
            <SidebarGroup key={group.title}>
              <SidebarMenu>
                <SidebarMenuItem>
                  <Collapsible defaultOpen className="group/navigation-section">
                    <CollapsibleTrigger render={<SidebarMenuButton />}>
                      <group.icon />
                      <span>{group.title}</span>
                      <ChevronDown className="ml-auto transition-transform group-data-open/navigation-section:rotate-180" />
                    </CollapsibleTrigger>
                    <CollapsibleContent>
                      <SidebarMenuSub>
                        {group.items.map((item) => (
                          <SidebarMenuSubItem key={item.path}>
                            <SidebarMenuSubButton
                              render={
                                <Link to={adminPath(item.path)} onClick={closeMobile} />
                              }
                              isActive={pathname === adminPath(item.path)}
                              aria-current={
                                pathname === adminPath(item.path) ? "page" : undefined
                              }
                            >
                              <span>{item.title}</span>
                            </SidebarMenuSubButton>
                          </SidebarMenuSubItem>
                        ))}
                      </SidebarMenuSub>
                    </CollapsibleContent>
                  </Collapsible>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroup>
          ))}
        </nav>
      </SidebarContent>
      <SidebarFooter>
        <Separator />
        {basePath !== "/" && (
          <div className="admin-return">
            <Link to="/" onClick={closeMobile}>Skill trends <ArrowRight aria-hidden="true" /></Link>
            <div><span>Account</span><UserButton /></div>
          </div>
        )}
        <div className="sidebar-note">
          <p>
            <LockKeyhole aria-hidden="true" />
            Private, local workspace
          </p>
          <p>
            <ShieldCheck aria-hidden="true" />
            Holdout protected
          </p>
          <Connection health={health} />
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}

export default function DashboardLayout({ basePath = "/" }: { basePath?: string }) {
  const apiFetch = useApiFetch();
  const [health, setHealth] = useState<Health>({ state: "checking" });
  const [dirty, setDirty] = useState(false);
  const reportDirty = useCallback((value: boolean) => setDirty(value), []);
  const location = useLocation();
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useBeforeUnload(
    useCallback(
      (event) => {
        if (dirty) {
          event.preventDefault();
          event.returnValue = "";
        }
      },
      [dirty],
    ),
  );

  useEffect(() => {
    const controller = new AbortController();
    void apiFetch(`${apiBaseUrl}/health`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("API unavailable");
        const payload = await response.json();
        if (!controller.signal.aborted)
          setHealth({
            state: "connected",
            environment: payload.environment ?? "local",
          });
      })
      .catch(() => {
        if (!controller.signal.aborted) setHealth({ state: "unavailable" });
      });
    return () => controller.abort();
  }, [apiFetch]);
  useEffect(() => {
    const path = basePath === "/" ? location.pathname : location.pathname.slice(basePath.length) || "/";
    document.title = `${path === "/" ? "Overview" : (navigation.flatMap((g) => g.items).find((i) => i.path === path)?.title ?? "Page not found")} · Temporal Skills Engine`;
  }, [basePath, location.pathname]);

  const group = navigation.find((entry) =>
    entry.items.some((item) => `${basePath === "/" ? "" : basePath}${item.path}` === location.pathname),
  );
  const item = group?.items.find((entry) => `${basePath === "/" ? "" : basePath}${entry.path}` === location.pathname);
  return (
    <TooltipProvider>
      <SidebarProvider>
        <a className="skip-link" href="#workspace-content">
          Skip to workspace
        </a>
        <DashboardSidebar health={health} basePath={basePath} />
        <SidebarInset className="min-w-0">
          <header className="dashboard-header">
            <SidebarTrigger />
            <Separator orientation="vertical" className="h-5" />
            <Breadcrumb>
              <BreadcrumbList>
                {group ? (
                  <>
                    <BreadcrumbItem>
                      <BreadcrumbLink render={<Link to={basePath} />}>
                        Overview
                      </BreadcrumbLink>
                    </BreadcrumbItem>
                    <BreadcrumbSeparator />
                    <BreadcrumbItem>{group.title}</BreadcrumbItem>
                    <BreadcrumbSeparator />
                    <BreadcrumbItem>
                      <BreadcrumbPage>{item?.title}</BreadcrumbPage>
                    </BreadcrumbItem>
                  </>
                ) : (
                  <BreadcrumbItem>
                    <BreadcrumbPage>
                      {location.pathname === basePath
                        ? "Overview"
                        : "Page not found"}
                    </BreadcrumbPage>
                  </BreadcrumbItem>
                )}
              </BreadcrumbList>
            </Breadcrumb>
            {dirty ? (
              <Badge variant="outline">Unsaved changes</Badge>
            ) : (
              <Connection health={health} />
            )}
          </header>
          <div
            className="dashboard-content"
            id="workspace-content"
            tabIndex={-1}
          >
            <DraftProvider key={location.pathname} onChange={reportDirty}>
              <Outlet />
            </DraftProvider>
          </div>
        </SidebarInset>
        <AlertDialog
          open={blocker.state === "blocked"}
          onOpenChange={(open) => {
            if (!open && blocker.state === "blocked") blocker.reset();
          }}
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Leave unsaved annotations?</AlertDialogTitle>
              <AlertDialogDescription>
                Your changes on this page have not been saved. Stay here to
                finish, or discard this draft and continue.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep editing</AlertDialogCancel>
              <AlertDialogAction
                variant="destructive"
                onClick={() => {
                  if (blocker.state === "blocked") blocker.proceed();
                }}
              >
                Discard draft & leave
                <ArrowRight data-icon="inline-end" />
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </SidebarProvider>
    </TooltipProvider>
  );
}
