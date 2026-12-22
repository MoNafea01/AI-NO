import { expect, test } from "vitest";
import { type ApiNode, type Component, type PortDef, readEvents, type Run, type RunStep } from "./api";
import {
  cables, cardOf, connections, downstream, subflowParts, subflowStatus, realConnection, inputPorts, missingInputs, needsData, outdated, outputAt, outputLayout,
  familyGroups, subflowKinds, isFullPath, loaderOutput, mainOutput, outputPorts, parseParam, recomputedIn, reusedIn, runProblems, sameOutput, slanted, turned, whyNot, withoutRefs,
  withRun,
} from "./graph";

/** A port is written "name/type", or "key=name/type" when its key is not its name. */
const component = (name: string, inputs: string[][], outputs: string[][]): Component => {
  const groups = (all: string[][]) =>
    all.map((ports) => ({
      name: "",
      ports: ports.map((p) => {
        const [label = "", type = ""] = p.split("/");
        const [key = "", name = key] = label.split("=");
        return { key, name, type };
      }),
    }));
  return {
    id: 0, name, displayed_name: name, description: "", category_name: "", type: "", family: "", order: 0, params: null,
    inputs: groups(inputs), outputs: groups(outputs),
  };
};
const node = (id: string, node_name: string, in_ports = {}, status = "completed") =>
  ({ id, node_name, in_ports, out_ports: {}, status, params: {} }) as unknown as ApiNode;

const loader = component("data_loader", [], [["X/data", "y/data"], ["X/data"], ["y/data"]]);
const model = component("ridge", [], [["model/node"]]);
const fit = component("model_fitter", [["Model/node", "X/data", "y/data"]],
  [["fitted_model/node"], ["fitted_model=Fitted Model/node", "X/data", "y/data"]]);
const catalog = new Map([loader, model, fit].map((c) => [c.name, c]));
const nodes = [
  node("l", "data_loader"),
  node("m", "ridge"),
  node("f", "model_fitter", { X: "l:0:0", Model: "m:0:0", y: "gone:0:1" }),
];

test("a node shows one layout, plus ports that still have a cable", () => {
  const refs = (layout: number, used: string[] = []) => outputPorts(loader, layout, used).map((p) => p.ref);
  expect(refs(0)).toEqual(["0:0", "0:1"]);
  expect(refs(2)).toEqual(["2:0"]);
  expect(refs(2, ["0:1"])).toEqual(["2:0"]); // the same y
  expect(refs(2, ["0:0"])).toEqual(["2:0", "0:0"]);
  const splitting = component("s", [["X/data", "y/data"], ["X/data"], ["y/data"]], []);
  const names = (layout: number, used: string[] = []) => inputPorts(splitting, layout, used).map((p) => p.key);
  expect(names(0)).toEqual(["X", "y"]);
  expect(names(1)).toEqual(["X"]);
  expect(names(1, ["y"])).toEqual(["X", "y"]);
});

test("a node has the colour of what it gives", () => {
  const loader = component("node_loader", [], [["Node/node"], ["Data/data"]]);
  expect([mainOutput(loader, 0), mainOutput(loader, 1)]).toEqual(["model", "data"]);
  expect(loaderOutput(loader, "data")).toBe(1);
  const predictor = component("predictor", [], [["Predictions/data"], ["Fitted Model/node", "Predictions/data"]]);
  expect(mainOutput(predictor, 1)).toBe("data");
  expect(mainOutput(component("node_saver", [], []))).toBe("done");
  expect(["C:\\x", "d:/x", "/home/x"].every(isFullPath)).toBe(true);
  expect(["", "saved/x.pkl", "exports"].some(isFullPath)).toBe(false);
});

