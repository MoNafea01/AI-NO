import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, lazy, Suspense, use, useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, Route, Routes } from "react-router";
import { api, session } from "./api";
import { Login } from "./Login";
import { Projects } from "./Projects";

const Editor = lazy(() => import("./editor/Editor"));

interface Account {
  /** The local edition has one implicit user, so there is nothing to sign out of. */
  signOut: (() => void) | null;
}
const AccountContext = createContext<Account>({ signOut: null });
export const useAccount = () => use(AccountContext);

export function App() {
  const queryClient = useQueryClient();
  const [signedIn, setSignedIn] = useState(() => session.get() !== null);
  const health = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    retry: true,
    retryDelay: 1500,
    staleTime: Infinity,
  });
  const isCloud = health.data?.mode === "cloud";

  const leave = useCallback(() => {
    setSignedIn(false);
    // The next account must not see anything of this one.
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "health" });
  }, [queryClient]);
  useEffect(() => {
    session.onExpired = leave;
  }, [leave]);

  const account = useMemo<Account>(
    () => ({ signOut: isCloud ? () => void api.logout().then(leave) : null }),
    [isCloud, leave],
  );

  if (!health.data) {
    return (
      <p className="notice" role="status">
        {health.failureCount ? "Can't reach AI-NO. Trying again…" : "Starting…"}
      </p>
    );
  }
  if (isCloud && !signedIn) return <Login onSignedIn={() => setSignedIn(true)} />;

  return (
    <AccountContext value={account}>
      <Suspense fallback={<p className="notice">Opening…</p>}>
        <Routes>
          <Route path="/" element={<Projects />} />
          <Route path="/projects/:projectId/:workflowId?" element={<Editor />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </AccountContext>
  );
}
