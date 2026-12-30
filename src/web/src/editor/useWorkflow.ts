import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type ApiNode, type Component, type DataFile, filesNeeded, followRun, isActive, type NodePatch, type Params, type Run, type RunPlace, type Snapshot } from "../api";
import { useApi } from "../where";
import { Edits } from "../edits";
import {
  type Connection, connections, hasOutput, inputLayout, isMarked, layouts, lookOf, nodeTitle, outputLayout, savedName, whyNot, withoutRefs, withRun,
} from "../graph";
import { describeStep, patchesOf, possible, resultsChangedBy, reversed, type Shape, Steps } from "../steps";
import { pace } from "../pace";
import { useSyncOf } from "../Sync";
import { errorText, useToast } from "../ui";

export type SaveState = "saved" | "saving" | "failed";

/** Keep later edits behind a refused one, so retrying cannot overwrite a newer value. */
class SaveQueue {
  private tail: Promise<unknown> = Promise.resolve();
  private pending: (() => Promise<unknown>)[] = [];
  waiting = 0;
  error = "";

  get state(): SaveState {
    return this.failed ? "failed" : this.waiting ? "saving" : "saved";
  }

  get failed() {
    return this.pending.length > 0;
  }

  send<T>(request: () => Promise<T>, optimistic: boolean, report: (error: unknown) => void) {
    this.waiting++;
    const result = this.tail.then(async () => {
      try {
        if (!this.failed) return await request();
        if (optimistic) this.pending.push(request);
        else report(new Error("Resolve the unsaved changes first."));
      } catch (error) {
        if (optimistic) {
          this.error = errorText(error);
          this.pending.push(request);
        }
        report(error);
      } finally {
        this.waiting--;
      }
    });
    this.tail = result;
    return result;
  }

  async drain(edits: Edits) {
    do {
      edits.flush();
      await this.tail;
    } while (this.waiting || !edits.empty);
  }

  take() {
    return this.pending.splice(0);
  }
}

// A tab can be reopened while the cache still holds its unsaved nodes.
const saves = new WeakMap<object, SaveQueue>();

export function focusField(field: HTMLElement) {
  for (let parent = field.parentElement; parent; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) parent.open = true;
  }
  field.focus();
}

