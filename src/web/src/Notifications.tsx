import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useLocation, useNavigate } from "react-router";
import { api, isActive, type RunPlace } from "./api";
import { useAccount } from "./App";
import { Bar, Elapsed } from "./editor/Progress";
import { choosePlace, placeOf } from "./editor/RunPlace";
import { timeText } from "./graph";
import { addressOf, allSeen, isNew, justEnded, type Notice, saysOf, type Seen, wentWrong } from "./notices";
import { pace } from "./pace";
import { useSync } from "./Sync";
import { timeAgo, useToast } from "./ui";

/** The latest runs of a place. One that somebody else started is found a little later. */
function useRunsOf(place: RunPlace, enabled: boolean) {
  return useQuery({
    queryKey: ["recent-runs", place],
    queryFn: async () => {
      const { runs, now } = await api.recentRuns(place);
      return { runs: runs.map((r): Notice => ({ ...r, place })), ahead: new Date(now).getTime() - Date.now() };
    },
    enabled,
    retry: false, // a server of an earlier version cannot tell
    refetchInterval: ({ state: { data, error } }) => {
      if (error) return 60_000;
      if (data?.runs.some((r) => isActive(r.status))) return place === "here" ? 1500 : 3000;
      return pace(place === "here" ? 15_000 : 30_000);
    },
  });
}

function useRecentRuns() {
  const { canRun } = useAccount();
  const sync = useSync();
  const here = useRunsOf("here", canRun);
  const there = useRunsOf("there", !!sync?.signed_in && sync.server_runs);
  // What is not synced is not on this computer, so it could not be opened.
  const synced = sync?.projects;
  const hereData = here.data;
  const thereData = there.data;
  const runs = useMemo(() => {
    const ids = new Set(synced?.map((p) => p.id));
    return [...(hereData?.runs ?? []), ...(thereData?.runs ?? []).filter((r) => ids.has(r.project_id))]
      .sort((a, b) => Number(isActive(b.status)) - Number(isActive(a.status)) || (a.created_at < b.created_at ? 1 : -1))
      .slice(0, 20);
  }, [hereData, thereData, synced]);
  return { runs, ahead: { here: hereData?.ahead ?? 0, there: thereData?.ahead ?? 0 }, ready: !!hereData, loading: here.isLoading || there.isLoading, errors: [here, there].filter((q) => q.isError), retry: () => { if (here.isError) void here.refetch(); if (there.isError) void there.refetch(); } };
}

// ── What was seen, in this browser ──

const KEY = "aino-seen-runs";
const listeners = new Set<() => void>();
let memorySeen: string | null = null;
let storageFailed = false;
export const readSeen = () => {
  if (storageFailed) return memorySeen;
  try { return localStorage.getItem(KEY); } catch { storageFailed = true; return memorySeen; }
};
const follow = (changed: () => void) => {
  listeners.add(changed);
  window.addEventListener("storage", changed);
  return () => {
    listeners.delete(changed);
    window.removeEventListener("storage", changed);
  };
};
export function keepSeen(seen: Seen) {
  const text = JSON.stringify(seen);
  if (text === readSeen()) return;
  memorySeen = text;
  try { localStorage.setItem(KEY, text); } catch { storageFailed = true; }
  listeners.forEach((changed) => changed());
}
function useSeen(): Seen | null {
  const text = useSyncExternalStore(follow, readSeen);
  return useMemo(() => {
    try {
      return JSON.parse(text ?? "null") as Seen | null;
    } catch {
      return null;
    }
  }, [text]);
}

/** Opens the workflow with its results of the place where it ran. */
function useOpen() {
  const navigate = useNavigate();
  return useCallback(
    (run: Notice) => {
      choosePlace(run.project_id, run.place);
      navigate(addressOf(run));
    },
    [navigate],
  );
}

/** Says when a run ends that is not on the screen. */
export function RunsWatcher() {
  const { runs, ready } = useRecentRuns();
  const seen = useSeen();
  const { pathname } = useLocation();
  const toast = useToast();
  const open = useOpen();
  const before = useRef<Notice[]>(runs);
  useEffect(() => {
    if (!ready) return;
    const ended = justEnded(before.current, runs);
    const watched = runs.filter(
      (r) =>
        before.current.some((b) => b.id === r.id && isActive(b.status)) && !isActive(r.status) &&
        document.visibilityState === "visible" && pathname === addressOf(r) && placeOf(r.project_id) === r.place,
    );
    before.current = runs;
    // What was there before the first look is not news.
    if (!seen) keepSeen(allSeen(runs, { here: "", there: "", ids: [] }));
    else if (watched.length) keepSeen({ ...seen, ids: [...seen.ids, ...watched.map((r) => r.id)].slice(-50) });
    for (const run of ended) {
      if (watched.includes(run)) continue;
      toast(`${run.project} / ${run.workflow}: ${saysOf(run)}`, {
        tone: wentWrong(run) ? "bad" : "info",
        action: { label: "Open", run: () => open(run) },
      });
    }
  }, [open, pathname, ready, runs, seen, toast]);
  return null;
}

