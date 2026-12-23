import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { useAccount } from "./App";
import { Credentials } from "./Login";
import { Menu, useToast, errorText } from "./ui";

/** Whether this computer is signed in to the server; everything works without it too. */
export function AccountButton() {
  const { isLocal } = useAccount();
  const queryClient = useQueryClient();
  const notify = useToast();
  const [form, setForm] = useState<"in" | "up" | null>(null);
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
      {form && <SignInDialog isNew={form === "up"} onClose={() => setForm(null)} />}
    </>
  );
}

function SignInDialog(props: { isNew: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const ref = useRef<HTMLDialogElement>(null);
  const [isNew, setIsNew] = useState(props.isNew);
  useEffect(() => ref.current?.showModal(), []);
  return (
    <dialog ref={ref} className="dialog sign-in" aria-label={isNew ? "Create an account" : "Sign in"} onClose={props.onClose}>
      <Credentials
        isNew={isNew}
        onChange={setIsNew}
        onSubmit={async (email, password) => {
          queryClient.setQueryData(["account"], await (isNew ? api.accountSignUp : api.accountSignIn)(email, password));
          props.onClose();
        }}
        onCancel={() => ref.current?.close()}
      >
        <h2>{isNew ? "Create an account" : "Sign in"}</h2>
        <p className="hint">Your projects stay on this computer. Nothing is uploaded by signing in.</p>
      </Credentials>
    </dialog>
  );
}
