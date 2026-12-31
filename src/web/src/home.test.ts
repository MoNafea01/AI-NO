import { describe, expect, it } from "vitest";
import { oldListLink } from "./HomePage";
import { statusOf } from "./Projects";
import { railCollapsed } from "./Shell";

describe("the home page and the shell", () => {
  it("sends old filtered links to the list", () => {
    expect(oldListLink("?models=SVC")).toBe("/projects?models=SVC");
    expect(oldListLink("?datasets=iris")).toBe("/projects?datasets=iris");
    expect(oldListLink("")).toBeNull();
    expect(oldListLink("?x=1")).toBeNull();
  });

  it("says whether a project has run", () => {
    const node = (status: "pending" | "completed" | "failed", parent_id: string | null = null) => ({ status, parent_id });
    expect(statusOf([]).text).toBe("Not run");
    expect(statusOf([node("completed"), node("pending")]).text).toBe("Not run");
    expect(statusOf([node("completed"), node("completed")]).text).toBe("Done");
    expect(statusOf([node("failed"), node("completed")]).text).toBe("1 problem");
    expect(statusOf([node("failed"), node("failed")]).text).toBe("2 problems");
  });

  it("keeps the rail as last chosen, and narrow on a tablet", () => {
    expect(railCollapsed(null, true)).toBe(true);
    expect(railCollapsed(null, false)).toBe(false);
    expect(railCollapsed("open", true)).toBe(false);
    expect(railCollapsed("collapsed", false)).toBe(true);
  });
});
