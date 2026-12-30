import { describe, expect, it } from "vitest";
import { nextTab } from "../ui";

describe("tab keyboard navigation", () => {
  it("wraps in both directions and respects RTL", () => {
    expect(nextTab("ArrowRight", 2, 3)).toBe(0);
    expect(nextTab("ArrowLeft", 0, 3)).toBe(2);
    expect(nextTab("ArrowRight", 0, 3, true)).toBe(2);
    expect(nextTab("ArrowLeft", 2, 3, true)).toBe(0);
  });
  it("supports Home and End without intercepting other keys", () => {
    expect(nextTab("Home", 1, 3)).toBe(0);
    expect(nextTab("End", 1, 3)).toBe(2);
    expect(nextTab("Tab", 1, 3)).toBeNull();
  });
});
