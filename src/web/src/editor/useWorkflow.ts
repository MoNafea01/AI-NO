import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiNode, type Component, followRun, isActive, type NodePatch, type Run } from "../api";
import { Edits } from "../edits";
import {
  cables, type Connection, connections, hasOutput, inputLayout, isMarked, isSubflow, layouts, lookOf, nodeTitle, outputLayout, withoutRefs, withRun,
} from "../graph";
import { errorText, useToast } from "../ui";

export type SaveState = "saved" | "saving" | "failed";

function applyPatch(node: ApiNode, patch: NodePatch): ApiNode {
  const { displayed_name, location_x, location_y, input_group, output_group, direction, input_order, output_order, marked_inputs, ...rest } =
    patch;
  const gui = Object.fromEntries(
    Object.entries({
      displayed_name, location_x, location_y, input_group, output_group, direction, input_order, output_order,
      marked_inputs,
    }).filter(([, v]) => v !== undefined),
  );
  const rerun = rest.params !== undefined || rest.in_ports !== undefined;
  return {
    ...node,
    ...rest,
    gui_meta: { ...node.gui_meta, ...gui },
    status: rerun ? "pending" : node.status,
  };
}

const marking = (node: ApiNode, input: string, on: boolean): string[] => [
  ...(node.gui_meta?.marked_inputs ?? []).filter((key) => key !== input),
  ...(on ? [input] : []),
];