test("a cable keeps its value in another layout, or has no port there", () => {
  expect(sameOutput(loader, 1, "0:0")).toBe("1:0");
  expect(sameOutput(loader, 1, "0:1")).toBeUndefined();
  expect(sameOutput(fit, 1, "0:0")).toBe("1:0"); // "fitted_model" and "Fitted Model"
  const splitter = component("splitter", [], [
    ["data_1=1/data", "data_2=2/data"],
    ["data_1=1/data", "data_2=2/data", "data_3=3/data", "data_4=4/data"],
    ["data_1=data/data"],
    ["data_2=data/data"],
    ["data_3=data/data"],
    ["data_4=data/data"],
  ]);
  expect(sameOutput(splitter, 3, "0:1")).toBe("3:0"); // second half of Dataset x2
  expect(sameOutput(splitter, 2, "1:0")).toBe("2:0"); // first quarter of Dataset x4
  expect(sameOutput(splitter, 4, "1:2")).toBe("4:0"); // third quarter of Dataset x4
  const full = component("train_test_splitter", [], [["X Train/data"], ["train_data/data"]]);
  expect(sameOutput(full, 1, "0:0")).toBeUndefined();
});

test("ports are matched by key, whatever they are called", () => {
  const renamed = component("model_fitter", [["Model=Any estimator/node", "X=Features/data"]],
    [["fitted_model=Trained/node"], ["fitted_model=Result/node", "X=Features/data"]]);
  const f = node("f", "model_fitter", { Model: "m:0:0" });
  expect(inputPorts(renamed)).toEqual([
    { key: "Model", name: "Any estimator", carries: "model" }, { key: "X", name: "Features", carries: "data" },
  ]);
  expect(missingInputs(f, renamed)).toEqual(["Features"]); // the saved cable still counts
  expect(sameOutput(renamed, 1, "0:0")).toBe("1:0");
  const all = new Map([...catalog, [renamed.name, renamed]]);
  const edge = { source: "l", sourcePort: "0:0", target: "f", input: "X" };
  expect(!whyNot([nodes[0]!, f], all, edge)).toBe(true);
  expect(!whyNot([nodes[0]!, f], all, { ...edge, input: "Features" })).toBe(false);
  // The same name does not make it the same value.
  expect(sameOutput(component("s", [], [["a=data/data"], ["b=data/data"]]), 1, "0:0")).toBeUndefined();
});

test("the layout is the chosen one, or the first that fits the cables", () => {
  const plainNode = node("l", "data_loader");
  expect(outputLayout(plainNode, loader, [])).toBe(0);
  expect(outputLayout(node("f", "model_fitter"), fit, ["1:1"])).toBe(1);
  expect(outputLayout({ ...plainNode, gui_meta: { output_group: 2 } }, loader, ["0:0"])).toBe(2);
  expect(outputLayout({ ...plainNode, gui_meta: { output_group: 9 } }, loader, [])).toBe(0);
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
    !whyNot(nodes, catalog, { source, sourcePort, target, input });
  expect(edge("l", "0:1", "f", "y")).toBe(true);
  expect(edge("m", "0:0", "f", "y")).toBe(false);
  expect(edge("f", "1:1", "f", "X")).toBe(false);
  const circle = [node("a", "model_fitter", { X: "b:1:1" }), node("b", "model_fitter")];
  expect(!whyNot(circle, catalog, { source: "a", sourcePort: "1:1", target: "b", input: "X" })).toBe(false);
});

test("state derived from the graph", () => {
  expect(needsData(node("l", "data_loader"))).toBe(true);
  expect(needsData({ ...node("l", "data_loader"), params: { dataset_name: "iris" } })).toBe(false);
  expect(missingInputs(node("x", "model_fitter", { X: "l:0:0" }), fit)).toEqual(["Model", "y"]);
  expect([...outdated([node("l", "data_loader", {}, "pending"), ...nodes.slice(1)])]).toEqual(["f"]);
});

