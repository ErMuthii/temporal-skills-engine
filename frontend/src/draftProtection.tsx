import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

type ConfirmReview = (message: string, action?: string) => Promise<boolean>;
const ReviewConfirmContext = createContext<ConfirmReview>(async (message) => window.confirm(message));
export const useReviewConfirmation = () => useContext(ReviewConfirmContext);

const DraftContext = createContext<((dirty: boolean) => void) | null>(null);

export function DraftProvider({
  children,
  onChange,
}: {
  children: ReactNode;
  onChange: (dirty: boolean) => void;
}) {
  const [prompt, setPrompt] = useState<{ message: string; action: string } | null>(null);
  const pending = useRef<((answer: boolean) => void) | null>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => () => pending.current?.(false), []);

  const confirm: ConfirmReview = (message, action = "Discard changes") => {
    if (pending.current) return Promise.resolve(false);
    trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPrompt({ message, action });
    return new Promise((resolve) => { pending.current = resolve; });
  };
  function answer(confirmed: boolean) {
    pending.current?.(confirmed);
    pending.current = null;
    setPrompt(null);
  }
  return (
    <DraftContext.Provider value={onChange}>
      <ReviewConfirmContext.Provider value={confirm}>
        {children}
        <AlertDialog open={Boolean(prompt)} onOpenChange={(open) => { if (!open) answer(false); }}>
          <AlertDialogContent initialFocus={cancel} finalFocus={trigger}>
            <AlertDialogHeader>
              <AlertDialogTitle>{prompt?.action}</AlertDialogTitle>
              <AlertDialogDescription>{prompt?.message}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel ref={cancel}>Cancel</AlertDialogCancel>
              <AlertDialogAction variant="destructive" onClick={() => answer(true)}>
                {prompt?.action}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </ReviewConfirmContext.Provider>
    </DraftContext.Provider>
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
