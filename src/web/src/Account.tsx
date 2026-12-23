import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type LinkedAccount } from "./api";
import { useAccount } from "./App";
import { type Accounts, Credentials, modeTitle, type SignInMode } from "./Login";
import { Menu, useToast, errorText } from "./ui";

/** Whether this computer is signed in to the server; everything works without it too. */
export function AccountButton() {
  const { isLocal } = useAccount();
  const queryClient = useQueryClient();
  const notify = useToast();
  const [form, setForm] = useState<SignInMode | null>(null);
  const { data } = useQuery({
    queryKey: ["account"],
    queryFn: api.account,
    enabled: isLocal,
    refetchInterval: (q) => (q.state.data?.email ? 60_000 : false),
  });
  // Said once, not at every page.
  const notice = data?.notice;
  useEffect(() => {
    if (notice && queryClient.getQueryData(["account-notice"]) !== notice) {
      queryClient.setQueryData(["account-notice"], notice);
      notify(notice, { tone: "bad" });
    }
  }, [notice, notify, queryClient]);
  if (!data) return null;

  async function signOut() {
    try {
      queryClient.setQueryData(["account"], await api.accountSignOut());
      void queryClient.invalidateQueries({ queryKey: ["sync"] });
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  const { email, online } = data;
  const status = !email ? "Guest" : online ? email : `${email} (offline)`;
  return (
    <>
      <Menu
        label={`Account: ${status}`}
        text={
          <span className={`account ${email ? (online ? "online" : "offline") : ""}`} title={status}>
            <span dir="auto">{email ?? "Guest"}</span>
            {email && !online && <small>Offline</small>}
          </span>
        }
        items={
          email
            ? [{ label: "Sign out", run: () => void signOut() }]
            : [
                { label: "Sign in…", run: () => setForm("in") },
                { label: "Create an account…", run: () => setForm("up") },
              ]
        }
      />
      {form && <SignInDialog first={form} onClose={() => setForm(null)} />}
    </>
  );
}

function SignInDialog(props: { first: SignInMode; onClose: () => void }) {
  const queryClient = useQueryClient();
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState(props.first);
  useEffect(() => ref.current?.showModal(), []);
  const accounts = useMemo<Accounts>(() => {
    const keep = (account: LinkedAccount) => {
      queryClient.setQueryData(["account"], account);
      void queryClient.invalidateQueries({ queryKey: ["sync"] });
    };
    return {
      signIn: (...values) => api.accountSignIn(...values).then(keep),
      signUp: (...values) => api.accountSignUp(...values).then(keep),
      question: api.accountQuestion,
      reset: (...values) => api.accountReset(...values).then(keep),
    };
  }, [queryClient]);
  return (
    <dialog ref={ref} className="dialog sign-in" aria-label={modeTitle[mode]} onClose={props.onClose}>
      <Credentials
        mode={mode}
        onMode={setMode}
        accounts={accounts}
        onDone={props.onClose}
        onCancel={() => ref.current?.close()}
      >
        <h2>{modeTitle[mode]}</h2>
        {mode !== "forgot" && (
          <p className="hint">Nothing is uploaded by signing in: you choose which projects to sync. Those that are on the server already come to this computer.</p>
        )}
      </Credentials>
    </dialog>
  );
}
