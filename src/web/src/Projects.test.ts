import { describe, expect, it } from "vitest";
import { datasetLabel, defaultView } from "./Projects";

describe("project list presentation", () => {
  it("uses a compact list on narrow screens by default", () => {
    expect(defaultView(true)).toBe("list");
    expect(defaultView(false)).toBe("cards");
  });

  it("shows example dataset names without changing unknown names", () => {
    expect(datasetLabel("iris")).toBe("Iris flowers");
    expect(datasetLabel("fashion_mnist")).toBe("Fashion-MNIST");
    expect(datasetLabel("other_data")).toBe("other_data");
  });
});
