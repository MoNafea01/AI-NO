import { msg } from "./i18n";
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
  get synced() { return msg.sync.synced; },
  get waiting() { return msg.sync.waitingToSync; },
  get changed() { return msg.sync.changedInTwoPlaces; },
  get deleted() { return msg.sync.deletedOnTheServer; },
  get other_account() { return msg.sync.syncedWithAnotherAccount; },
  get problem() { return msg.sync.cantBeSynced; },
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
    const why = status === "synced" ? msg.sync.theSameOnThe : !sync.signed_in ? msg.sync.signInToSync : offline ? msg.sync.sentWhenYouGo : sync.error;
    return (
      <span className={`sync-mark ${status}`} title={why ?? msg.sync.sentInAFew}>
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
        <FormDialog title={msg.sync.cantBeSynced2(project.name)} submit={msg.sync.tryAgain} onClose={() => setOpen(false)} onSubmit={api.syncNow}>
          <p dir="auto">{item.problem}</p>
          <p className="hint">{msg.sync.itStaysAsIt}</p>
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
    notify(msg.sync.copyIsSyncedWith(project.name));
  }
  return (
    <FormDialog title={msg.sync.isSyncedWithAnother(project.name)} submit={msg.sync.syncACopy} onClose={onClose} onSubmit={copy}>
      <p>
        {msg.sync.itWasSyncedWhile}
      </p>
      <p>
        {needed
          ? msg.sync.yourSyncedProjectsThat
          : msg.sync.theCopyHasThe}{" "}{msg.sync.theOriginalStaysOn}
      </p>
      <p className="hint">{msg.sync.toGoOnWith}</p>
    </FormDialog>
  );
}

function Choose(props: { project: Named; status: "changed" | "deleted"; onClose: () => void }) {
  const { project, status } = props;
  const queryClient = useQueryClient();
  const changed = status === "changed";
  const options: [SyncChoice, string, string][] = changed
    ? [
        ["both", msg.sync.keepBoth, msg.sync.theOneFromThe],
        ["here", msg.sync.keepTheOneFrom, msg.sync.itReplacesTheOne],
        ["server", msg.sync.keepTheOneFrom2, msg.sync.yourChangesSinceThe],
      ]
    : [
        ["here", msg.sync.keepIt, msg.sync.itIsPutOn],
        ["server", msg.sync.deleteItHereToo, msg.sync.yourChangesSinceThe2],
      ];
  return (
    <FormDialog
      title={changed ? msg.sync.wasChangedInTwo(project.name) : msg.sync.wasDeletedOnThe(project.name)}
      submit={msg.sync.continueText}
      onClose={props.onClose}
      onSubmit={async ({ keep }) => {
        queryClient.setQueryData(["sync"], await api.resolveSync(project.id, keep as SyncChoice));
      }}
    >
      <p>{changed ? msg.sync.hereAndOnThe : msg.sync.itWasChangedOn}</p>
      <fieldset className="choices">
        <legend>{msg.sync.whatDoYouWant}</legend>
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
      notify(msg.sync.isNoLongerSynced(project.name));
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  const items: MenuItem[] = item
    ? [{ icon: "sync", label: item.needed ? msg.sync.syncedWithAProject : msg.sync.stopSyncing, run: () => void stop(), disabled: item.needed || !sync.signed_in }]
    : [{ label: msg.sync.sync, icon: "sync", run: () => setAsking(true) }];
  const dialog = asking && (signingIn ? (
    <SignInDialog first="in" onClose={() => setSigningIn(false)} />
  ) : (
    <FormDialog
      title={msg.sync.sync2(project.name)}
      submit={msg.sync.startSyncing}
      blocked={!sync.signed_in || offline}
      onClose={() => setAsking(false)}
      onSubmit={async () => void keep(await api.switchSync(project.id, true))}
    >
      {sync.signed_in && offline ? (
        <p>{msg.sync.youAreWorkingOffline}</p>
      ) : sync.signed_in ? (
        <>
          <p>
            {msg.sync.itsWorkflowsNodesAnd} <span dir="ltr">{account?.server}</span>
            {what === "project" && msg.sync.withTheSubflowsIt}{msg.sync.youFindItOn}
          </p>
          <p className="hint">{msg.sync.resultsModelsHistoryAnd}</p>
        </>
      ) : (
        <p>{msg.sync.signInFirst} <button type="button" className="link" onClick={() => setSigningIn(true)}>{msg.sync.signIn}</button></p>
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
  const what = left.some((p) => p.kind === "subflow") ? (left.length === 1 ? "subflow" : "item") : "project";
  const count = msg.amount[what](left.length);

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
        <legend>{msg.sync.connection}</legend>
        <label className="field check">
          <input type="checkbox" checked={offline} onChange={(e) => void choose(() => workOffline(e.target.checked))} />
          <span>
            {msg.sync.workOffline}
            <small>
              {msg.sync.nothingIsSyncedAnd}
            </small>
          </span>
        </label>
      </fieldset>
      <fieldset>
        <legend>{msg.sync.newProjects}</legend>
        <label className="field check">
          <input type="checkbox" checked={sync.sync_new} onChange={(e) => void choose(async () => queryClient.setQueryData(["sync"], await api.syncNew(e.target.checked)))} />
          <span>
            {msg.sync.syncNewProjectsAutomatically}
            <small>
              {msg.sync.whatYouMakeOr} <span dir="ltr">{server}</span>{msg.sync.projectsThatAreAlready}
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
        <legend>{msg.sync.projectsOnThisComputer}</legend>
        {left.length ? (
          <>
            <p>
              {msg.sync.onlyHere(count, left.length)}
            </p>
            <button className="button" disabled={offline} onClick={() => setAsking(true)}>
              {msg.sync.syncAllProjects}
            </button>
          </>
        ) : (
          <p role="status">
            {!sync.coming && sync.projects.every((p) => p.status === "synced") ? msg.sync.allOfThemAre : `${progress(sync)}.`}
          </p>
        )}
        <p className="hint">{msg.sync.resultsModelsHistoryAnd2}</p>
      </fieldset>
      {asking && (
        <FormDialog
          title={msg.sync.sync2(count)}
          submit={msg.sync.startSyncing}
          blocked={!left.length}
          onClose={() => setAsking(false)}
          onSubmit={async () => void queryClient.setQueryData(["sync"], await api.syncAll())}
        >
          <p>
            {msg.sync.theirWorkflowsNodesAnd} <span dir="ltr">{server}</span>{msg.sync.andYouFindThem}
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
      notify(msg.sync.willBeHereIn(name));
    } catch (e) {
      notify(errorText(e), { tone: "bad" });
    }
  }

  return (
    <section className="elsewhere">
      <h2>{msg.sync.onTheServerOnly}</h2>
      <ul>
        {found.map((p) => (
          <li key={p.id}>
            <span dir="auto">{p.name}</span>
            <button className="link" onClick={() => void bring(p)}>
              {msg.sync.bringItHere}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
