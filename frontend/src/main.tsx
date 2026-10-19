import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ClerkProvider } from "@clerk/react";
import { shadcn } from "@clerk/ui/themes";

import App from "./App.tsx";
import { AuthenticatedApiProvider } from "./authApi";
import "./index.css";

const root = document.getElementById("root");
document.documentElement.classList.add("dark");

if (!root) {
  throw new Error("Root element was not found");
}

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;
createRoot(root).render(
  <StrictMode>
    {publishableKey ? (
      <ClerkProvider
        publishableKey={publishableKey}
        signInUrl="/sign-in"
        signUpUrl="/sign-up"
        signInFallbackRedirectUrl="/"
        signUpFallbackRedirectUrl="/"
        appearance={{ theme: shadcn }}
      >
        <AuthenticatedApiProvider>
          <App />
        </AuthenticatedApiProvider>
      </ClerkProvider>
    ) : (
      <main className="configuration-screen" role="alert">
        <h1>Authentication setup needed</h1>
        <p>
          Add your Clerk publishable key as VITE_CLERK_PUBLISHABLE_KEY in the
          project&apos;s ignored .env file, then restart the frontend.
        </p>
      </main>
    )}
  </StrictMode>,
);
