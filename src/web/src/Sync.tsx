import { SignInDialog } from "./Account";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useAccount } from "./App";
import { api, type Workflow, type Project, type Sync, type SyncChoice, type SyncedProject } from "./api";
import { pace, used } from "./pace";
import { useMe, useWorkOffline } from "./Profile";
import { progress } from "./syncLight";
import { errorText, FormDialog, type MenuItem, useToast } from "./ui";

type Named = Pick<Project, "id" | "name">;

export function useSync(): Sync | undefined {
  const { isLocal } = useAccount();
  return useQuery({
    queryKey: ["sync"],
    queryFn: api.sync,
    enabled: isLocal,
    // Something can come from another computer only while somebody is signed in.
    refetchInterval: ({ state: { data } }) => {
      if (!data?.signed_in) return false;
      const usual = pace(2000);
      const busy = !data.error && (data.coming > 0 || data.projects.some((p) => p.status === "waiting"));
      return !busy ? usual : usual === 2000 ? 1000 : 15_000; // the user may be watching how far it is
    },
  }).data;
}

/** How a project is synced; undefined if it is not. */
export function useSyncOf(id: string): SyncedProject | undefined {
  return useSync()?.projects.find((p) => p.id === id);
}

/** Asks at once when somebody comes back to a page that was left alone. */
function useReturn(key: string) {
  const queryClient = useQueryClient();
  useEffect(() => {
    const touched = () => {
      if (used()) void queryClient.refetchQueries({ queryKey: [key] });
    };
    const events = ["pointermove", "pointerdown", "keydown", "wheel"];
    for (const e of events) window.addEventListener(e, touched, { passive: true });
    return () => events.forEach((e) => window.removeEventListener(e, touched));
  }, [key, queryClient]);
}

/** On the server's page: shows what the user's computers, or another window, changed. */
export function ServerWatcher() {
  const queryClient = useQueryClient();
  const changes = useQuery({
    queryKey: ["changes"],
    queryFn: api.changes,
    refetchInterval: () => pace(3000),
    refetchOnWindowFocus: true,
  }).data;
  const seen = useRef(changes);
  useReturn("changes");
  useEffect(() => {
    const before = seen.current;
    seen.current = changes;
    // What did not change stays the same object, see "structural sharing" of the query library.
    if (!before || !changes || before === changes) return;
    used();
    void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] === "nodes" || !KEPT.has(String(q.queryKey[0])) });
  }, [changes, queryClient]);
  return null;
}

/** Shows what came from the server, and asks for it when the user comes back to the window. */
export function SyncWatcher() {
  const queryClient = useQueryClient();
  const sync = useSync();
  const seen = useRef(sync);
  useReturn("sync");
  useEffect(() => {
    const before = seen.current;
    seen.current = sync;
    if (!before || !sync || before.version === sync.version) return;
    used();
    void queryClient.invalidateQueries({ predicate: (q) => !KEPT.has(String(q.queryKey[0])) });
    // The nodes on the screen can have edits that are not sent yet, so only those that changed are asked for.
    for (const { id, received } of sync.projects) {
      if (received === (before.projects.find((p) => p.id === id)?.received ?? 0)) continue;
      for (const { id: wid } of queryClient.getQueryData<Workflow[]>(["workflows", id]) ?? []) {
        void queryClient.invalidateQueries({ queryKey: ["nodes", wid] });
      }
    }
  }, [queryClient, sync]);
  useEffect(() => {
    const onReturn = () => document.visibilityState === "visible" && void api.syncNow().catch(() => {});
    document.addEventListener("visibilitychange", onReturn);
    return () => document.removeEventListener("visibilitychange", onReturn);
  }, []);
  return null;
}
/** What is no part of a project, and the nodes. */
const KEPT = new Set([
  "nodes", "sync", "changes", "health", "closed", "account", "account-notice", "name-asked", "recovery-question", "components",
  "installation", "compute", "device",
]);

const WORDS = {
  synced: "Synced",
  waiting: "Waiting to sync",
  changed: "Changed in two places",
  deleted: "Deleted on the server",
  other_account: "Synced with another account",
  problem: "Can't be synced",
} as const;

/** Nothing for a project that is only on this computer. */
const CLOUD = "M5 12.8a3.2 3.2 0 0 1-.3-6.4 4.2 4.2 0 0 1 8-.6 3.5 3.5 0 0 1 .3 7Z";
const IN_CLOUD = { synced: "m6.6 9.2 1.6 1.6 2.9-3.1", waiting: "M8.8 11.2V7.4m-1.7 1.7 1.7-1.7 1.7 1.7", other: "M8.8 7v2.3m0 1.9v.1" };

function Cloud({ status }: { status: keyof typeof WORDS }) {
  return (
    <svg className="cloud" viewBox="0 0 17.5 16" aria-hidden="true">
      <path d={CLOUD} />
      <path d={status === "synced" || status === "waiting" ? IN_CLOUD[status] : IN_CLOUD.other} />
    </svg>
  );
}

