import { msg, useT } from "./i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, lazy, Suspense, use, useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, Route, Routes } from "react-router";
import { api, session } from "./api";
import { forgetAccount, sendAppearance, syncAppearance } from "./appearance";
import { Guide } from "./Guide";
import { HomePage } from "./HomePage";
import { Inference } from "./Inference";
import { Login } from "./Login";
import { Subflows } from "./Subflows";
import { RunsWatcher } from "./Notifications";
import { Projects } from "./Projects";
import { ServerWatcher, SyncWatcher } from "./Sync";
import { OnServer, SERVER_FLOWS } from "./where";
import { UpdateNotice } from "./Updates";

const Editor = lazy(() => import("./editor/Editor"));

interface Account {
  /** The local edition runs on the user's own computer, so it can use its folders. */
  isLocal: boolean;
  /** A server may only keep and edit workflows. */
  canRun: boolean;
  /** Inference flows can be published here, for other programs to ask. */
  canServe: boolean;
  /** A server without a disk of its own takes no files. */
  canUpload: boolean;
  /** The local edition has one implicit user, so there is nothing to sign out of. */
  signOut: (() => void) | null;
}
const AccountContext = createContext<Account>({ isLocal: false, canRun: false, canServe: false, canUpload: false, signOut: null });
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
  useT(); // every word below is drawn again when the language changes
  const closed = useQuery({ queryKey: ["closed"], queryFn: (): boolean | "updating" => false, initialData: false, staleTime: Infinity });
  const isCloud = health.data?.mode === "cloud";
  const canRun = health.data?.can_run ?? false;
  const canServe = health.data?.can_serve ?? false;
  const canUpload = health.data?.can_upload ?? false;

  const leave = useCallback(() => {
    setSignedIn(false);
    forgetAccount();
    // The next account must not see anything of this one.
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "health" });
  }, [queryClient]);
  useEffect(() => {
    session.onExpired = leave;
  }, [leave]);

  const account = useMemo<Account>(
    () => ({ isLocal: !isCloud, canRun, canServe, canUpload, signOut: isCloud ? () => void sendAppearance().then(api.logout).then(leave) : null }),
    [isCloud, canRun, canServe, canUpload, leave],
  );

  // The look is kept with the account: fetch it at the start and on coming back to this tab.
  const canSync = health.data && (!isCloud || signedIn);
  useEffect(() => {
    if (!canSync) return;
    void syncAppearance();
    const onReturn = () => document.visibilityState === "visible" && void syncAppearance();
    document.addEventListener("visibilitychange", onReturn);
    return () => document.removeEventListener("visibilitychange", onReturn);
  }, [canSync]);

  if (closed.data === "updating") return <p className="notice">{msg.app.aiNoIsBeing}</p>;
  if (closed.data) return <p className="notice">{msg.app.aiNoIsClosed}</p>;
  if (!health.data) {
    return (
      <p className="notice" role="status">
        {health.failureCount > 0 ? msg.app.cantReachAiNo : msg.app.openingAiNo}
      </p>
    );
  }
  if (isCloud && !signedIn) return <Login onSignedIn={() => setSignedIn(true)} />;

  return (
    <AccountContext value={account}>
      <Suspense fallback={<p className="notice">{msg.app.opening}</p>}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/subflows" element={<Subflows />} />
          <Route path="/guide" element={<Guide />} />
          <Route path="/projects/:projectId/:workflowId?" element={<Editor />} />
          <Route path="/subflows/:projectId" element={<Editor />} />
          {canServe && <Route path="/inference" element={<Inference />} />}
          {canServe && <Route path="/inference/:projectId" element={<Editor />} />}
          {!isCloud && <Route path={`${SERVER_FLOWS}/:projectId`} element={<OnServer><Editor /></OnServer>} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
      {isCloud ? <ServerWatcher /> : <SyncWatcher />}
      {canRun && <RunsWatcher />}
      <UpdateNotice />
    </AccountContext>
  );
}
