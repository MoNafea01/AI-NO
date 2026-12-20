import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiNode, followRun, isActive, type NodePatch, type Run } from "../api";
import { type Connection, connections, nodeTitle, withoutRefs } from "../graph";
import { errorText, useToast } from "../ui";

export type SaveState = "saved" | "saving" | "failed";

function applyPatch(node: ApiNode, patch: NodePatch): ApiNode {
  const { displayed_name, location_x, location_y, ...rest } = patch;
  const gui = Object.fromEntries(
    Object.entries({ displayed_name, location_x, location_y }).filter(([, v]) => v !== undefined),
  );
  const rerun = rest.params !== undefined || rest.in_ports !== undefined;
  return {
    ...node,
    ...rest,
    gui_meta: { ...node.gui_meta, ...gui },
    status: rerun ? "pending" : node.status,
  };
}

/**
 * One workflow: its nodes, their results and its current run.
 *
 * Edits appear at once and are sent in the order they were made. The query cache
 * holds the nodes, so there is a single copy of them.
 */
export function useWorkflow(pid: string, wid: string) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const key = useMemo(() => ["nodes", wid], [wid]);
  const nodesQuery = useQuery({ queryKey: key, queryFn: () => api.nodes(pid, wid), staleTime: Infinity });
  const resultsQuery = useQuery({ queryKey: ["results", wid], queryFn: () => api.results(pid, wid) });

  const current = useCallback(() => queryClient.getQueryData<ApiNode[]>(key) ?? [], [queryClient, key]);
  const change = useCallback(
    (update: (nodes: ApiNode[]) => ApiNode[]) =>
      queryClient.setQueryData<ApiNode[]>(key, (nodes) => update(nodes ?? [])),
    [queryClient, key],
  );
  const refreshResults = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ["results", wid] }),
    [queryClient, wid],
  );

  // ── Saving ──
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const waiting = useRef(0);
  const [saveState, setSaveState] = useState<SaveState>("saved");

  const save = useCallback(
    <T,>(request: () => Promise<T>): Promise<T | undefined> => {
      waiting.current += 1;
      setSaveState("saving");
      const result = queue.current.then(request).then(
        (value) => {
          if (--waiting.current === 0) setSaveState("saved");
          return value;
        },
        (error) => {
          waiting.current -= 1;
          setSaveState("failed");
          toast(`Not saved: ${errorText(error)}`, {
            tone: "bad",
            // What the server has is the truth once an edit has been refused.
            action: { label: "Reload", run: () => void queryClient.invalidateQueries({ queryKey: key }).then(() => setSaveState("saved")) },
          });
          return undefined;
        },
      );
      queue.current = result;
      return result;
    },
    [key, queryClient, toast],
  );

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (waiting.current) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  // ── Editing ──
  const patch = useCallback(
    (id: string, values: NodePatch) => {
      change((nodes) => nodes.map((n) => (n.id === id ? applyPatch(n, values) : n)));
      void save(() => api.updateNode(id, values));
    },
    [change, save],
  );

  const add = useCallback(
    async (create: () => Promise<ApiNode>) => {
      const node = await save(create);
      if (node) change((nodes) => [...nodes, node]);
      return node;
    },
    [change, save],
  );

  const connect = useCallback(
    ({ source, sourcePort, target, input }: Connection) => {
      const node = current().find((n) => n.id === target);
      if (node) patch(target, { in_ports: { ...node.in_ports, [input]: `${source}:${sourcePort}` } });
    },
    [current, patch],
  );

  const disconnect = useCallback(
    (removed: Connection[]) => {
      for (const id of new Set(removed.map((c) => c.target))) {
        const inputs = new Set(removed.filter((c) => c.target === id).map((c) => c.input));
        const node = current().find((n) => n.id === id);
        if (!node) continue;
        patch(id, {
          in_ports: Object.fromEntries(Object.entries(node.in_ports ?? {}).filter(([k]) => !inputs.has(k))),
        });
      }
      // Older projects store each connection at both ends, and either end counts when running.
      const left = connections(current());
      for (const { source, target } of removed) {
        if (left.some((c) => c.source === source && c.target === target)) continue;
        const node = current().find((n) => n.id === source);
        const out_ports = withoutRefs(node?.out_ports ?? null, new Set([target]));
        if (node && out_ports !== (node.out_ports ?? out_ports)) patch(source, { out_ports });
      }
    },
    [current, patch],
  );

  const remove = useCallback(
    (ids: string[]) => {
      const gone = new Set(ids);
      const deleted = current().filter((n) => gone.has(n.id));
      if (!deleted.length) return;
      const cut = connections(current()).filter((c) => gone.has(c.source) !== gone.has(c.target));
      for (const node of current()) {
        if (gone.has(node.id)) continue;
        const in_ports = withoutRefs(node.in_ports, gone);
        const out_ports = withoutRefs(node.out_ports, gone);
        if (in_ports !== (node.in_ports ?? in_ports)) patch(node.id, { in_ports });
        if (out_ports !== (node.out_ports ?? out_ports)) patch(node.id, { out_ports });
      }
      change((nodes) => nodes.filter((n) => !gone.has(n.id)));
      for (const id of ids) void save(() => api.deleteNode(id));

      async function undo() {
        // Deleted nodes cannot come back under their old id, so make equal ones.
        const renamed = new Map<string, string>();
        for (const node of deleted) {
          const copy = await add(() =>
            api.createNode(pid, wid, {
              node_name: node.node_name,
              params: node.params ?? {},
              displayed_name: node.gui_meta?.displayed_name ?? node.node_name,
              location_x: node.gui_meta?.location_x ?? 0,
              location_y: node.gui_meta?.location_y ?? 0,
            }),
          );
          if (copy) renamed.set(node.id, copy.id);
        }
        const inner = connections(deleted);
        for (const c of [...inner, ...cut]) {
          connect({ ...c, source: renamed.get(c.source) ?? c.source, target: renamed.get(c.target) ?? c.target });
        }
      }
      toast(deleted.length === 1 ? `Deleted ${nodeTitle(deleted[0]!)}` : `Deleted ${deleted.length} nodes`, {
        action: { label: "Undo", run: () => void undo() },
      });
    },
    [add, change, connect, current, patch, pid, save, toast, wid],
  );

  // ── Running ──
  const [run, setRun] = useState<Run | null>(null);
  const following = useRef<AbortController | null>(null);

  const follow = useCallback(
    async (runId: string) => {
      following.current?.abort();
      const controller = new AbortController();
      following.current = controller;
      let finishedSteps = -1;
      try {
        await followRun(
          runId,
          (state) => {
            setRun(state);
            const steps = new Map(state.steps.map((s) => [s.node_id, s]));
            change((nodes) =>
              nodes.map((n) => {
                const step = steps.get(n.id);
                if (!step) return n;
                // A step is recorded when its node starts, as "pending" until it ends.
                const status =
                  step.status !== "pending" ? step.status : isActive(state.status) ? "running" : n.status;
                return status === n.status ? n : { ...n, status };
              }),
            );
            const done = state.steps.filter((s) => s.status !== "pending" && s.status !== "running").length;
            if (done !== finishedSteps) {
              finishedSteps = done;
              void refreshResults();
            }
          },
          controller.signal,
        );
      } catch (e) {
        toast(errorText(e), { tone: "bad" });
      }
      if (controller.signal.aborted) return;
      await queue.current;
      void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["runs", wid] });
      void refreshResults();
    },
    [change, key, queryClient, refreshResults, toast, wid],
  );

  const start = useCallback(
    async (nodeIds: string[] = []) => {
      await queue.current; // run what is on the screen
      try {
        const { run_id } = await api.run(pid, wid, nodeIds);
        setRun({ id: run_id, status: "pending", error: null, steps: [] });
        await follow(run_id);
      } catch (e) {
        toast(errorText(e), { tone: "bad" });
      }
    },
    [follow, pid, toast, wid],
  );

  const cancel = useCallback(async () => {
    if (!run) return;
    try {
      const { status } = await api.cancelRun(run.id);
      setRun((r) => r && { ...r, status });
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }, [run, toast]);

  // Pick up a run that was started earlier or in another window.
  useEffect(() => {
    let left = false;
    void api
      .runs(pid, wid)
      .then(([latest]) => {
        if (!left && latest && isActive(latest.status)) void follow(latest.id);
      })
      .catch(() => {});
    return () => {
      left = true;
      following.current?.abort();
    };
  }, [follow, pid, wid]);

  const results = useMemo(
    () => new Map((resultsQuery.data ?? []).map((r) => [r.node_id, r])),
    [resultsQuery.data],
  );

  return {
    pid, wid, results, run, saveState,
    nodes: nodesQuery.data,
    error: nodesQuery.error,
    running: run !== null && isActive(run.status),
    /** Resolves once every edit made so far has reached the server. */
    settled: () => queue.current,
    patch, add, connect, disconnect, remove, start, cancel,
    reload: async () => {
      await queryClient.invalidateQueries({ queryKey: key });
      await refreshResults();
    },
  };
}

export type WorkflowStore = ReturnType<typeof useWorkflow>;
