import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Me } from "./api";
import { useAccount } from "./App";
import { Icon } from "./icons";
import { type Accounts, Credentials, modeTitle, NameFields, nameIn, type SignInMode } from "./Login";
import { useWorkOffline } from "./Profile";
import { SettingsDialog } from "./Settings";
import { useSync } from "./Sync";
import { lightOf } from "./syncLight";
import { errorText, FormDialog, Menu, type MenuItem, useToast } from "./ui";

/** Who is signed in, whether their projects are on the server, and what can be done about it. */
export function AccountMenu() {
  const { isLocal, signOut } = useAccount();
  const queryClient = useQueryClient();
  const notify = useToast();
  const [open, setOpen] = useState<SignInMode | "settings" | null>(null);
  const { data } = useQuery({
    queryKey: ["account"],
    queryFn: isLocal ? api.account : api.me,
    refetchInterval: (q) => (isLocal && q.state.data?.email ? 60_000 : false),
  });
  const sync = useSync();
  const workOffline = useWorkOffline();
  // Said once, not at every page.
  const notice = data?.notice;
  useEffect(() => {
    if (notice && queryClient.getQueryData(["account-notice"]) !== notice) {
      queryClient.setQueryData(["account-notice"], notice);
      notify(notice, { tone: "bad" });
    }
  }, [notice, notify, queryClient]);
  // Accounts from before have no name. Whoever closes the question gets it again at the next start.
  const [askedFor, setAskedFor] = useState<string | null>(() => queryClient.getQueryData<string>(["name-asked"]) ?? null);
  const unnamed = data?.email && !data.first_name && data.online !== false && !data.offline && askedFor !== data.email ? data.email : null;

  async function leave() {
    try {
      queryClient.setQueryData(["account"], await api.accountSignOut());
      void queryClient.invalidateQueries({ queryKey: ["sync"] });
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  function closeName() {
    queryClient.setQueryData(["name-asked"], unnamed);
    setAskedFor(unnamed);
  }

  const email = data?.email;
  const shown = data?.first_name || email || (isLocal ? "Guest" : "Account");
  const full = [data?.first_name, data?.last_name].filter(Boolean).join(" ");
  const light = isLocal && data && (email || data.offline) ? lightOf(data.online, sync, data.offline) : null;
  const settings: MenuItem = { label: "Settings", icon: "settings", run: () => setOpen("settings") };
  const offline = !!data?.offline;
  const connection: MenuItem = {
    label: offline ? "Go online" : "Work offline",
    icon: offline ? "online" : "offline",
    run: () => void workOffline(!offline).catch((e) => notify(errorText(e), { tone: "bad" })),
  };
  const items: MenuItem[] = email
    ? [
        settings,
        ...(isLocal ? [connection] : []),
        { label: "Sign out", icon: "signOut", run: () => (signOut ? signOut() : void leave()) },
      ]
    : isLocal
      ? offline
        ? [settings, connection]
        : [settings, connection, { label: "Sign in…", icon: "signIn", run: () => setOpen("in") }, { label: "Create an account…", icon: "account", run: () => setOpen("up") }]
      : [settings, { label: "Sign out", icon: "signOut", run: () => signOut?.() }];

  return (
    <>
      <Menu
        label={[`Account: ${shown}`, light?.text].filter(Boolean).join(". ")}
        text={
          <span className="account" title={light?.text}>
            <Icon name="account" />
            <span dir="auto">{shown}</span>
            {light?.kind === "off" ? (
              <small>Offline</small>
            ) : (
              light && <span className={`light ${light.kind}`} aria-hidden="true" />
            )}
            <Icon name="chevron" />
          </span>
        }
        head={
          email && (
            <>
              {full && <strong dir="auto">{full}</strong>}
              <span dir="ltr">{email}</span>
              {light && (
                <span className="account-light">
                  {light.kind !== "off" && <span className={`light ${light.kind}`} aria-hidden="true" />}
                  {light.text}
                </span>
              )}
            </>
          )
        }
        items={items}
      />
      {open === "settings" && <SettingsDialog first={email ? "profile" : undefined} onClose={() => setOpen(null)} />}
      {(open === "in" || open === "up" || open === "forgot") && <SignInDialog first={open} onClose={() => setOpen(null)} />}
      {unnamed && open === null && <NameDialog isLocal={isLocal} onClose={closeName} />}
    </>
  );
}

function NameDialog(props: { isLocal: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  return (
    <FormDialog
      title="What is your name?"
      submit="Save"
      onClose={props.onClose}
      onSubmit={async (values) => {
        const name = nameIn((key) => values[key] ?? "");
        queryClient.setQueryData(["account"], await (props.isLocal ? api.accountName(name) : api.setMe(name)));
      }}
    >
      <NameFields />
    </FormDialog>
  );
}

export function SignInDialog(props: { first: SignInMode; onClose: () => void }) {
  const queryClient = useQueryClient();
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState(props.first);
  useEffect(() => ref.current?.showModal(), []);
  const accounts = useMemo<Accounts>(() => {
    const keep = (account: Me) => {
      queryClient.setQueryData(["account"], account);
      void queryClient.invalidateQueries({ queryKey: ["sync"] });
    };
    return {
      signIn: (...values) => api.accountSignIn(...values).then(keep),
      signUp: (account) => api.accountSignUp(account).then(keep),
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
