import { describe, expect, it } from "vitest";
import type { Run } from "./api";
import { doing, leftText, runningSteps, timeText } from "./graph";

describe("times", () => {
  it("are short", () => {
    const texts = [0, 0.02, 0.44, 9.96, 59.6, 60, 185, 3600, 4800].map(timeText);
    expect(texts).toEqual(["0 s", "<0.1 s", "0.4 s", "10 s", "1 min", "1 min", "3 min 5 s", "1 h", "1 h 20 min"]);
  });
});

it("says about how long is left", () => {
  expect([2, 41, 100, 3700].map(leftText)).toEqual(["A few seconds", "About 50 s", "About 2 min", "About 1 h 2 min"]);
});

describe("what a running node does", () => {
  it("is said if it can tell", () => {
    expect(doing(null)).toBe("");
    expect(doing({ done: 30, total: 100, epoch: 3, epochs: 10 })).toBe("Epoch 3 of 10");
    expect(doing({ done: 1280, total: 10282, unit: "images" })).toBe("1,280 of 10,282 images");
  });
  it("ends with its run", () => {
    const run: Run = {
      id: "r", status: "running", error: null, node_ids: ["a", "b"],
      steps: [{ node_id: "a", status: "completed", error: null }, { node_id: "b", status: "pending", error: null }],
    };
    expect([...runningSteps(run).keys()]).toEqual(["b"]);
    expect(runningSteps({ ...run, status: "failed" }).size).toBe(0);
  });
});
