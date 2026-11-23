import { useAuth } from "@clerk/react";
import { createContext, useCallback, useContext, type ReactNode } from "react";

export type ApiFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

const ApiFetchContext = createContext<ApiFetch>((input, init) =>
  init ? fetch(input, init) : fetch(input),
);

export function AuthenticatedApiProvider({ children }: { children: ReactNode }) {
  const { getToken } = useAuth();
  const authenticatedFetch = useCallback<ApiFetch>(
    async (input, init) => {
      const token = await getToken();
      if (!token) throw new Error("Your session has ended. Sign in again to continue.");
      const headers = new Headers(init?.headers);
      headers.set("Authorization", `Bearer ${token}`);
      return fetch(input, { ...init, headers });
    },
    [getToken],
  );
  return (
    <ApiFetchContext.Provider value={authenticatedFetch}>
      {children}
    </ApiFetchContext.Provider>
  );
}

export function useApiFetch(): ApiFetch {
  return useContext(ApiFetchContext);
}

export class ApiResponseError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

export async function readApi<T>(
  fetcher: ApiFetch,
  url: string,
  init?: RequestInit,
): Promise<T> {
  const response = init ? await fetcher(url, init) : await fetcher(url);
  if (!response.ok) {
    let detail = `Request failed (${response.status}).`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Keep the status-based message for non-JSON errors.
    }
    throw new ApiResponseError(response.status, detail);
  }
  return (await response.json()) as T;
}
