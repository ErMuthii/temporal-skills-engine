import { createContext, useContext, useEffect, type ReactNode } from "react";

const DraftContext = createContext<((dirty: boolean) => void) | null>(null);

export function DraftProvider({
  children,
  onChange,
}: {
  children: ReactNode;
  onChange: (dirty: boolean) => void;
}) {
  return (
    <DraftContext.Provider value={onChange}>{children}</DraftContext.Provider>
  );
}

// Standalone workspace tests can run without a router or a dashboard shell.
export function useDraftProtection(dirty: boolean) {
  const report = useContext(DraftContext);
  useEffect(() => {
    report?.(dirty);
    return () => report?.(false);
  }, [report, dirty]);
}
