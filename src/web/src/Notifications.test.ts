import { afterEach, describe, expect, it, vi } from "vitest";
import { groupRuns, keepSeen, readSeen } from "./Notifications";
import { choosePlace, placeOf } from "./editor/RunPlace";
import type { Notice } from "./notices";

const failure = (id: string, error = "broken"): Notice => ({
  id, place: "here", project_id: "p", workflow_id: "w", status: "failed", node: "Load", error, failed: 1,
} as Notice);

describe("run notifications", () => {
  it("groups only consecutive identical failures in the same workflow and place", () => {
    const runs = [failure("1"), failure("2"), failure("3", "other"), failure("4")];
    expect(groupRuns(runs).map((group) => group.map((run) => run.id))).toEqual([["1", "2"], ["3"], ["4"]]);
    expect(groupRuns([failure("1"), { ...failure("2"), place: "there" }]).length).toBe(2);
  });
});

describe("blocked storage", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("keeps seen runs and run place in memory", () => {
    vi.stubGlobal("localStorage", { getItem: () => { throw Error("blocked"); }, setItem: () => { throw Error("blocked"); } });
    vi.stubGlobal("window", { dispatchEvent: () => true });
    keepSeen({ here: "now", there: "", ids: [] });
    expect(JSON.parse(readSeen()!).here).toBe("now");
    choosePlace("blocked-project", "there");
    expect(placeOf("blocked-project")).toBe("there");
  });
});