test("an alias port shows the output it stands for", () => {
  const result = { outputs: [{ port: "0:0", kind: "array" }, { port: "0:1", kind: "scalar" }] } as never;
  expect(outputAt(result, loader, "2:0")?.port).toBe("0:1");
  expect(outputAt(result, fit, "1:1")).toBeUndefined();
});

test("nodes turn and flip", () => {
  expect(turned("right", "flipX")).toBe("left");
  expect(turned("right", "flipY")).toBe("right");
  expect(turned("right", "rotateRight")).toBe("down");
  expect(turned("right", "rotateLeft")).toBe("up");
  expect(turned("up", "flipY")).toBe("down");
  expect(turned("up", "flipX")).toBe("up");
  expect(turned("up", "rotateRight")).toBe("right");
});

test("metro lines cut their corners at 45 degrees", () => {
  // Enough room: the two corners meet in one slope.
  expect(slanted([[0, 0], [100, 0], [100, 40], [200, 40]])).toBe("M0 0L80 0L100 20L100 20L120 40L200 40");
  // Little room: a vertical piece stays between them.
  expect(slanted([[0, 0], [20, 0], [20, 100], [40, 100]])).toBe("M0 0L12 0L20 8L20 92L28 100L40 100");
  expect(slanted([[0, 0], [50, 0]])).toBe("M0 0L50 0");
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

test("following a run to its end leaves every node in its final state", () => {
  const step = (node_id: string, status: string) => ({ node_id, status }) as RunStep;
  const state = (status: string, steps: RunStep[]) => ({ id: "r", status, error: null, steps }) as Run;
  const start = [node("load", "data_loader", {}, "pending"), node("split", "x", {}, "pending"), node("fit", "y", {}, "pending")];
  const updates = [
    state("pending", []),
    state("running", [step("load", "pending")]),
    state("running", [step("load", "completed"), step("split", "pending")]),
    state("running", [step("load", "completed"), step("split", "completed"), step("fit", "pending")]),
    state("completed", [step("load", "completed"), step("split", "completed"), step("fit", "completed")]),
  ];
  const seen = updates.map((_, i) => updates.slice(0, i + 1).reduce(withRun, start));
  const statuses = (nodes: ApiNode[]) => nodes.map((n) => n.status).join(" ");
  expect(seen.map(statuses)).toEqual([
    "pending pending pending",
    "running pending pending",
    "completed running pending",
    "completed completed running",
    "completed completed completed",
  ]);
  // A node that had started when the run stopped is no longer shown as running.
  const stopped = withRun(seen[2]!, state("cancelled", [step("load", "completed"), step("split", "pending")]));
  expect(statuses(stopped)).toBe("completed pending pending");
  // A node the run did not reach keeps what it had.
  expect(withRun([node("old", "z")], state("completed", []))[0]!.status).toBe("completed");
});

test("a run shows which nodes kept their last result", () => {
  const state = (steps: RunStep[]) => ({ id: "r", status: "completed", error: null, steps }) as Run;
  const nodes = [node("load", "data_loader", {}, "pending"), node("split", "x", {}, "pending")];
  const shown = (run: Run) => [...reusedIn(run, withRun(nodes, run))];
  const first = state([
    { node_id: "load", status: "completed", error: null, reused: true },
    { node_id: "split", status: "completed", error: null },
  ]);
  expect(shown(first)).toEqual(["load"]);
  // A node the run does not need keeps its earlier result too.
  const done = nodes.map((n) => ({ ...n, status: "completed" }) as ApiNode);
  expect([...reusedIn(state([{ node_id: "load", status: "completed", error: null }]), done)]).toEqual(["split"]);
  expect(shown(state([{ node_id: "load", status: "failed", error: "x", reused: true }]))).toEqual([]);
  expect(reusedIn(null, done).size).toBe(0); // before any run, nothing is marked
  const running = { ...state([{ node_id: "load", status: "completed", error: null, reused: true }]), status: "running" };
  expect([...reusedIn(running as Run, done)]).toEqual(["load"]); // not yet the nodes it has not reached
});

test("a run's problems name the failed nodes, and the ones skipped because of them", () => {
  const run = {
    id: "r",
    status: "completed_with_errors",
    error: null,
    steps: [
      { node_id: "load", status: "completed", error: null },
      { node_id: "split", status: "failed", error: "Error: test_size must be above 0" },
      { node_id: "fit", status: "skipped", error: "Skipped: upstream did not complete: Split" },
      { node_id: "gone", status: "failed", error: "x" },
    ],
  } as Run;
  const nodes = [node("load", "data_loader"), node("split", "train_test_splitter"), node("fit", "model_fitter")];
  const { failed, skipped } = runProblems(run, nodes);
  expect(failed.map((p) => [p.name, p.present])).toEqual([["Train test splitter", true], ["A deleted node", false]]);
  expect(failed[0]!.error).toBe("Error: test_size must be above 0");
  expect(skipped.map((p) => p.name)).toEqual(["Model fitter"]);
});

test("models and preprocessors are shown by family, in catalog order", () => {
  const kind = (name: string, family: string) => ({ ...component(name, [], []), family });
  const models = [kind("ridge", "linear_models"), kind("svc", "svm"), kind("lasso", "linear_models")];
  expect(familyGroups("models", models).map((g) => [g.family, g.items.map((c) => c.name)])).toEqual([
    ["linear_models", ["ridge", "lasso"]],
    ["svm", ["svc"]],
  ]);
  expect(familyGroups("core", models)).toEqual([{ family: null, items: models }]);
});

test("an input takes only the kinds the catalog lists, and says why it refuses another", () => {
  const taking = (name: string, key: string, type: string, accepts: string[]): Component => ({
    ...component(name, [], []),
    inputs: [{ name: "", ports: [{ key, name: key, type, accepts }] }],
  });
  const all = new Map(
    [
      component("ridge", [], [["model/model"]]),
      component("simple_imputer", [], [["preprocessor/preprocessor"]]),
      component("node_loader", [], [["node=Node/node"]]),
      taking("model_fitter", "Model", "model", ["model", "fitted_model", "node"]),
      taking("predictor", "Fitted Model", "fitted_model", ["fitted_model", "node"]),
    ].map((c) => [c.name, c]),
  );
  const loaded = { ...node("s", "node_loader"), params: { node_path: "saved/x.pkl" } };
  const placed = [node("r", "ridge"), node("i", "simple_imputer"), loaded, node("f", "model_fitter"), node("p", "predictor")];
  const why = (source: string, target: string, input: string, kinds?: Map<string, string>) =>
    whyNot(placed, all, { source, sourcePort: "0:0", target, input }, kinds);
  expect(why("r", "f", "Model")).toBeNull();
  expect(why("i", "f", "Model")).toBe("'Model fitter' needs a model, but 'Simple imputer' gives a preprocessor");
  expect(why("r", "p", "Fitted Model")).toBe("'Predictor' needs a trained model, but 'Ridge' gives an untrained model");
  expect(why("s", "p", "Fitted Model")).toBeNull(); // saved before kinds were recorded
  expect(why("s", "p", "Fitted Model", new Map([["saved/x.pkl", "fitted_model"]]))).toBeNull();
  expect(why("s", "p", "Fitted Model", new Map([["saved/x.pkl", "preprocessor"]]))).toContain("gives a preprocessor");
  loaded.params = { node_path: "", saved_id: "7" } as never;
  expect(why("s", "p", "Fitted Model", new Map([["7", "preprocessor"]]))).toContain("gives a preprocessor");
});

test("a run says why it computed a node again", () => {
  const step = { status: "completed" as const, error: null };
  const steps = [
    { node_id: "split", ...step, reason: "test_size changed from 0.2 to 0.5" },
    { node_id: "load", ...step, reused: true, reason: null },
    { node_id: "new", ...step },
  ];
  expect([...recomputedIn({ id: "r", status: "completed", error: null, steps })]).toEqual([
    ["split", "test_size changed from 0.2 to 0.5"],
  ]);
  expect(recomputedIn(null).size).toBe(0);
});

test("a subflow's input stands for one kind of thing", () => {
  const port = (key: string, type: string, accepts?: string[]) => ({ key, name: key, type, accepts });
  const make = (name: string, ins: PortDef[], outs: PortDef[]): Component => ({
    ...component(name, [], []), inputs: [{ name: "", ports: ins }], outputs: [{ name: "", ports: outs }],
  });
  const all = ["any", "data", "model", "fitted_model"];
  const kinds = new Map(
    [
      make("subflow_input", [port("Value", "any", all)], [port("Value", "any")]),
      make("subflow_output", [port("Value", "any", all)], []),
      make("iris", [], [port("X", "data")]),
      make("train", [port("Model", "model", ["model", "fitted_model", "any"]), port("X", "data", ["data", "any"])],
        [port("m", "fitted_model")]),
      make("predict", [port("Model", "fitted_model", ["fitted_model", "any"])], []),
    ].map((c) => [c.name, c]),
  );
  const drawn = [
    node("in", "subflow_input"), node("iris", "iris"), node("t", "train", { Model: "in:0:0" }),
    node("p", "predict"), node("out", "subflow_output", { Value: "t:0:0" }),
  ];
  const why = (source: string, target: string, input: string) =>
    whyNot(drawn, kinds, { source, sourcePort: "0:0", target, input });
  expect(Object.fromEntries(subflowKinds(drawn, kinds))).toEqual({ in: "model", out: "fitted_model" });
  expect(why("in", "t", "X")).toBe("'Train' needs data, but 'Subflow input' is already used as a model");
  expect(why("in", "p", "Model")).toBeNull(); // a trained model suits both
  expect(why("in", "t", "Model")).toBeNull();
  expect(why("iris", "in", "Value")).toBe("'Subflow input' needs a model, but 'Iris' gives data");
  expect(why("t", "in", "Value")).toBe("This would make a circle");
});

test("a subflow in a workflow is one card", () => {
  const inside = (id: string, name: string, in_ports = {}, y = 0) =>
    ({ ...node(id, name, in_ports), parent_id: "f", gui_meta: { displayed_name: id, location_y: y } }) as ApiNode;
  const drawn = [
    node("iris", "data_loader"),
    node("f", "subflow"),
    inside("y", "subflow_input", { Value: "iris:0:1" }, 90),
    inside("X", "subflow_input", { Value: "iris:0:0" }),
    inside("fit", "model_fitter", { X: "X:0:0", y: "y:0:0" }),
    inside("out", "subflow_output", { Value: "fit:0:0" }),
    node("test", "predictor", { "Fitted Model": "out:0:0" }),
  ];
  const parts = subflowParts(drawn).get("f")!;
  expect(parts.inputs.map((n) => n.id)).toEqual(["X", "y"]); // as drawn, from the top
  expect(parts.steps.map((n) => n.id)).toEqual(["fit"]);
  const between = cables(drawn);
  expect(between.map((c) => `${c.source}/${c.sourcePort}>${c.target}/${c.input}`)).toEqual([
    "iris/0:1>f/y", "iris/0:0>f/X", "f/out>test/Fitted Model",
  ]);
  for (const { real, ...cable } of between) expect(realConnection(drawn, cable)).toEqual(real);
  expect([cardOf(drawn, "fit"), cardOf(drawn, "iris")]).toEqual(["f", "iris"]);
  expect(subflowStatus(parts.all)).toBe("completed");
  expect(subflowStatus([...parts.all, { ...parts.steps[0]!, status: "skipped" }])).toBe("skipped");
  expect(subflowStatus([])).toBe("pending");
});
