import { msg } from "./i18n";
import type { ApiNode, NodePatch } from "./api";
import { nodeTitle, portLabel } from "./graph";

/** What a person can change of a node. Its status and results are not part of it. */
export type Shape = Pick<ApiNode, "id" | "node_name" | "params" | "in_ports" | "gui_meta" | "parent_id" | "origin_id">;
type Part = "params" | "in_ports" | "gui_meta";

/** One value of one node. It was, or is, not there if `from` or `to` is missing. */
interface Edit {
  id: string;
  part: Part;
  key: string;
  from?: unknown;
  to?: unknown;
}

/** A saved version that took the place of the canvas, and which version was the current one before and after. */
export interface Restored {
  name: string;
  from: number | null;
  /** Null for a published version of an inference flow, which is none of the saved ones. */
  to: number | null;
}

/** Something that was done, with what is needed to take it back and to do it again. */
export interface Step {
  id: number;
  at: number;
  created: Shape[];
  deleted: Shape[];
  edits: Edit[];
  restored?: Restored;
}

const LOOKS = [
  "displayed_name", "location_x", "location_y", "input_group", "output_group", "direction", "input_order",
  "output_order", "marked_inputs",
];
const LIMIT = 100;
/** Changes of one field that follow each other this fast are one step. */
const TYPING = 1000;

const shape = ({ id, node_name, params, in_ports, gui_meta, parent_id, origin_id }: ApiNode): Shape => ({
  id, node_name, params, in_ports, gui_meta, parent_id, origin_id,
});
const valueOf = (node: Shape, part: Part, key: string): unknown =>
  (node[part] as Record<string, unknown> | null | undefined)?.[key] ?? undefined;
const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

export function editsBetween(before: Shape, after: Shape): Edit[] {
  const parts: [Part, Iterable<string>][] = [
    ["params", new Set([...Object.keys(before.params ?? {}), ...Object.keys(after.params ?? {})])],
    ["in_ports", new Set([...Object.keys(before.in_ports ?? {}), ...Object.keys(after.in_ports ?? {})])],
    ["gui_meta", LOOKS],
  ];
  return parts.flatMap(([part, keys]) =>
    [...keys].flatMap((key) => {
      const [from, to] = [valueOf(before, part, key), valueOf(after, part, key)];
      return same(from, to) ? [] : [{ id: after.id, part, key, from, to }];
    }),
  );
}

export function stepBetween(before: ApiNode[], after: ApiNode[]): Omit<Step, "id" | "at"> | null {
  const old = new Map(before.map((n) => [n.id, n]));
  const now = new Set(after.map((n) => n.id));
  const step = {
    created: after.filter((n) => !old.has(n.id)).map(shape),
    deleted: before.filter((n) => !now.has(n.id)).map(shape),
    edits: after.flatMap((n) => {
      const was = old.get(n.id);
      return was && was !== n ? editsBetween(was, n) : [];
    }),
  };
  return step.created.length || step.deleted.length || step.edits.length ? step : null;
}

export const reversed = (step: Step): Step => ({
  ...step,
  created: step.deleted,
  deleted: step.created,
  edits: step.edits.map(({ from, to, ...edit }) => ({ ...edit, from: to, to: from })),
});

/**
 * The edits that can be made now. A value that is no longer what the step found was changed since, here or
 * in another window, and must not be lost; and a cable needs the node it comes from.
 */
export function possible(edits: Edit[], nodes: Shape[]): Edit[] {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  return edits.filter(({ id, part, key, from, to }) => {
    const node = byId.get(id);
    return node && same(valueOf(node, part, key), from) &&
      (part !== "in_ports" || to === undefined || byId.has(String(to).split(":")[0]!));
  });
}

/** What to save of each node to make the edits. */
export function patchesOf(edits: Edit[], nodes: Shape[]): Map<string, NodePatch> {
  const patches = new Map<string, Record<string, unknown>>();
  for (const { id, part, key, to } of edits) {
    const patch = patches.get(id) ?? {};
    patches.set(id, patch);
    if (part === "gui_meta") {
      patch[key] = to ?? null;
      continue;
    }
    // These two are saved as a whole.
    const { [key]: _was, ...others } = (patch[part] ?? nodes.find((n) => n.id === id)?.[part] ?? {}) as Record<string, unknown>;
    patch[part] = to === undefined ? others : { ...others, [key]: to };
  }
  return patches as Map<string, NodePatch>;
}

/** The nodes whose results undoing or redoing the step would make out of date, or take away. */
export const resultsChangedBy = ({ created, deleted, edits }: Step): string[] => [
  ...[...created, ...deleted].map((n) => n.id),
  ...edits.filter((e) => e.part !== "gui_meta").map((e) => e.id),
];

