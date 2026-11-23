import { useEffect, type ReactNode } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";

export function ActionToast({ message, dismiss }: { message: string; dismiss: () => void }) {
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(dismiss, 6000);
    return () => window.clearTimeout(timer);
  }, [message, dismiss]);
  return <div className="action-toast" role="status" aria-atomic="true">{message}</div>;
}

export function WorkspaceNotice({
  children,
  error = false,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <Alert
      variant={error ? "destructive" : "default"}
      role={error ? "alert" : "status"}
      className="my-4"
    >
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}
export function WorkspaceLoading({ children }: { children: ReactNode }) {
  return (
    <div role="status" className="workspace-loading">
      <span>{children}</span>
      <div className="workspace-loading-panels" aria-hidden="true">
        <div><Skeleton className="h-5 w-2/3" /><Skeleton className="h-40 w-full" /></div>
        <div><Skeleton className="h-5 w-1/2" /><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-3/4" /></div>
      </div>
    </div>
  );
}
export function WorkspaceEmpty({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>{title}</EmptyTitle>
        <EmptyDescription>{children}</EmptyDescription>
      </EmptyHeader>
    </Empty>
  );
}
