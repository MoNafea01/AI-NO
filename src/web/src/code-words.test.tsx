import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, test } from "vitest";
import type { ApiNode } from "./api";
import { Line, Tiles } from "./editor/Monitoring";
import { realConnection } from "./graph";
import { setLanguage } from "./i18n";
import { exampleOf } from "./requests";

// Words that code reads, such as the name of a port, look like text but are the same in every language.
beforeEach(() => setLanguage("ar"));
afterEach(() => setLanguage("en"));

test("a cable to or from a subflow keeps the name of its port", () => {
  const nodes = [{ id: "s", node_name: "subflow" }, { id: "a", node_name: "svc" }] as ApiNode[];
  expect(realConnection(nodes, { source: "a", sourcePort: "model", target: "s", input: "in" })).toEqual(
    { source: "a", sourcePort: "model", target: "in", input: "Value" });
  expect(realConnection(nodes, { source: "s", sourcePort: "out", target: "a", input: "X" })).toEqual(
    { source: "out", sourcePort: "Value", target: "a", input: "X" });
});

test("a missing value is None in Python", () => {
  expect(exampleOf("Python", "http://a", [{ name: "x", type: "number" }], [null])).toContain('"x": None,');
});

test("the line of a chart fills its space", () => {
  expect(renderToStaticMarkup(<Line values={[1, 2]} place={(v) => v} />)).toContain('preserveAspectRatio="none"');
});

test("the times of an endpoint are rounded", () => {
  const total = { requests: 5, rows: 5, failed: 0, usual_ms: 1.395964576914472, slow_ms: 7.055861472916946, sure: null };
  const html = renderToStaticMarkup(<Tiles total={total as never} />);
  expect(html).toContain("1.4");
  expect(html).not.toContain("1.39");
});