export function SyncMark({ project }: { project: Named }) {
  const sync = useSync();
  const item = sync?.projects.find((p) => p.id === project.id);
  const [open, setOpen] = useState(false);
  const offline = useMe()?.offline;
  if (!sync || !item) return null;
  const { status } = item;
  const text = WORDS[status];
  if (status === "synced" || status === "waiting") {
    const why = status === "synced" ? "The same on the server" : !sync.signed_in ? "Sign in to sync it" : offline ? "Sent when you go online" : sync.error;
    return (
      <span className={`sync-mark ${status}`} title={why ?? "Sent in a few seconds"}>
        <Cloud status={status} />
        {text}
      </span>
    );
  }
  return (
    <>
      <button className={`sync-mark ${status}`} onClick={() => setOpen(true)}>
        <Cloud status={status} />
        {text}
      </button>
      {open && status === "problem" && (
        <FormDialog title={`${project.name} can't be synced`} submit="Try again" onClose={() => setOpen(false)} onSubmit={api.syncNow}>
          <p dir="auto">{item.problem}</p>
          <p className="hint">It stays as it is on this computer.</p>
        </FormDialog>
      )}
      {open && status === "other_account" && <CopyForMe project={project} needed={item.needed} onClose={() => setOpen(false)} />}
      {open && (status === "changed" || status === "deleted") && <Choose project={project} status={status} onClose={() => setOpen(false)} />}
    </>
  );
}

