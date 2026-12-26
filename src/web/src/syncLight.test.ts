import { expect, test } from "vitest";
import type { Sync, SyncedProject } from "./api";
import { lightOf } from "./syncLight";

const sync = (error: string | null, ...states: SyncedProject["status"][]): Sync => ({
  signed_in: true,
  error,
  version: 0,
  coming: 0,
  elsewhere: [], only_here: [], sync_new: false, server_compute: null, server_runs: false, server_serves: false,
  projects: states.map((status, i) => ({ id: String(i), status, problem: null, needed: false, received: 0 })),
});

test("the light shows what matters most", () => {
  expect(lightOf(null, sync(null, "changed", "waiting"), true)).toEqual({ kind: "off", text: "Working offline" });
  expect(lightOf(true, undefined)).toEqual({ kind: "good", text: "Connected" });
  expect(lightOf(true, sync(null))).toEqual({ kind: "good", text: "Connected" });
  expect(lightOf(true, sync(null, "synced", "synced"))).toEqual({ kind: "good", text: "Synced" });
  expect(lightOf(true, sync(null, "synced", "waiting"))).toEqual({ kind: "away", text: "Syncing…" });
  expect(lightOf(true, sync(null, "synced", "waiting", "waiting"))).toEqual({ kind: "away", text: "1 of 3 synced…" });
  expect(lightOf(true, { ...sync(null, "synced"), coming: 2 })).toEqual({ kind: "away", text: "1 of 3 synced…" });
  expect(lightOf(true, sync("The server can't be reached", "waiting"))).toEqual({ kind: "away", text: "Offline" });
  expect(lightOf(false, sync(null, "synced"))).toEqual({ kind: "away", text: "Offline" });
  expect(lightOf(false, sync(null, "waiting", "changed"))).toEqual({ kind: "bad", text: "1 project needs you" });
  expect(lightOf(true, sync(null, "other_account", "deleted"))).toEqual({ kind: "bad", text: "2 projects need you" });
});
