import { expect, test } from "vitest";
import { allSeen, isNew, justEnded, type Notice, saysOf } from "./notices";

const run = (more: Partial<Notice> = {}): Notice => ({
  id: "r", status: "completed", project_id: "p", project: "Iris", kind: "project", workflow_id: "w", workflow: "W",
  created_at: "2026-01-01T10:00:00Z", started_at: "2026-01-01T10:00:00Z", finished_at: "2026-01-01T10:01:00Z",
  seconds: 60, to_run: 3, over: 3, failed: 0, node: null, progress: null, error: null, scores: [], place: "here", ...more,
});

test("a run says how it ended", () => {
  expect(saysOf(run())).toBe("Done");
  expect(saysOf(run({ scores: [{ node: "Evaluator", name: "accuracy", value: 0.878 }, { node: "E2", name: "f1", value: 0.87 }] })))
    .toBe("Accuracy 0.878, F1 0.87");
  const two = [{ node: "SVC", name: "accuracy", value: 0.9 }, { node: "Network", name: "accuracy", value: 0.95 }];
  expect(saysOf(run({ scores: two }))).toBe("SVC 0.9, Network 0.95");
  expect(saysOf(run({ status: "completed_with_errors", failed: 2, node: "SVC", error: "Error: X has NaN\nmore" })))
    .toBe("SVC failed (and 1 more): X has NaN");
  expect(saysOf(run({ status: "failed", error: "The run exceeded the time limit" }))).toBe("The run exceeded the time limit");
});

test("a run says what it is doing", () => {
  const progress = { done: 3, total: 10, epoch: 2, epochs: 5 };
  expect(saysOf(run({ status: "running", node: "Fitter", progress }))).toBe("Fitter: Epoch 2 of 5");
  expect(saysOf(run({ status: "running" }))).toBe("Running");
});

test("what ended after the last look is new, by the clock of its place", () => {
  const seen = allSeen([run()], { here: "", there: "", ids: [] });
  const later = "2026-01-01T10:02:00Z";
  expect(isNew(run(), seen)).toBe(false);
  expect(isNew(run({ finished_at: later }), seen)).toBe(true);
  expect(isNew(run({ finished_at: later, id: "x" }), { ...seen, ids: ["x"] })).toBe(false);
  expect(isNew(run({ place: "there" }), seen)).toBe(true);
  expect(isNew(run({ status: "running", finished_at: null }), seen)).toBe(false);
});

test("only long runs and failures interrupt", () => {
  const before = [run({ status: "running" })];
  expect(justEnded(before, [run()])).toHaveLength(1);
  expect(justEnded(before, [run({ seconds: 2 })])).toHaveLength(0);
  expect(justEnded(before, [run({ seconds: 2, status: "failed" })])).toHaveLength(1);
  expect(justEnded(before, [run({ status: "cancelled" })])).toHaveLength(0);
  expect(justEnded([], [run()])).toHaveLength(0);
});