export function groupRuns(runs: Notice[]): Notice[][] {
  const groups: Notice[][] = [];
  for (const run of runs) {
    const previous = groups.at(-1);
    const first = previous?.[0];
    if (first && wentWrong(run) && wentWrong(first) && run.place === first.place && run.project_id === first.project_id && run.workflow_id === first.workflow_id && run.status === first.status && saysOf(run) === saysOf(first)) previous!.push(run);
    else groups.push([run]);
  }
  return groups;
}

/** The runs of all projects: those that run now, and how the last ones ended. */
export function RunsBell() {
  const { canRun } = useAccount();
  const { runs, ahead, loading, errors, retry } = useRecentRuns();
  const [expanded, setExpanded] = useState<string[]>([]);
  const seen = useSeen();
  const [open, setOpen] = useState(false);
  /** Those that were new when it was opened stay marked until it is closed. */
  const [marked, setMarked] = useState<string[]>([]);
  const root = useRef<HTMLDivElement>(null);
  const show = useOpen();
  const fresh = seen ? runs.filter((r) => isNew(r, seen)).map((r) => r.id) : [];
  const active = runs.filter((r) => isActive(r.status)).length;

  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  const news = fresh.join();
  useEffect(() => {
    if (!open || !seen || !news) return;
    setMarked((ids) => [...ids, ...news.split(",")]);
    keepSeen(allSeen(runs, seen));
  }, [news, open, runs, seen]);

  if (!canRun) return null;
  const words = [active && `${active} running`, fresh.length && `${fresh.length} new`].filter(Boolean).join(", ");
  return (
    <div
      className="runs-bell"
      ref={root}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !open) return;
        e.stopPropagation();
        setOpen(false);
        root.current!.querySelector<HTMLElement>("button")?.focus();
      }}
    >
      <button
        className="icon-button"
        aria-label={`Runs${words && `: ${words}`}`}
        title={`Runs${words && `: ${words}`}`}
        aria-expanded={open}
        onClick={() => {
          if (!open) setMarked([]);
          setOpen(!open);
        }}
      >
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path d="M4.5 14.5h11c-1.1-1.2-1.6-2.4-1.6-4.6V8.6a3.9 3.9 0 0 0-7.8 0v1.3c0 2.2-.5 3.4-1.6 4.6ZM8.4 17a1.8 1.8 0 0 0 3.2 0" />
        </svg>
        {fresh.length > 0 ? <span className="count">{fresh.length}</span> : active > 0 && <span className="count busy" />}
      </button>
      {open && (
        <section className="runs-list" aria-label="Runs">
          <h2>Runs</h2>
          {loading && <p className="hint" role="status">Loading runs?</p>}
          {errors.length > 0 && <p className="error" role="alert">Could not load all runs. <button className="button" onClick={retry}>Try again</button></p>}
          {!loading && !errors.length && !runs.length && <p className="hint">Nothing has run yet. The runs of all your projects are shown here.</p>}
          <ul>
            {groupRuns(runs).flatMap((group) => {
              const first = group[0]!;
              const key = first.place + first.id;
              return (expanded.includes(key) ? group : [first]).map((run) => (
              <li key={run.place + run.id} className={marked.includes(run.id) ? "new" : undefined}>
                <button
                  onClick={() => {
                    setOpen(false);
                    show(run);
                  }}
                >
                  <strong dir="auto">
                    {run.project}
                    {run.kind === "project" && ` / ${run.workflow}`}
                  </strong>
                  <span className={`says ${run.status}`} dir="auto">
                    {saysOf(run)}
                  </span>
                  {run.status === "running" && <Bar progress={run.progress} />}
                  <small>
                    {run.place === "there" ? "On the server" : "On this computer"}
                    {" · "}
                    {isActive(run.status) ? (
                      <>
                        {!!run.to_run && `${run.over} of ${run.to_run} nodes · `}
                        <Elapsed since={run.started_at ?? run.created_at} ahead={ahead[run.place]} />
                      </>
                    ) : (
                      <>
                        {run.seconds != null && `${timeText(run.seconds)} · `}
                        {timeAgo(run.finished_at ?? run.created_at)}
                      </>
                    )}
                  </small>
                </button>
                {run === first && group.length > 1 && <button className="button quiet" onClick={() => setExpanded((ids) => ids.includes(key) ? ids.filter((id) => id !== key) : [...ids, key])}>{expanded.includes(key) ? "Hide attempts" : `${group.length} attempts ? Show all`}</button>}
              </li>
            )); })}
          </ul>
        </section>
      )}
    </div>
  );
}
