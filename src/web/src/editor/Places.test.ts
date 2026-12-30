import { describe, expect, it } from "vitest";
import { folderReady, savedResultLabel } from "./Places";

const folder = { path: "C:\\old", parent: null, folders: [], files: [], places: [] };

describe("folder selection", () => {
  it("accepts only the loaded path, after loading succeeds", () => {
    expect(folderReady("C:\\old", folder, folder, false, null)).toBe(true);
    expect(folderReady("C:\\new", folder, folder, false, null)).toBe(false);
    expect(folderReady("C:\\old", folder, folder, true, null)).toBe(false);
    expect(folderReady("C:\\old", folder, undefined, false, null)).toBe(false);
    expect(folderReady("C:\\old", folder, folder, false, new Error())).toBe(false);
  });
});

describe("saved result status", () => {
  it("distinguishes loading, failure and an unavailable result", () => {
    expect(savedResultLabel(true, false)).toBe("Loading saved results...");
    expect(savedResultLabel(false, true)).toBe("Could not load saved results");
    expect(savedResultLabel(false, false)).toBe("Saved result unavailable");
  });
});