/** Another account has the project, and only that one can change it on the server. */
function CopyForMe({ project, needed, onClose }: { project: Named; needed: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const notify = useToast();
  async function copy() {
    queryClient.setQueryData(["sync"], await api.syncCopy(project.id));
    void queryClient.invalidateQueries({ predicate: (q) => !KEPT.has(String(q.queryKey[0])) });
    notify(`${project.name} (copy) is synced with this account`);
  }
  return (
    <FormDialog title={`${project.name} is synced with another account`} submit="Sync a copy" onClose={onClose} onSubmit={copy}>
      <p>
        It was synced while another account was signed in on this computer, and it still belongs to that account. You
        can sync a copy with the account that is signed in now.
      </p>
      <p>
        {needed
          ? "Your synced projects that use this subflow will use the copy."
          : "The copy has the same nodes and settings, but no results or history. The subflows it uses are copied too if they belong to the other account."}{" "}
        The original stays on this computer and is not synced with this account.
      </p>
      <p className="hint">To go on with the original instead, sign out and sign in with the other account.</p>
    </FormDialog>
  );
}

function Choose(props: { project: Named; status: "changed" | "deleted"; onClose: () => void }) {
  const { project, status } = props;
  const queryClient = useQueryClient();
  const changed = status === "changed";
  const options: [SyncChoice, string, string][] = changed
    ? [
        ["both", "Keep both", "The one from the server keeps its name. Yours becomes a project of its own."],
        ["here", "Keep the one from this computer", "It replaces the one on the server."],
        ["server", "Keep the one from the server", "Your changes since the last sync are lost."],
      ]
    : [
        ["here", "Keep it", "It is put on the server again."],
        ["server", "Delete it here too", "Your changes since the last sync are lost. What you saved from it is kept."],
      ];
  return (
    <FormDialog
      title={changed ? `${project.name} was changed in two places` : `${project.name} was deleted on the server`}
      submit="Continue"
      onClose={props.onClose}
      onSubmit={async ({ keep }) => {
        queryClient.setQueryData(["sync"], await api.resolveSync(project.id, keep as SyncChoice));
      }}
    >
      <p>{changed ? "Here and on the server, before they could be synced." : "It was changed on this computer since the last sync."}</p>
      <fieldset className="choices">
        <legend>What do you want to do?</legend>
        {options.map(([value, label, note], i) => (
          <label key={value}>
            <input type="radio" name="keep" value={value} defaultChecked={!i} />
            <span>
              {label}
              <small>{note}</small>
            </span>
          </label>
        ))}
      </fieldset>
    </FormDialog>
  );
}

/** The switch in the menu of a project, and the question before anything is uploaded. */
export function useSyncItem(project: Named, what: "project" | "subflow"): { items: MenuItem[]; dialog: ReactNode } {
  const sync = useSync();
  const queryClient = useQueryClient();
  const notify = useToast();
  const account = useQuery({ queryKey: ["account"], queryFn: api.account, enabled: !!sync }).data;
  const offline = account?.offline;
  const [asking, setAsking] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  if (!sync) return { items: [], dialog: null };
  const keep = (now: Sync) => queryClient.setQueryData(["sync"], now);
  const item = sync.projects.find((p) => p.id === project.id);

  async function stop() {
    try {
      keep(await api.switchSync(project.id, false));
      notify(`${project.name} is no longer synced. It stays here and on the server.`);
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  const items: MenuItem[] = item
    ? [{ icon: "sync", label: item.needed ? "Synced with a project" : "Stop syncing", run: () => void stop(), disabled: item.needed || !sync.signed_in }]
    : [{ label: "Sync…", icon: "sync", run: () => setAsking(true) }];
  const dialog = asking && (signingIn ? (
    <SignInDialog first="in" onClose={() => setSigningIn(false)} />
  ) : (
    <FormDialog
      title={`Sync ${project.name}?`}
      submit="Start syncing"
      blocked={!sync.signed_in || offline}
      onClose={() => setAsking(false)}
      onSubmit={async () => void keep(await api.switchSync(project.id, true))}
    >
      {sync.signed_in && offline ? (
        <p>You are working offline. Choose Go online in the menu under your name first.</p>
      ) : sync.signed_in ? (
        <>
          <p>
            Its workflows, nodes and settings are sent to <span dir="ltr">{account?.server}</span>
            {what === "project" && ", with the subflows it uses"}. You find it on every computer where you sign in, and
            changes are sent by themselves.
          </p>
          <p className="hint">Results, models, history and data files stay on this computer.</p>
        </>
      ) : (
        <p>Sign in first. <button type="button" className="link" onClick={() => setSigningIn(true)}>Sign in?</button></p>
      )}
    </FormDialog>
  ));
  return { items, dialog };
}

/** In the settings: what is synced without choosing it for each project. */
export function SyncSetting() {
  const sync = useSync();
  const queryClient = useQueryClient();
  const me = useMe();
  const server = me?.server;
  const offline = !!me?.offline;
  const workOffline = useWorkOffline();
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  if (!sync?.signed_in) return null;
  const left = sync.only_here;
  const what = left.some((p) => p.kind === "subflow") ? "projects and subflows" : "projects";
  const count = left.length === 1 ? `1 ${left[0]!.kind}` : `${left.length} ${what}`;

  async function choose(change: () => Promise<unknown>) {
    setError("");
    try {
      await change();
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <>
      <fieldset>
        <legend>Connection</legend>
        <label className="field check">
          <input type="checkbox" checked={offline} onChange={(e) => void choose(() => workOffline(e.target.checked))} />
          <span>
            Work offline
            <small>
              Nothing is synced and AI-NO does not look for updates by itself, until you go online again. Your projects
              work as always. What you changed meanwhile is synced then, and if a project was changed in two places you choose
              which one to keep.
            </small>
          </span>
        </label>
      </fieldset>
      <fieldset>
        <legend>New projects</legend>
        <label className="field check">
          <input type="checkbox" checked={sync.sync_new} onChange={(e) => void choose(async () => queryClient.setQueryData(["sync"], await api.syncNew(e.target.checked)))} />
          <span>
            Sync new projects automatically
            <small>
              What you make or import from now on is sent to <span dir="ltr">{server}</span>. Projects that are already
              here stay as they are, and Stop syncing in a project's menu still works.
            </small>
          </span>
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </fieldset>
      <fieldset>
        <legend>Projects on this computer</legend>
        {left.length ? (
          <>
            <p>
              {count} {left.length === 1 ? "is" : "are"} only on this computer.
            </p>
            <button className="button" disabled={offline} onClick={() => setAsking(true)}>
              Sync all projects…
            </button>
          </>
        ) : (
          <p role="status">
            {!sync.coming && sync.projects.every((p) => p.status === "synced") ? "All of them are synced." : `${progress(sync)}.`}
          </p>
        )}
        <p className="hint">Results, models, history and data files always stay on this computer.</p>
      </fieldset>
      {asking && (
        <FormDialog
          title={`Sync ${count}?`}
          submit="Start syncing"
          blocked={!left.length}
          onClose={() => setAsking(false)}
          onSubmit={async () => void queryClient.setQueryData(["sync"], await api.syncAll())}
        >
          <p>
            Their workflows, nodes and settings are sent to <span dir="ltr">{server}</span>, and you find them on every
            computer where you sign in:
          </p>
          <ul className="names">
            {left.map((p) => (
              <li key={p.id}>
                <bdi>{p.name}</bdi>
                {p.kind === "subflow" && " (subflow)"}
              </li>
            ))}
          </ul>
        </FormDialog>
      )}
    </>
  );
}

/** What the user deleted from this computer only. */
export function Elsewhere({ kind }: { kind: Project["kind"] }) {
  const sync = useSync();
  const queryClient = useQueryClient();
  const notify = useToast();
  const found = sync?.elsewhere.filter((p) => p.kind === kind) ?? [];
  if (!found.length) return null;

  async function bring({ id, name }: Named) {
    try {
      queryClient.setQueryData(["sync"], await api.switchSync(id, true));
      notify(`${name} will be here in a few seconds`);
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  return (
    <section className="elsewhere">
      <h2>On the server only</h2>
      <ul>
        {found.map((p) => (
          <li key={p.id}>
            <span dir="auto">{p.name}</span>
            <button className="link" onClick={() => void bring(p)}>
              Bring it here
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
