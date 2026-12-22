import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { ApiNode, NodePatch } from "./api";
import { describeStep, patchesOf, possible, reversed, Steps } from "./steps";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const node = (id: string, values: Partial<ApiNode> = {}) =>
  ({ id, node_name: "n", params: {}, in_ports: {}, gui_meta: { displayed_name: id }, ...values }) as ApiNode;

const memory = (limit = Infinity) => {
  const kept = new Map<string, string>();
  return {
    kept,
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => {
      if (value.length > limit) throw new Error("full");
      kept.set(key, value);
    },
    removeItem: (key: string) => void kept.delete(key),
  };
};

/** A workflow with its steps, and what the editor does with them. */
function workflow(nodes: ApiNode[], storage = memory()) {
  const read = (): ApiNode[] => w.nodes;
  const w = {
    nodes,
    steps: new Steps("w", read, () => {}, storage),
    put(id: string, { params, in_ports, ...gui }: NodePatch) {
      w.nodes = w.nodes.map((n) =>
        n.id === id ? { ...n, params: params ?? n.params, in_ports: in_ports ?? n.in_ports, gui_meta: { ...n.gui_meta, ...gui } as ApiNode["gui_meta"] } : n,
      );
    },
    edit(id: string, patch: NodePatch) {
      w.steps.note();
      w.put(id, patch);
    },
    go(way: "undo" | "redo", id?: number) {
      const step = w.steps.move(way, id)!;
      const { edits } = way === "undo" ? reversed(step) : step;
      const now = possible(edits, w.nodes);
      for (const [n, patch] of patchesOf(now, w.nodes)) w.put(n, patch);
      return edits.length - now.length;
    },
    get: (id: string) => w.nodes.find((n) => n.id === id)!,
    title: () => describeStep(w.steps.done.at(-1)!, w.nodes),
  };
  return w;
}

test("a change is taken back and made again, without touching the rest of the node", () => {
  const w = workflow([node("a", { params: { C: 1, max_iter: 5 } })]);
  w.edit("a", { params: { C: 2, max_iter: 5 } });
  vi.runAllTimers();
  expect(w.title()).toBe("Change C of a");
  w.edit("a", { direction: "down" });
  vi.runAllTimers();
  expect(w.title()).toBe("Turn a");
  w.go("undo");
  expect(w.get("a").gui_meta?.direction).toBeNull(); // it had none
  w.go("undo");
  expect(w.get("a").params).toEqual({ C: 1, max_iter: 5 });
  w.go("redo");
  expect(w.get("a").params).toEqual({ C: 2, max_iter: 5 });
  expect([w.steps.done.length, w.steps.undone.length]).toEqual([1, 1]);
  w.edit("a", { displayed_name: "A" }); // another way from here
  vi.runAllTimers();
  expect([w.steps.done.length, w.steps.undone.length]).toEqual([2, 0]);
});

test("changes made in one go are one step, and no change is none", () => {
  const w = workflow([node("a"), node("b", { in_ports: { X: "a:X" } }), node("c")]);
  w.edit("b", { in_ports: {} });
  w.edit("b", { location_x: 5 });
  w.edit("c", { location_x: 5 });
  vi.runAllTimers();
  w.edit("c", { location_x: 5 });
  vi.runAllTimers();
  expect(w.steps.done.length).toBe(1);
  w.go("undo");
  expect([w.get("b").in_ports, w.get("c").gui_meta?.location_x]).toEqual([{ X: "a:X" }, null]);
});

test("quick changes of one field are one step", () => {
  const w = workflow([node("a", { params: { C: 1 } })]);
  for (const C of [2, 3, 4]) {
    w.edit("a", { params: { C } });
    vi.advanceTimersByTime(500);
  }
  expect(w.steps.done.length).toBe(1);
  vi.advanceTimersByTime(1000);
  w.edit("a", { params: { C: 9 } });
  vi.runAllTimers();
  expect(w.steps.done.length).toBe(2);
  w.go("undo");
  w.go("undo");
  expect(w.get("a").params).toEqual({ C: 1 });
});

