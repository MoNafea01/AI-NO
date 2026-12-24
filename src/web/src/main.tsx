import "@fontsource-variable/alexandria";
import "@fontsource-variable/martian-mono";
import "@fontsource-variable/readex-pro";
import "@fontsource-variable/schibsted-grotesk";
import "@fontsource-variable/spline-sans-mono";
import "@xyflow/react/dist/base.css";
import "./themes.css";
import "./styles.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Analytics } from "@vercel/analytics/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { ApiError } from "./api";
import { App } from "./App";
import { startAppearance } from "./appearance";
import { Toasts } from "./ui";
import { withoutIds } from "./visits";

startAppearance();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      // A refusal will not change by asking again; a lost connection might.
      retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400),
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Toasts>
          <App />
        </Toasts>
      </BrowserRouter>
    </QueryClientProvider>
    {import.meta.env.ON_VERCEL && <Analytics beforeSend={(event) => ({ ...event, url: withoutIds(event.url) })} />}
  </StrictMode>,
);