function applyPatch(node: ApiNode, patch: NodePatch): ApiNode {
  const { displayed_name, location_x, location_y, input_group, output_group, direction, input_order, output_order, marked_inputs, ...rest } =
    patch;
  const gui = Object.fromEntries(
    Object.entries({
      displayed_name, location_x, location_y, input_group, output_group, direction, input_order, output_order,
      marked_inputs,
    }).filter(([, v]) => v !== undefined),
  );
  const look = Object.fromEntries(Object.entries({ ...node.gui_meta, ...gui }).filter(([, v]) => v !== null));
  const rerun = rest.params !== undefined || rest.in_ports !== undefined;
  return {
    ...node,
    ...rest,
    gui_meta: look,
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
export function useWorkflow(pid: string, wid: string, place: RunPlace) {
  const api = useApi();
  const queryClient = useQueryClient();
  const toast = useToast();
  const key = useMemo(() => ["nodes", wid], [wid]);
  const made = useRef(0); // counts the edits
  const allSent = useRef<() => Promise<unknown>>(async () => {});
  const endStep = useRef(() => {}); // what others changed is no part of what is undone here
  const nodesQuery = useQuery({
    queryKey: key,
    // It can be asked for again at any time, when the server has something new. An answer from before an
    // edit would take that edit off the screen.
    queryFn: async ({ signal }) => {
      for (;;) {
        await allSent.current();
        if (queue.failed) return queryClient.getQueryData<ApiNode[]>(key) ?? [];
        const before = made.current;
        const nodes = await api.nodes(pid, wid);
        if (made.current === before) {
          endStep.current();
          return nodes;
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
        signal.throwIfAborted();
      }
    },
    staleTime: Infinity,
  });
  const queue = useMemo(() => {
    const query = queryClient.getQueryCache().find({ queryKey: key })!;
    const existing = saves.get(query);
    if (existing) return existing;
    const created = new SaveQueue();
    saves.set(query, created);
    return created;
  }, [key, queryClient]);
  const resultsQuery = useQuery({
    queryKey: ["results", wid, place],
    queryFn: () => api.results(pid, wid, place),
    refetchInterval: () => (place === "there" ? pace(15_000) : false), // another computer can run it too
  });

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
  const collected = useRef<Edits | null>(null); // edits that are not in the queue yet
  const [saveState, setSaveState] = useState<SaveState>(queue.state);
  const [invalidCount, setInvalidCount] = useState(0);
  const markInvalid = useCallback(() => {
    setInvalidCount((n) => n + 1);
    return () => setInvalidCount((n) => n - 1);
  }, []);

  const enqueue = useCallback(
    <T,>(request: () => Promise<T>, optimistic = true): Promise<T | undefined> => {
      made.current += 1;
      if (!queue.failed) setSaveState("saving");
      return queue.send(request, optimistic, (error) => {
        toast(`Not saved: ${errorText(error)}`, { tone: "bad" });
      }).finally(() => {
        if (queue.failed || collected.current?.empty) setSaveState(queue.state);
      });
    },
    [queue, toast],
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
    <T,>(request: () => Promise<T>, optimistic = true): Promise<T | undefined> => {
      edits.flush();
      return enqueue(request, optimistic);
    },
    [edits, enqueue],
  );
  const settled = useCallback(() => queue.drain(edits), [edits, queue]);
  allSent.current = settled;

  const ready = useCallback(async () => {
    await settled();
    const field = document.querySelector<HTMLElement>(".inspector [aria-invalid=true]");
    if (field) {
      focusField(field);
      return false;
    }
    if (queue.failed) {
      toast("Choose Not saved to retry or reload before continuing.", { tone: "bad" });
      return false;
    }
    return true;
  }, [queue, settled, toast]);

  useEffect(() => {
    collected.current = edits;
    if (queue.waiting) void settled().then(() => setSaveState(queue.state));
    const warn = (event: BeforeUnloadEvent) => {
      edits.flush();
      if (queue.waiting || queue.failed) event.preventDefault();
    };
    const hide = () => document.hidden && edits.flush();
    window.addEventListener("beforeunload", warn);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("visibilitychange", hide);
      edits.flush(); // another workflow is opened
    };
  }, [edits, queue, settled]);

  // ── Editing ──
  const inUse = useRef<Set<string> | "all">(new Set()); // what is being run; all of it until the server says
  /** Whether these can be changed now. A run works with its nodes as they were when it began. */
  const free = useCallback(
    (ids: Iterable<string>) => {
      const used = inUse.current;
      if (![...ids].some((id) => used === "all" || used.has(id))) return true;
      toast("This flow is running. Wait until it ends, or stop it, to change it.");
      return false;
    },
    [toast],
  );
  const [, showSteps] = useState(0);
  const steps = useMemo(() => new Steps(wid, current, () => showSteps((n) => n + 1)), [current, wid]);
  endStep.current = () => steps.close();
  const retry = async () => {
    await settled();
    for (const request of queue.take()) void enqueue(request);
    await settled();
    if (queue.failed) throw new Error("Changes are still unsaved.");
  };
  const discard = async () => {
    await settled();
    const before = made.current;
    const nodes = await api.nodes(pid, wid);
    if (before !== made.current) throw new Error("The workflow changed. Reload again.");
    queue.take();
    steps.clear();
    change(() => nodes);
    setSaveState("saved");
    void refreshResults();
  };
  const note = useCallback((): void => {
    steps.note();
  }, [steps]);

  /** Change a node, without it being a step to undo. */
  const put = useCallback(
    (id: string, values: NodePatch) => {
      change((nodes) => nodes.map((n) => (n.id === id ? applyPatch(n, values) : n)));
      if (!queue.failed) setSaveState("saving");
      made.current += 1;
      edits.add(id, values);
    },
    [change, edits, queue],
  );
  const patch = useCallback(
    (id: string, values: NodePatch) => {
      if ((values.params || values.in_ports) && !free([id])) return;
      note();
      put(id, values);
    },
    [free, note, put],
  );

  /** In a used subflow: make parameters that were changed here follow the subflow again. */
  const resetParams = useCallback(
    async (id: string, names: string[]) => {
      if (!free([id])) return;
      const node = await save(() => api.resetParams(id, names), false);
      if (!node) return;
      note();
      change((nodes) => nodes.map((n) => (n.id === id ? { ...n, params: node.params, status: node.status } : n)));
    },
    [change, free, note, save],
  );

  const adding = useRef(0);
  const addAll = useCallback(
    async (create: () => Promise<ApiNode[]>, before = note) => {
      adding.current += 1;
      const added = await save(create, false);
      adding.current -= 1;
      if (added) {
        before();
        change((nodes) => [...nodes, ...added]);
      }
      return added;
    },
    [change, note, save],
  );
  const add = useCallback(
    async (create: () => Promise<ApiNode>, before = note) => (await addAll(async () => [await create()], before))?.[0],
    [addAll, note],
  );

  /** Put the same version of a subflow in the workflow again; also gives the copy of each node in it. */
  const addSubflowAgain = useCallback(
    async (
      subflow: Shape,
      place: { location_x: number; location_y: number },
      name: string,
      nodes: Shape[] = current(),
      before = note,
    ) => {
      const { subflow_id, version } = subflow.params as { subflow_id: string; version: number };
      const old = nodes.filter((n) => n.parent_id === subflow.id);
      const added = await addAll(() => api.useSubflow(subflow_id, pid, wid, { version, ...place }), before);
      if (!added) return null;
      const [frame, ...inside] = added;
      put(frame!.id, { displayed_name: name, direction: subflow.gui_meta?.direction });
      const copies = new Map(old.flatMap((n) => {
        const copy = inside.find((c) => c.origin_id === n.origin_id);
        return copy ? [[n.id, copy.id] as const] : [];
      }));
      // With the parameters that were changed there.
      for (const n of old) {
        const copy = inside.find((c) => c.id === copies.get(n.id));
        if (copy && JSON.stringify(copy.params) !== JSON.stringify(n.params)) put(copy.id, { params: n.params ?? {} });
      }
      return { id: frame!.id, copies };
    },
    [addAll, current, note, pid, put, wid],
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
      if (!free(removed.map((c) => c.target))) return;
      for (const id of new Set(removed.map((c) => c.target))) {
        const inputs = new Set(removed.filter((c) => c.target === id).map((c) => c.input));
        const node = current().find((n) => n.id === id);
        if (!node) continue;
        patch(id, {
          in_ports: Object.fromEntries(Object.entries(node.in_ports ?? {}).filter(([k]) => !inputs.has(k))),
        });
      }
    },
    [current, free, patch],
  );

  /**
   * Give a Loader something else to load, of this kind. Cables that it does not fit are cut.
   * In a used subflow they are not the user's to cut: there the run says which output is gone.
   */
  const load = useCallback(
    (id: string, params: Params, kind?: string) => {
      const node = current().find((n) => n.id === id);
      if (!node || !free([id])) return;
      const after = current().map((n) => (n.id === id ? { ...n, params } : n));
      const components = new Map(queryClient.getQueryData<Component[]>(["components"])?.map((c) => [c.name, c]));
      const kinds = new Map(kind ? [[savedName(params), kind]] : []);
      const cut = node.parent_id
        ? []
        : connections(after).filter((c) => c.source === id && whyNot(after, components, c, kinds));
      const step = steps.note();
      patch(id, { params });
      if (!cut.length) return;
      disconnect(cut);
      toast(`Removed ${cut.length} ${cut.length === 1 ? "cable" : "cables"} ${cut.length === 1 ? "that does" : "that do"} not fit what it loads now`, {
        action: { label: "Undo", run: () => void travel.current("undo", step) },
      });
    },
    [current, disconnect, free, patch, queryClient, steps, toast],
  );

  /** Show another set of ports. Cables move to the port with the same value, or are cut if there is none. */
  const setLayout = useCallback(
    (id: string, component: Component | undefined, side: "inputs" | "outputs", layout: number) => {
      const node = current().find((n) => n.id === id);
      if (!node || !free([id])) return;
      const all = connections(current());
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
      const step = steps.note();
      patch(id, after);
      if (!cut.length) return;
      disconnect(cut);
      toast(`Removed ${cut.length} ${cut.length === 1 ? "cable" : "cables"} that had no matching port`, {
        action: { label: "Undo", run: () => void travel.current("undo", step) },
      });
    },
    [current, disconnect, free, patch, steps, toast],
  );

  /** Take nodes away, and the cables to them. A subflow goes with everything in it. */
  const erase = useCallback(
    (ids: string[]) => {
      const chosen = new Set(ids);
      const deleted = current().filter((n) => chosen.has(n.id) || chosen.has(n.parent_id ?? ""));
      const gone = new Set(deleted.map((n) => n.id));
      for (const node of current()) {
        if (gone.has(node.id)) continue;
        const in_ports = withoutRefs(node.in_ports, gone);
        if (in_ports !== (node.in_ports ?? in_ports)) put(node.id, { in_ports });
      }
      change((nodes) => nodes.filter((n) => !gone.has(n.id)));
      const cards = deleted.filter((n) => !gone.has(n.parent_id ?? ""));
      for (const { id } of cards) void save(() => api.deleteNode(id));
      return cards;
    },
    [change, current, put, save],
  );

  const remove = useCallback(
    (ids: string[]) => {
      if (!free(ids)) return;
      const step = steps.note();
      const deleted = erase(ids);
      if (!deleted.length) return;
      toast(deleted.length === 1 ? `Deleted ${nodeTitle(deleted[0]!)}` : `Deleted ${deleted.length} nodes`, {
        action: { label: "Undo", run: () => void travel.current("undo", step) },
      });
    },
    [erase, free, steps, toast],
  );

  /**
   * Make deleted nodes again. They cannot have their old ids, so it gives the new one of each; or null if one
   * could not be made.
   */
  const recreate = useCallback(
    async (nodes: Shape[]) => {
      const names = new Map<string, string>();
      const quietly = () => {};
      const giveUp = () => {
        erase([...names.values()]);
        return null;
      };
      const frames = new Set(nodes.filter((n) => n.node_name === "subflow").map((n) => n.id));
      for (const node of nodes) {
        if (frames.has(node.parent_id ?? "")) continue; // comes with its subflow
        const place = { location_x: node.gui_meta?.location_x ?? 0, location_y: node.gui_meta?.location_y ?? 0 };
        const name = node.gui_meta?.displayed_name ?? node.node_name;
        if (frames.has(node.id)) {
          const again = await addSubflowAgain(node, place, name, nodes, quietly);
          if (!again) return giveUp();
          names.set(node.id, again.id);
          again.copies.forEach((copy, id) => names.set(id, copy));
          continue;
        }
        const { node_name, params } = node;
        const copy = await add(
          () => api.createNode(pid, wid, { node_name, params: params ?? {}, displayed_name: name, ...place, ...lookOf(node) }),
          quietly,
        );
        if (!copy) return giveUp();
        names.set(node.id, copy.id);
      }
      // Now that all of them are there, their cables. Those inside a subflow came with it.
      const there = new Set(current().map((n) => n.id));
      for (const node of nodes) {
        const id = names.get(node.id);
        if (!id || (frames.has(node.parent_id ?? "") && node.node_name !== "subflow_input")) continue;
        const in_ports = Object.fromEntries(
          Object.entries(node.in_ports ?? {}).flatMap(([input, ref]) => {
            const [source = "", port] = ref.split(":");
            const now = names.get(source) ?? source;
            return there.has(now) ? [[input, `${now}:${port}`]] : [];
          }),
        );
        if (Object.keys(in_ports).length) put(id, { in_ports, marked_inputs: node.gui_meta?.marked_inputs ?? [] });
      }
      return names;
    },
    [add, addSubflowAgain, current, erase, pid, put, wid],
  );

  // ── Undo and redo ──
  const travelling = useRef(false);
  const later = useRef<["undo" | "redo", number?][]>([]); // asked for while a node was on its way back
  const travel = useRef<(way: "undo" | "redo", id?: number) => Promise<void>>(async () => {});
  travel.current = async (way, id) => {
    if (travelling.current) return void later.current.push([way, id]);
    travelling.current = true;
    try {
      if (adding.current) await settled(); // a node on its way is the last step
      steps.close();
      const next = id === undefined ? (way === "undo" ? steps.done : steps.undone).at(-1) : steps.find(id);
      if (next?.restored && run && isActive(run.status)) {
        toast(`Stop the run first: this would replace the nodes that are running.`);
        return;
      }
      if (next && !free(resultsChangedBy(next))) return;
      const moved = steps.move(way, id);
      if (!moved) return;
      const wanted = () => (way === "undo" ? reversed(steps.find(moved.id)!) : steps.find(moved.id)!);
      if (wanted().created.length) {
        const names = await recreate(wanted().created);
        if (!names) {
          // The message about it is on the screen, and it can be tried again.
          steps.move(way === "undo" ? "redo" : "undo", moved.id);
          return;
        }
        steps.rename(names);
      }
      const { edits: all, deleted } = wanted();
      const now = possible(all, current());
      for (const [node, values] of patchesOf(now, current())) put(node, values);
      erase(deleted.map((n) => n.id));
      if (moved.restored) {
        const { from, to } = moved.restored;
        void save(() => api.updateWorkflow(pid, wid, { current_version: way === "undo" ? from : to })).then(() =>
          queryClient.invalidateQueries({ queryKey: ["snapshots", wid] }),
        );
      }
      if (now.length === all.length) return;
      steps.narrow(moved.id, now);
      toast(
        now.length || moved.created.length || moved.deleted.length
          ? `Only part of this could be ${way === "undo" ? "undone" : "redone"}: the rest was changed since.`
          : `Couldn't ${way} this: it was changed since, maybe in another window.`,
      );
    } finally {
      travelling.current = false;
      const next = later.current.shift();
      if (next) void travel.current(...next);
    }
  };
  const undo = useCallback(() => void travel.current("undo"), []);
  const redo = useCallback(() => void travel.current("redo"), []);

  const replaceCanvas = async (name: string, to: number | null, replace: () => Promise<unknown>) => {
    await settled();
    if (queue.failed) throw new Error("Resolve the unsaved changes before replacing this workflow.");
    const from = (await api.snapshots(pid, wid)).find((s) => s.is_current)?.version ?? null;
    await replace();
    const nodes = await api.nodes(pid, wid);
    steps.close();
    const step = steps.note({ name, from, to });
    change(() => nodes);
    void queryClient.invalidateQueries({ queryKey: ["snapshots", wid] });
    await refreshResults();
    return step;
  };
  /** Put a saved version in the place of what is on the canvas. */
  const restore = async (version: Snapshot, name: string) =>
    void (await replaceCanvas(name, version.version, () => api.restoreSnapshot(pid, wid, version.id)));
  /** The same for a published version of an inference flow, with what was trained for it. */
  const openVersion = async (number: number) => {
    try {
      const step = await replaceCanvas(`version ${number}`, null, () => api.openInferenceVersion(pid, number));
      void queryClient.invalidateQueries({ queryKey: ["trained"] });
      toast(`Version ${number} is on the canvas`, {
        action: { label: "Undo", run: () => void travel.current("undo", step) },
      });
      return true;
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
      return false;
    }
  };
  const nameOf = (list: Steps["done"]) => (list.length ? describeStep(list.at(-1)!, nodesQuery.data ?? []) : null);

  // ── Running ──
  const [run, setRun] = useState<Run | null>(null);
  const following = useRef<AbortController | null>(null);

  /** Resolves with how the run ended, or null if we stopped following it. */
  const follow = useCallback(
    async (runId: string): Promise<Run | null> => {
      following.current?.abort();
      const controller = new AbortController();
      following.current = controller;
      void queryClient.invalidateQueries({ queryKey: ["recent-runs"] });
      let finishedSteps = -1;
      let last: Run | null = null;
      try {
        await followRun(
          runId,
          (state) => {
            last = state;
            inUse.current = new Set(isActive(state.status) ? state.node_ids : []);
            setRun(state);
            if (place === "here") change((nodes) => withRun(nodes, state));
            const done = state.steps.filter((s) => s.status !== "pending" && s.status !== "running").length;
            if (done !== finishedSteps) {
              finishedSteps = done;
              void refreshResults();
            }
          },
          controller.signal,
          place,
          api,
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
      void queryClient.invalidateQueries({ queryKey: ["recent-runs"] });
      void queryClient.invalidateQueries({ queryKey: ["saved"] });
      void refreshResults();
      return last;
    },
    [change, key, place, queryClient, refreshResults, settled, toast, wid],
  );

  /** Data that the server needs for a run, until the user agrees to send it. */
  const [asking, setAsking] = useState<{ files: DataFile[]; nodeIds: string[] } | null>(null);
  const [starting, setStarting] = useState(false);

  const watch = useCallback(
    async (run_id: string) => {
      inUse.current = "all";
      try {
        setRun({ id: run_id, status: "pending", error: null, node_ids: [], steps: [] });
        const ended = await follow(run_id);
        if (ended?.status !== "completed" || ended.steps.length) return;
        // Nothing had to run. Keep showing what the run before it did, instead of "Reused" everywhere.
        setRun(run?.status === "completed" ? run : null);
        toast("Nothing to run: no node has changed since its last run.");
      } catch (e) {
        toast(errorText(e), { tone: "bad" });
      } finally {
        if (inUse.current === "all") inUse.current = new Set();
      }
    },
    [follow, run, toast],
  );

  const start = useCallback(
    async (nodeIds: string[] = []) => {
      setStarting(true);
      if (!(await ready())) {
        setStarting(false);
        return;
      }
      inUse.current = "all";
      let id = "";
      try {
        id = (await api.run(pid, wid, nodeIds, place)).run_id;
      } catch (e) {
        inUse.current = new Set();
        const files = filesNeeded(e);
        if (files) setAsking({ files, nodeIds });
        else toast(errorText(e), { tone: "bad" });
      }
      setStarting(false);
      if (id) await watch(id);
    },
    [pid, place, ready, toast, watch, wid],
  );
  /** The same run again, now with the files. */
  const sendAndStart = async () => {
    if (!asking) return;
    if (!(await ready())) throw new Error("Check your changes before running.");
    const { run_id } = await api.run(pid, wid, asking.nodeIds, place, true);
    void watch(run_id);
  };

  const cancel = useCallback(async () => {
    if (!run) return;
    try {
      const { status } = await api.cancelRun(run.id, place);
      setRun((r) => r && { ...r, status });
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }, [place, run, toast]);

  // Pick up a run that was started earlier or in another window.
  useEffect(() => {
    let left = false;
    void api
      .runs(pid, wid, place)
      .then(([latest]) => {
        if (!left && latest && isActive(latest.status)) void follow(latest.id);
      })
      .catch(() => {});
    return () => {
      left = true;
      following.current?.abort();
      setRun(null);
    };
  }, [follow, pid, place, wid]);

  const locked = useMemo(() => new Set(run && isActive(run.status) ? run.node_ids : []), [run]);
  const results = useMemo(
    () => new Map((resultsQuery.data ?? []).map((r) => [r.node_id, r])),
    [resultsQuery.data],
  );

  // Once the server has an edit, it says which results are out of date.
  const synced = useSyncOf(pid)?.status === "synced";
  useEffect(() => {
    if (place === "there" && synced) void refreshResults();
  }, [place, refreshResults, synced]);

  // The nodes are the same on both sides. How far each one is, is not.
  const nodes = useMemo(() => {
    if (place === "here" || !nodesQuery.data) return nodesQuery.data;
    const there = nodesQuery.data.map((n) => ({ ...n, status: results.get(n.id)?.status ?? "pending" }));
    return run && isActive(run.status) ? withRun(there, run) : there;
  }, [nodesQuery.data, place, results, run]);

  return {
    pid, wid, place, results, run, saveState, nodes, starting, asking, sendAndStart,
    ready, retry, discard, saveError: queue.error, invalid: invalidCount > 0, markInvalid,
    resultsError: resultsQuery.error, loadingResults: resultsQuery.isFetching, refreshResults,
    stopAsking: () => setAsking(null),
    error: nodesQuery.error,
    running: run !== null && isActive(run.status),
    /** The nodes that cannot be changed while they are being run. `free` also says so on the screen. */
    locked, free,
    /** Resolves once every edit made so far has reached the server. */
    settled,
    patch, resetParams, add, addAll, addSubflowAgain, connect, disconnect, showAsMarkers, setLayout, load, remove, start, cancel,
    undo, redo, restore, openVersion,
    /** What undoing takes back and what redoing does again, or null. */
    undoable: nameOf(steps.done), redoable: nameOf(steps.undone),
    /** The server replaced nodes, so the steps made with the old ones are of no use. */
    reload: async () => {
      steps.clear();
      await queryClient.invalidateQueries({ queryKey: key });
      await refreshResults();
    },
  };
}

export type WorkflowStore = ReturnType<typeof useWorkflow>;