test("what was changed since is left alone", () => {
  const w = workflow([node("a", { params: { C: 1 } }), node("b", { in_ports: { X: "a:X", y: "a:y" } })]);
  w.edit("a", { params: { C: 2 } });
  vi.runAllTimers();
  w.put("a", { params: { C: 7 } }); // another window
  expect(w.go("undo")).toBe(1);
  expect(w.get("a").params).toEqual({ C: 7 });
  w.steps.narrow(w.steps.undone[0]!.id, []);
  expect(w.steps.undone).toEqual([]);

  w.edit("b", { in_ports: {} });
  vi.runAllTimers();
  expect(w.title()).toBe("Disconnect b");
  w.nodes = w.nodes.filter((n) => n.id !== "a");
  expect(w.go("undo")).toBe(2); // there is nothing to connect it to
});

test("added and deleted nodes are kept whole, and get their new ids everywhere", () => {
  const w = workflow([node("aaa")]);
  w.steps.note();
  w.nodes = [...w.nodes, node("bbb", { in_ports: { X: "aaa:X" } })];
  vi.runAllTimers();
  expect(w.title()).toBe("Add bbb");
  w.edit("bbb", { location_x: 3 });
  vi.runAllTimers();
  expect(w.title()).toBe("Move bbb");
  const id = w.steps.note();
  w.nodes = w.nodes.filter((n) => n.id !== "aaa");
  w.put("bbb", { in_ports: {} });
  vi.runAllTimers();
  expect(w.title()).toBe("Delete aaa");
  expect(w.steps.find(id)?.deleted[0]?.id).toBe("aaa");
  w.steps.rename(new Map([["aaa", "new"]]));
  expect(w.steps.find(id)?.edits).toEqual([{ id: "bbb", part: "in_ports", key: "X", from: "new:X" }]);
  expect(w.steps.done[0]?.created[0]?.in_ports).toEqual({ X: "new:X" });
});

test("restoring a version is a step that takes the whole canvas", () => {
  const w = workflow([node("aaa", { params: { C: 1 } })]);
  w.edit("aaa", { params: { C: 5 } });
  vi.runAllTimers();
  const id = w.steps.note({ name: "version 3", from: 2, to: 3 });
  w.nodes = [node("b", { params: { C: 3 } })];
  vi.runAllTimers();
  expect(w.title()).toBe("Restore version 3");
  const back = reversed(w.steps.find(id)!);
  expect([back.created.map((n) => n.params), back.deleted.map((n) => n.id)]).toEqual([[{ C: 5 }], ["b"]]);
  // What was done before it still works on the node that comes back.
  w.steps.move("undo");
  w.steps.rename(new Map([["aaa", "new"]]));
  w.nodes = [node("new", { params: { C: 5 } })];
  w.go("undo");
  expect(w.get("new").params).toEqual({ C: 1 });
  expect(w.steps.undone.map((s) => s.restored?.to)).toEqual([3, undefined]);
});

test("the steps outlive a reload, up to a hundred of them", () => {
  const storage = memory();
  const w = workflow([node("a", { params: { C: 0 } })], storage);
  for (let C = 1; C <= 120; C++) {
    w.edit("a", { params: { C } });
    vi.advanceTimersByTime(1500);
  }
  const again = workflow(w.nodes, storage);
  expect(again.steps.done.length).toBe(100);
  again.go("undo");
  expect(again.get("a").params).toEqual({ C: 119 });
  again.edit("a", { params: { C: 5 } });
  vi.runAllTimers();
  expect(new Set(again.steps.done.map((s) => s.id)).size).toBe(100); // ids go on from the kept ones
  again.steps.clear();
  expect(storage.kept.size).toBe(0);
  storage.setItem("aino.steps.w", "{broken");
  expect(workflow([], storage).steps.done).toEqual([]);
});

test("a full browser storage keeps the latest steps", () => {
  const storage = memory(700);
  const w = workflow([node("a", { params: { C: 0 } })], storage);
  for (let C = 1; C <= 20; C++) {
    w.edit("a", { params: { C } });
    vi.advanceTimersByTime(1500);
  }
  expect(w.steps.done.length).toBe(20);
  const kept = workflow(w.nodes, storage).steps.done;
  expect(kept.length).toBeGreaterThan(0);
  expect(kept.at(-1)).toEqual(w.steps.done.at(-1));
});
