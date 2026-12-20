import { expect, test } from "vitest";
import { type ApiNode, type Component, readEvents } from "./api";
import {
  canConnect, connections, downstream, inputPorts, missingInputs, outdated, outputAt, outputPorts,
  parseParam, withoutRefs,
} from "./graph";

const component = (name: string, inputs: string[][], outputs: string[][]): Component => {
  const groups = (all: string[][]) =>
    all.map((ports) => ({
      name: "",
      ports: ports.map((p) => ({ name: p.split("/")[0]!, type: p.split("/")[1]! })),
    }));
  return {
    id: 0, name, displayed_name: name, description: "", category_name: "", order: 0, params: null,
    inputs: groups(inputs), outputs: groups(outputs),
  };
};
const node = (id: string, node_name: string, in_ports = {}, status = "completed") =>
  ({ id, node_name, in_ports, out_ports: {}, status, params: {} }) as unknown as ApiNode;

const loader = component("data_loader", [], [["X/data", "y/data"], ["X/data"], ["y/data"]]);
const model = component("ridge", [], [["model/node"]]);
const fit = component("model_fitter", [["Model/node", "X/data", "y/data"]],
  [["fitted_model/node"], ["Fitted Model/node", "X/data", "y/data"]]);
const catalog = new Map([loader, model, fit].map((c) => [c.name, c]));
const nodes = [
  node("l", "data_loader"),
  node("m", "ridge"),
  node("f", "model_fitter", { X: "l:0:0", Model: "m:0:0", y: "gone:0:1" }),
];

test("ports of alternative groups appear once", () => {
  expect(outputPorts(loader).map((p) => p.ref)).toEqual(["0:0", "0:1"]);
  expect(outputPorts(fit).map((p) => [p.ref, p.extra])).toEqual([
    ["0:0", false], ["1:1", true], ["1:2", true],
  ]);
  expect(inputPorts(component("s", [["X/data", "y/data"], ["X/data"]], []))).toHaveLength(2);
});

test("connections skip nodes that no longer exist", () => {
  expect(connections(nodes).map((e) => `${e.source}:${e.sourcePort}>${e.input}`)).toEqual([
    "l:0:0>X", "m:0:0>Model",
  ]);
  expect(withoutRefs(nodes[2]!.in_ports, new Set(["l", "gone"]))).toEqual({ Model: "m:0:0" });
  expect([...downstream(nodes, "m")]).toEqual(["m", "f"]);
});

test("only matching ports connect, and never in a circle", () => {
  const edge = (source: string, sourcePort: string, target: string, input: string) =>
    canConnect(nodes, catalog, { source, sourcePort, target, input });
  expect(edge("l", "0:1", "f", "y")).toBe(true);
  expect(edge("m", "0:0", "f", "y")).toBe(false);
  expect(edge("f", "1:1", "f", "X")).toBe(false);
  const circle = [node("a", "model_fitter", { X: "b:1:1" }), node("b", "model_fitter")];
  expect(canConnect(circle, catalog, { source: "a", sourcePort: "1:1", target: "b", input: "X" })).toBe(false);
});

test("state derived from the graph", () => {
  expect(missingInputs(node("x", "model_fitter", { X: "l:0:0" }), fit)).toEqual(["Model", "y"]);
  expect([...outdated([node("l", "data_loader", {}, "pending"), ...nodes.slice(1)])]).toEqual(["f"]);
});

test("an alias port shows the output it stands for", () => {
  const result = { outputs: [{ port: "0:0", kind: "array" }, { port: "0:1", kind: "scalar" }] } as never;
  expect(outputAt(result, loader, "2:0")?.port).toBe("0:1");
  expect(outputAt(result, fit, "1:1")).toBeUndefined();
});

test("typed parameters", () => {
  expect(parseParam("int", " 5 ")).toBe(5);
  expect(parseParam("int", "")).toBeNull();
  expect(parseParam("list_int", "[28, 28, 1]")).toEqual([28, 28, 1]);
  expect(parseParam("tuple", "(25.0, 75)")).toEqual([25, 75]);
  expect(() => parseParam("int", "1.5")).toThrow("whole number");
  expect(() => parseParam("float", "abc")).toThrow("number");
});

test("events may arrive in pieces", () => {
  const seen: string[] = [];
  const rest = readEvents('data: {"a":1}\n\n: still here\n\ndata: {"b"', (d) => seen.push(d));
  readEvents(`${rest}:2}\n\n`, (d) => seen.push(d));
  expect(seen).toEqual(['{"a":1}', '{"b":2}']);
});
