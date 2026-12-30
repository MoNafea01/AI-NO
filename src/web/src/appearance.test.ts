import { beforeEach, expect, test, vi } from "vitest";
import { contrast, hardToSee, parseColours, textOn, tokens } from "./colours";

const server = { copy: { appearance: {} as unknown, updated_at: null as string | null }, down: false };
vi.mock("./api", () => ({
  api: {
    preferences: async () => {
      if (server.down) throw new Error("down");
      return server.copy;
    },
    savePreferences: async (body: typeof server.copy) => {
      if (server.down) throw new Error("down");
      if (server.copy.updated_at && server.copy.updated_at >= body.updated_at!) return server.copy;
      return (server.copy = structuredClone(body));
    },
  },
}));

const store = new Map<string, string>();
/** A freshly opened page of a browser with this in its storage. */
async function open(saved?: unknown) {
  if (saved !== undefined) store.set("aino.appearance", JSON.stringify(saved));
  vi.resetModules();
  return import("./appearance");
}
const kept = () => JSON.parse(store.get("aino.appearance")!);

beforeEach(() => {
  store.clear();
  Object.assign(server, { copy: { appearance: {}, updated_at: null }, down: false });
  const style = Object.assign([], { setProperty() {}, removeProperty() {} });
  vi.stubGlobal("document", { documentElement: { dataset: {}, style } });
  vi.stubGlobal("window", { matchMedia: () => ({ matches: false }) });
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  });
});

test("a saved look is used, and anything missing, unknown or damaged falls back", async () => {
  const { parseAppearance } = await open();
  const usual = { theme: "bench", mode: "system", colours: {}, language: "en" };
  expect(parseAppearance({ theme: "circuit", mode: "dark" })).toEqual({ theme: "circuit", mode: "dark", colours: {}, language: "en" });
  expect(parseAppearance({ theme: "gone", mode: "dark", colours: 3 })).toEqual({ ...usual, mode: "dark" });
  for (const saved of [null, undefined, 3, "dark", []]) expect(parseAppearance(saved)).toEqual(usual);
  const colours = { metro: { dark: { primary: "#ff0000", bar: "red; background: url(//x)" } }, gone: { dark: {} } };
  expect(parseAppearance({ colours }).colours).toEqual({ metro: { dark: { primary: "#ff0000" } } });
});

test("clearing the browser brings the look back from the account", async () => {
  const before = await open();
  before.setAppearance({ theme: "metro", mode: "dark" });
  before.setColour("primary", "#aa0055");
  await before.sendAppearance();
  store.clear();
  const after = await open();
  await after.syncAppearance();
  expect(kept()).toMatchObject({ theme: "metro", colours: { metro: { dark: { primary: "#aa0055" } } } });
});

test("the newer copy wins, in both directions", async () => {
  const old = "2026-01-01T00:00:00.000Z";
  server.copy = { appearance: { theme: "circuit" }, updated_at: "2026-02-01T00:00:00.000Z" };
  await (await open({ theme: "metro", mode: "light", updatedAt: old })).syncAppearance();
  expect(kept().theme).toBe("circuit");

  server.copy = { appearance: { theme: "circuit" }, updated_at: old };
  await (await open({ theme: "metro", mode: "light", updatedAt: "2026-03-01T00:00:00.000Z" })).syncAppearance();
  expect(server.copy.appearance).toMatchObject({ theme: "metro" });
});

test("a change made while the server is away is sent later", async () => {
  const page = await open();
  server.down = true;
  page.setAppearance({ theme: "circuit" });
  await page.sendAppearance();
  expect(server.copy.updated_at).toBeNull();
  server.down = false;
  await page.syncAppearance();
  expect(server.copy.appearance).toMatchObject({ theme: "circuit" });
});

test("a computer with a slow clock can still change its look", async () => {
  server.copy = { appearance: { theme: "circuit" }, updated_at: "2999-01-01T00:00:00.000Z" };
  const page = await open();
  await page.syncAppearance();
  page.setAppearance({ theme: "metro" });
  await page.sendAppearance();
  expect(kept().theme).toBe("metro");
  expect(server.copy.appearance).toMatchObject({ theme: "metro" });
});

test("one account's look is not given to the next", async () => {
  const page = await open({ theme: "metro", mode: "light", updatedAt: "2026-01-01T00:00:00.000Z" });
  page.forgetAccount();
  await (await open()).syncAppearance();
  expect(server.copy.updated_at).toBeNull();
});

test("text stays readable on any colour", () => {
  for (const colour of ["#ffffff", "#000000", "#777777", "#ffd02e", "#2350e0", "#e11d48"]) {
    expect(contrast(colour, textOn(colour))).toBeGreaterThan(4.2);
  }
  expect(tokens({ data: "#ffee00" }, "circuit")["--on-data"]).toBe(textOn("#ffee00"));
  expect(tokens({ done: "#ffee00" }, "circuit")["--on-done"]).toBe(textOn("#ffee00"));
  expect(tokens({}, "bench")).toEqual({});
  expect(hardToSee("data", "#ffee00", false)).toContain("darker");
  expect(hardToSee("data", "#ffee00", true)).toBeUndefined();
  // A line is judged against the user's own canvas and nodes, not the theme's.
  expect(hardToSee("data", "#2350e0", false)).toBeUndefined();
  expect(hardToSee("data", "#2350e0", false, { stage: "#101115" })).toContain("lighter");
  expect(hardToSee("panel", "#777777", false)).toBeDefined();
  expect(hardToSee("panel", "#17231f", false)).toBeUndefined();
  expect(parseColours({ primary: "#ABCDEF", accent: "blue", other: "#000000" })).toEqual({ primary: "#ABCDEF" });
});

test("each part is coloured apart, with light or dark text to suit it", () => {
  const top = tokens({ bar: "#102030" }, "bench");
  expect(top).not.toHaveProperty("--flow-bar"); // themes.css makes it follow the top bar
  const both = tokens({ bar: "#102030", "flow-bar": "#ffee00" }, "bench");
  expect(both).toMatchObject({ "--on-bar": "#ffffff", "--flow-bar": "#ffee00", "--on-flow-bar": textOn("#ffee00") });
  expect(tokens({ panel: "#102030", node: "#fafafa", stage: "#000000" }, "metro")).toMatchObject({
    "--panel-scheme": "dark",
    "--node-scheme": "light",
    "--stage-scheme": "dark",
  });
});