/** Says what a step did, as in "Move Split". */
export function describeStep({ created, deleted, edits, restored }: Step, nodes: Shape[]): string {
  if (restored) return msg.steps.restore(restored.name);
  const name = (all: Shape[]) => (all.length === 1 ? nodeTitle(all[0] as ApiNode) : msg.steps.nodes(all.length));
  const cards = (all: Shape[]) => all.filter((n) => !all.some((frame) => frame.id === n.parent_id));
  if (deleted.length) return msg.steps.deleteText(name(cards(deleted)));
  if (created.length) return msg.steps.add(name(cards(created)));
  const ids = new Set(edits.map((e) => e.id));
  const what = name(nodes.filter((n) => ids.has(n.id)));
  const all = (test: (edit: Edit) => boolean) => edits.every(test);
  if (all((e) => e.key.startsWith("location_"))) return msg.steps.move(what);
  if (all((e) => e.key === "displayed_name")) return msg.steps.rename(what);
  if (all((e) => e.key === "direction")) return msg.steps.turn(what);
  if (all((e) => e.part === "params")) {
    return edits.length === 1 ? msg.steps.changeOf(portLabel(edits[0]!.key), what) : msg.steps.changeParametersOf(what);
  }
  const cabled = edits.filter((e) => e.part === "in_ports");
  if (cabled.length && all((e) => e.part === "in_ports" || e.key === "marked_inputs")) {
    if (cabled.every((e) => e.from === undefined)) return msg.steps.connect(what);
    if (cabled.every((e) => e.to === undefined)) return msg.steps.disconnect(what);
    return msg.steps.changeTheCablesOf(what);
  }
  return msg.steps.changeThePortsOf(what);
}

const isField = ({ part, key }: Edit) => part === "params" || key === "displayed_name";

/**
 * The steps of one workflow that can be undone and redone. They are kept in the tab (`sessionStorage`), so they
 * outlive a reload, and two tabs with the same workflow do not mix theirs up.
 *
 * `note()` goes before a change. All that changes until the browser is free again is one step, so deleting a node
 * and the cables of others to it is one, whoever makes the changes.
 */
export class Steps {
  done: Step[] = [];
  undone: Step[] = [];
  private open: { id: number; nodes: ApiNode[]; restored?: Restored } | null = null;
  private last = 0;
  private readonly key: string;

  constructor(
    wid: string,
    private read: () => ApiNode[],
    private changed: () => void,
    private storage: Pick<Storage, "getItem" | "setItem" | "removeItem"> = sessionStorage,
  ) {
    this.key = `aino.steps.${wid}`;
    try {
      const kept = JSON.parse(storage.getItem(this.key) ?? "null") as { done: Step[]; undone: Step[] } | null;
      if (kept) [this.done, this.undone] = [kept.done, kept.undone];
    } catch {
      // Without them there is only nothing to undo.
    }
    this.last = Math.max(0, ...[...this.done, ...this.undone].map((s) => s.id));
  }

  /** Something is about to change. Gives the id of the step it will be in. */
  note(restored?: Restored): number {
    if (!this.open) {
      this.last += 1;
      this.open = { id: this.last, nodes: this.read(), restored };
      setTimeout(() => this.close());
    }
    return this.open.id;
  }

  close(): void {
    if (!this.open) return;
    const { id, nodes, restored } = this.open;
    this.open = null;
    const found = stepBetween(nodes, this.read());
    if (!found) return;
    const step: Step = { id, at: Date.now(), ...found, restored };
    const before = this.done.at(-1);
    const [a, b] = [before?.edits[0], step.edits[0]];
    const typing =
      before && a && b && !this.undone.length && step.at - before.at < TYPING &&
      [before, step].every((s) => s.edits.length === 1 && !s.created.length && !s.deleted.length) &&
      a.id === b.id && a.part === b.part && a.key === b.key && isField(b);
    if (typing) {
      this.done.pop();
      step.edits = same(a.from, b.to) ? [] : [{ ...b, from: a.from }];
    }
    if (step.edits.length || step.created.length || step.deleted.length) this.done.push(step);
    this.done = this.done.slice(-LIMIT);
    this.undone = [];
    this.keep();
  }

  /** Move a step (the last one, unless told which) from done to undone, or back. */
  move(way: "undo" | "redo", id?: number): Step | undefined {
    const [from, to] = way === "undo" ? [this.done, this.undone] : [this.undone, this.done];
    const at = id === undefined ? from.length - 1 : from.findIndex((s) => s.id === id);
    const [step] = at < 0 ? [] : from.splice(at, 1);
    if (step) to.push(step);
    this.keep();
    return step;
  }

  /** Only this much of the step was undone or redone; nothing of it removes it. */
  narrow(id: number, edits: Edit[]): void {
    for (const steps of [this.done, this.undone]) {
      const at = steps.findIndex((s) => s.id === id);
      if (at < 0) continue;
      const step = steps[at]!;
      step.edits = step.edits.filter((e) => edits.some((k) => k.id === e.id && k.part === e.part && k.key === e.key));
      if (!step.edits.length && !step.created.length && !step.deleted.length) steps.splice(at, 1);
    }
    this.keep();
  }

  /** Nodes came back under other ids. */
  rename(names: Map<string, string>): void {
    if (!names.size) return;
    // An id is found nowhere else, so it can be replaced in the text.
    let text = JSON.stringify([this.done, this.undone]);
    for (const [old, now] of names) text = text.replaceAll(old, now);
    [this.done, this.undone] = JSON.parse(text) as [Step[], Step[]];
    this.keep();
  }

  find(id: number): Step | undefined {
    return [...this.done, ...this.undone].find((s) => s.id === id);
  }

  clear(): void {
    this.open = null;
    [this.done, this.undone] = [[], []];
    this.keep();
  }

  private keep(): void {
    this.changed();
    if (!this.done.length && !this.undone.length) return this.storage.removeItem(this.key);
    // The browser gives a few megabytes. If they are full, the oldest steps are kept only until a reload.
    for (let done = this.done; ; done = done.slice(Math.ceil(done.length / 2))) {
      try {
        return this.storage.setItem(this.key, JSON.stringify({ done, undone: this.undone }));
      } catch {
        if (!done.length) return this.storage.removeItem(this.key);
      }
    }
  }
}
