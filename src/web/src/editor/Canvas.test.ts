import { describe, expect, it } from "vitest";
import { canvasView, portOptions } from "./Canvas";
import type { CardNode } from "./NodeCard";

describe("canvas view", () => {
  const graph = Object.freeze({ x: -300, y: -40, width: 1840, height: 770 });

  it.each([[360, 602], [390, 318], [768, 932], [1048, 628], [1208, 808]])(
    "keeps the whole graph between the controls at %i × %i", (width, height) => {
      const { x, y, zoom } = canvasView(graph, width, height);
      expect(x + graph.x * zoom).toBeGreaterThanOrEqual(23.99);
      expect(x + (graph.x + graph.width) * zoom).toBeLessThanOrEqual(width - 23.99);
      expect(y + graph.y * zoom).toBeGreaterThanOrEqual(71.99);
      expect(y + (graph.y + graph.height) * zoom).toBeLessThanOrEqual(height - 71.99);
    },
  );

  it("fits below one fifth and refits when the inspector takes space", () => {
    expect(canvasView(graph, 360, 602).zoom).toBeLessThan(0.2);
    expect(canvasView(graph, 878, 808).zoom).toBeLessThan(canvasView(graph, 1208, 808).zoom);
  });

  it("centres a distant card at reading size without changing its coordinates", () => {
    const card = Object.freeze({ x: 9800, y: -9900, width: 220, height: 180 });
    expect(canvasView(card, 360, 602, true)).toEqual({ x: -9730, y: 10111, zoom: 1 });
    expect(canvasView(card, 360, 270, true).zoom).toBe(0.9);
  });
});

it("distinguishes ports on identically named cards and keeps the actual keys", () => {
  const cards = ["first", "second"].map((id) => ({
    id, data: { title: "Train", inputs: [{ key: "a:b", name: "training_data", carries: "data" }] },
  })) as CardNode[];
  const options = portOptions(cards, "inputs");
  expect(options.map((p) => p.label)).toEqual(["1. Train — Training data", "2. Train — Training data"]);
  expect(options[0]!.value).not.toBe(options[1]!.value);
  expect(options[1]).toMatchObject({ id: "second", key: "a:b" });
});