/**
 * One workflow: its nodes, their results and its current run.
 *
 * Edits appear at once. Those of a second are sent together, and before anything else that is
 * sent, so the order they were made in stays. The query cache holds the nodes, so there is a
 * single copy of them.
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
  const collected = useRef<Edits | null>(null); // edits that are not in the queue yet
  const refused = useRef(false); // the screen shows an edit that the server does not have
  const [saveState, setSaveState] = useState<SaveState>("saved");

  const enqueue = useCallback(
    <T,>(request: () => Promise<T>, adding = false): Promise<T | undefined> => {
      waiting.current += 1;
      setSaveState("saving");
      const showSaved = () => {
        if (!waiting.current && (collected.current?.empty ?? true)) setSaveState(refused.current ? "failed" : "saved");
      };
      const result = queue.current.then(request).then(
        (value) => {
          waiting.current -= 1;
          showSaved();
          return value;
        },
        (error) => {
          waiting.current -= 1;
          if (adding) {
            // Nothing was put on the screen yet, so there is nothing left unsaved.
            showSaved();
            toast(`Couldn't add the node: ${errorText(error)}`, { tone: "bad" });
            return undefined;
          }
          refused.current = true;
          setSaveState("failed");
          toast(`Not saved: ${errorText(error)}`, {
            tone: "bad",
            // What the server has is the truth once an edit has been refused.
            action: {
              label: "Reload",
              run: async () => {
                collected.current?.flush();
                await queue.current;
                await queryClient.invalidateQueries({ queryKey: key });
                refused.current = false;
                showSaved();
              },
            },
          });
          return undefined;
        },
      );
      queue.current = result;
      return result;
    },
    [key, queryClient, toast],
  );

  const edits = useMemo(
    () =>
      new Edits((all) => {
        void enqueue(async () => {
          const { updated } = await api.updateNodes(pid, all);
          if (updated.length < all.length) throw new Error("a node that you changed was deleted in another window");
        });
      }),
    [enqueue, pid],
  );
  const save = useCallback(
    <T,>(request: () => Promise<T>, adding = false): Promise<T | undefined> => {
      edits.flush();
      return enqueue(request, adding);
    },
    [edits, enqueue],
  );
  const settled = useCallback(() => {
    edits.flush();
    return queue.current;
  }, [edits]);

  useEffect(() => {
    collected.current = edits;
    const warn = (event: BeforeUnloadEvent) => {
      edits.flush();
      if (waiting.current) event.preventDefault();
    };
    const hide = () => document.hidden && edits.flush();
    window.addEventListener("beforeunload", warn);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("visibilitychange", hide);
      edits.flush(); // another workflow is opened
    };
  }, [edits]);

  // ── Editing ──
  const patch = useCallback(
    (id: string, values: NodePatch) => {
      change((nodes) => nodes.map((n) => (n.id === id ? applyPatch(n, values) : n)));
      setSaveState("saving");
      edits.add(id, values);
    },
    [change, edits],
  );

  /** In a used subflow: make parameters that were changed here follow the subflow again. */
  const resetParams = useCallback(
    async (id: string, names: string[]) => {
      const node = await save(() => api.resetParams(id, names));
      if (node) change((nodes) => nodes.map((n) => (n.id === id ? { ...n, params: node.params, status: node.status } : n)));
    },
    [change, save],
  );

  const addAll = useCallback(
    async (create: () => Promise<ApiNode[]>) => {
      const added = await save(create, true);
      if (added) change((nodes) => [...nodes, ...added]);
      return added;
    },
    [change, save],
  );
  const add = useCallback(
    async (create: () => Promise<ApiNode>) => (await addAll(async () => [await create()]))?.[0],
    [addAll],
  );

  /** Put the same version of a subflow in the workflow again; also gives the copy of each node in it. */
  const addSubflowAgain = useCallback(
    async (subflow: ApiNode, place: { location_x: number; location_y: number }, name = nodeTitle(subflow), nodes = current()) => {
      const { subflow_id, version } = subflow.params as { subflow_id: string; version: number };
      const old = nodes.filter((n) => n.parent_id === subflow.id);
      const added = await addAll(() => api.useSubflow(subflow_id, pid, wid, { version, ...place }));
      if (!added) return null;
      const [frame, ...inside] = added;
      patch(frame!.id, { displayed_name: name, direction: subflow.gui_meta?.direction });
      const copies = new Map(old.flatMap((n) => {
        const copy = inside.find((c) => c.origin_id === n.origin_id);
        return copy ? [[n.id, copy.id] as const] : [];
      }));
      // With the parameters that were changed there.
      for (const n of old) {
        const copy = inside.find((c) => c.id === copies.get(n.id));
        if (copy && JSON.stringify(copy.params) !== JSON.stringify(n.params)) patch(copy.id, { params: n.params ?? {} });
      }
      return { id: frame!.id, copies };
    },
    [addAll, current, patch, pid, wid],
  );

  const connect = useCallback(
    ({ source, sourcePort, target, input }: Connection, asMarkers = false) => {
      const node = current().find((n) => n.id === target);
      if (!node) return;
      patch(target, {
        in_ports: { ...node.in_ports, [input]: `${source}:${sourcePort}` },
        ...(isMarked(node, input) !== asMarkers && { marked_inputs: marking(node, input, asMarkers) }),
      });
    },
    [current, patch],
  );

  /** Draw a connection as a marker at each end, or as a cable. */
  const showAsMarkers = useCallback(
    ({ target, input }: Connection, on: boolean) => {
      const node = current().find((n) => n.id === target);
      if (node) patch(target, { marked_inputs: marking(node, input, on) });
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
    },
    [current, patch],
  );

  /** Show another set of ports. Cables move to the port with the same value, or are cut if there is none. */
  const setLayout = useCallback(
    (id: string, component: Component | undefined, side: "inputs" | "outputs", layout: number) => {
      const node = current().find((n) => n.id === id);
      if (!node) return;
      const all = connections(current());
      const marked = new Set(all.filter((c) => isMarked(current().find((n) => n.id === c.target), c.input)));
      const used = all.filter((c) => c.source === id);
      const before = {
        input_group: inputLayout(node, component),
        output_group: outputLayout(node, component, used.map((c) => c.sourcePort)),
      };
      const after = { ...before, [side === "inputs" ? "input_group" : "output_group"]: layout };
      if (side === "inputs") {
        // Splitting only X gives only X, so the outputs follow the inputs.
        const named = (g: number) => layouts(component, "inputs")[g]?.name;
        const outputs = layouts(component, "outputs");
        const matching = outputs.findIndex((g) => g.name === named(layout));
        if (matching >= 0) after.output_group = matching;
        else if (outputs[before.output_group]?.name === named(before.input_group)) after.output_group = 0;
      }
      const inputs = new Set(layouts(component, "inputs")[after.input_group]?.ports.map((p) => p.key));
      const cut = [
        ...all.filter((c) => c.target === id && !inputs.has(c.input)),
        ...used.filter((c) => !hasOutput(component, after.output_group, c.sourcePort)),
      ];
      patch(id, after);
      if (!cut.length) return;
      disconnect(cut);
      toast(`Removed ${cut.length} ${cut.length === 1 ? "cable" : "cables"} that had no matching port`, {
        action: {
          label: "Undo",
          run: () => {
            patch(id, before);
            cut.forEach((c) => connect(c, marked.has(c)));
          },
        },
      });
    },
    [connect, current, disconnect, patch, toast],
  );

  const remove = useCallback(
    (ids: string[]) => {
      const chosen = new Set(ids);
      // A subflow goes with everything in it.
      const gone = new Set(current().flatMap((n) => (chosen.has(n.id) || chosen.has(n.parent_id ?? "") ? n.id : [])));
      const deleted = current().filter((n) => gone.has(n.id));
      if (!deleted.length) return;
      const cut = connections(current()).filter((c) => gone.has(c.source) !== gone.has(c.target));
      const before = new Map(current().map((n) => [n.id, n]));
      for (const node of current()) {
        if (gone.has(node.id)) continue;
        const in_ports = withoutRefs(node.in_ports, gone);
        if (in_ports !== (node.in_ports ?? in_ports)) patch(node.id, { in_ports });
      }
      change((nodes) => nodes.filter((n) => !gone.has(n.id)));
      for (const id of ids) void save(() => api.deleteNode(id));

      async function undo() {
        // Deleted nodes cannot come back under their old id, so make equal ones.
        const renamed = new Map<string, string>();
        for (const node of deleted) {
          if (node.parent_id && gone.has(node.parent_id)) continue; // comes back with its subflow
          if (isSubflow(node)) {
            const place = { location_x: node.gui_meta?.location_x ?? 0, location_y: node.gui_meta?.location_y ?? 0 };
            const again = await addSubflowAgain(node, place, nodeTitle(node), deleted);
            again?.copies.forEach((copy, id) => renamed.set(id, copy));
            continue;
          }
          const copy = await add(() =>
            api.createNode(pid, wid, {
              node_name: node.node_name,
              params: node.params ?? {},
              displayed_name: node.gui_meta?.displayed_name ?? node.node_name,
              location_x: node.gui_meta?.location_x ?? 0,
              location_y: node.gui_meta?.location_y ?? 0,
              ...lookOf(node),
            }),
          );
          if (copy) renamed.set(node.id, copy.id);
        }
        const inner = cables(deleted).map((c) => c.real);
        for (const c of [...inner, ...cut]) {
          const again = { ...c, source: renamed.get(c.source) ?? c.source, target: renamed.get(c.target) ?? c.target };
          connect(again, isMarked(before.get(c.target), c.input));
        }
      }
      toast(ids.length === 1 ? `Deleted ${nodeTitle(deleted.find((n) => chosen.has(n.id))!)}` : `Deleted ${ids.length} nodes`, {
        action: { label: "Undo", run: () => void undo() },
      });
    },
    [add, addSubflowAgain, change, connect, current, patch, pid, save, toast, wid],
  );

  // ── Running ──
  const [run, setRun] = useState<Run | null>(null);
  const following = useRef<AbortController | null>(null);

  /** Resolves with how the run ended, or null if we stopped following it. */
  const follow = useCallback(
    async (runId: string): Promise<Run | null> => {
      following.current?.abort();
      const controller = new AbortController();
      following.current = controller;
      let finishedSteps = -1;
      let last: Run | null = null;
      try {
        await followRun(
          runId,
          (state) => {
            last = state;
            setRun(state);
            change((nodes) => withRun(nodes, state));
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
      if (controller.signal.aborted) {
        // Left before the run ended (another workflow, the project list): what is
        // kept of this workflow is out of date, so coming back must fetch it again.
        void queryClient.invalidateQueries({ queryKey: key, refetchType: "none" });
        void queryClient.invalidateQueries({ queryKey: ["results", wid], refetchType: "none" });
        return null;
      }
      await settled();
      void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["runs", wid] });
      void queryClient.invalidateQueries({ queryKey: ["saved"] });
      void refreshResults();
      return last;
    },
    [change, key, queryClient, refreshResults, settled, toast, wid],
  );

  const start = useCallback(
    async (nodeIds: string[] = []) => {
      await settled(); // run what is on the screen
      try {
        const { run_id } = await api.run(pid, wid, nodeIds);
        setRun({ id: run_id, status: "pending", error: null, steps: [] });
        const ended = await follow(run_id);
        if (ended?.status !== "completed" || ended.steps.length) return;
        // Nothing had to run. Keep showing what the run before it did, instead of "Reused" everywhere.
        setRun(run?.status === "completed" ? run : null);
        toast("Nothing to run: no node has changed since its last run.");
      } catch (e) {
        toast(errorText(e), { tone: "bad" });
      }
    },
    [follow, pid, run, settled, toast, wid],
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
    settled,
    patch, resetParams, add, addAll, addSubflowAgain, connect, disconnect, showAsMarkers, setLayout, remove, start, cancel,
    reload: async () => {
      await queryClient.invalidateQueries({ queryKey: key });
      await refreshResults();
    },
  };
}

export type WorkflowStore = ReturnType<typeof useWorkflow>;
