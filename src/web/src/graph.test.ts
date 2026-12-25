import { expect, test } from "vitest";
import { type ApiNode, type Component, type PortDef, readEvents, type Run, type RunStep } from "./api";
import {
  answerOf,
  componentOf,
  cables, cardOf, connections, downstream, subflowParts, subflowStatus, realConnection, inputPorts, hasOutput, markersOf, missingInputs, newColumns, newOrder, needsData, outdated, outputLayout,
  familyGroups, subflowKinds, isFullPath, mainOutput, outputPorts, NEW_IMAGE, parseCell, parseParam, recomputedIn, reusedIn, runProblems, requestOf, savedKindsOf, slanted, toFillIn, turned, whyNot, withoutRefs,
  roomAround, withRun,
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
  ({ id, node_name, in_ports, status, params: {} }) as unknown as ApiNode;

const loader = component("data_loader", [], [["X/data", "y/data"], ["X/data"], ["y/data"]]);
const model = component("ridge", [], [["model/node"]]);
const fit = component("model_fitter", [["Model/node", "X/data", "y/data"]],
  [["fitted_model/node"], ["fitted_model=Fitted Model/node", "X/data", "y/data"]]);
const catalog = new Map([loader, model, fit].map((c) => [c.name, c]));
const nodes = [
  node("l", "data_loader"),
  node("m", "ridge"),
  node("f", "model_fitter", { X: "l:X", Model: "m:model", y: "gone:y" }),
];

test("a node shows one layout, plus ports that still have a cable", () => {
  const keys = (layout: number, used: string[] = []) => outputPorts(loader, layout, used).map((p) => p.key);
  expect(keys(0)).toEqual(["X", "y"]);
  expect(keys(2)).toEqual(["y"]);
  expect(keys(2, ["y"])).toEqual(["y"]);
  expect(keys(2, ["X", "X", "gone"])).toEqual(["y", "X"]);
  const splitting = component("s", [["X/data", "y/data"], ["X/data"], ["y/data"]], []);
  const names = (layout: number, used: string[] = []) => inputPorts(splitting, layout, used).map((p) => p.key);
  expect(names(0)).toEqual(["X", "y"]);
  expect(names(1)).toEqual(["X"]);
  expect(names(1, ["y"])).toEqual(["X", "y"]);
});

test("ports are shown in the order they were given, in every layout", () => {
  const keys = (layout: number, order?: string[]) => outputPorts(fit, layout, [], order).map((p) => p.key);
  expect(keys(1)).toEqual(["fitted_model", "X", "y"]);
  expect(keys(1, [])).toEqual(["fitted_model", "X", "y"]);
  expect(keys(1, ["y"])).toEqual(["y", "fitted_model", "X"]); // the others stay as they were
  expect(keys(0, ["y", "gone"])).toEqual(["fitted_model"]);
  expect(inputPorts(fit, 0, [], ["y", "X", "Model"]).map((p) => p.key)).toEqual(["y", "X", "Model"]);
  // Changing it where only some ports are shown keeps the place of the rest.
  expect(newOrder(["b", "a"], ["c", "a", "b"])).toEqual(["b", "a", "c"]);
  expect(newOrder(["b", "a"])).toEqual(["b", "a"]);
});

test("an output has one marker, named after it", () => {
  const marking = (n: ApiNode, ...marked_inputs: string[]) => ({ ...n, gui_meta: { ...n.gui_meta, marked_inputs } }) as ApiNode;
  const named = (id: string, displayed_name: string) => ({ ...node(id, "data_loader"), gui_meta: { displayed_name } }) as ApiNode;
  const fitter = (id: string, from: string, ...marked: string[]) =>
    marking(node(id, "model_fitter", { X: `${from}:X`, y: `${from}:y` }), ...marked);
  const labels = (all: ApiNode[]) => [...markersOf(all, catalog)].map(([key, m]) => [key, m.label]);
  const [a, b] = [named("a", "Train set"), named("b", "Test set")];
  expect(labels([a, fitter("f", "a")])).toEqual([]);
  expect(labels([a, fitter("f", "a", "X"), fitter("g", "a", "X", "Model")])).toEqual([["a:X", "X"]]); // one for both, none for no cable
  expect(labels([a, b, fitter("f", "a", "X"), fitter("g", "b", "X", "y")])).toEqual([
    ["a:X", "X (Train set)"], ["b:X", "X (Test set)"], ["b:y", "y"],
  ]);
});

test("a node has the colour of what it gives", () => {
  const predictor = component("predictor", [], [["Predictions/data"], ["Fitted Model/node", "Predictions/data"]]);
  expect(mainOutput(predictor, 1)).toBe("data");
  expect(mainOutput(component("node_saver", [], []))).toBe("done");
  expect(["C:\\x", "d:/x", "/home/x"].every(isFullPath)).toBe(true);
  expect(["", "saved/x.pkl", "exports"].some(isFullPath)).toBe(false);
});

test("a loader of all outputs of a node has those outputs", () => {
  const all = new Map([...catalog, ["node_loader", component("node_loader", [], [["result=Result/any"]])]]);
  const outputs = [{ key: "X", name: "X", type: "data" }, { key: "fitted", name: "Fitted", type: "fitted_model" }];
  const whole = { ...node("w", "node_loader"), params: { saved_id: "1", outputs }, gui_meta: {} } as unknown as ApiNode;
  const own = componentOf(all, whole);
  expect(outputPorts(own, outputLayout(whole, own, [])).map((p) => `${p.key} ${p.carries}`)).toEqual(["X data", "fitted model"]);
  const f = node("f", "model_fitter");
  const why = (sourcePort: string, input: string) => whyNot([whole, f], all, { source: "w", sourcePort, target: "f", input });
  expect(why("X", "X")).toBeNull();
  expect(why("fitted", "X")).toContain("gives a trained model");
  expect(why("result", "X")).toBe("This port no longer exists");
  expect(componentOf(all, node("l", "node_loader"))).toBe(all.get("node_loader"));
});

test("ports are matched by key, whatever they are called", () => {
  const renamed = component("model_fitter", [["Model=Any estimator/node", "X=Features/data"]],
    [["fitted_model=Trained/node"], ["fitted_model=Result/node", "X=Features/data"]]);
  const f = node("f", "model_fitter", { Model: "m:model" });
  expect(inputPorts(renamed)).toEqual([
    { key: "Model", name: "Any estimator", carries: "model" }, { key: "X", name: "Features", carries: "data" },
  ]);
  expect(missingInputs(f, renamed)).toEqual(["Features"]); // the saved cable still counts
  expect(outputPorts(renamed, 1).map((p) => p.name)).toEqual(["Result", "Features"]);
  const all = new Map([...catalog, [renamed.name, renamed]]);
  const edge = { source: "l", sourcePort: "X", target: "f", input: "X" };
  expect(!whyNot([nodes[0]!, f], all, edge)).toBe(true);
  expect(!whyNot([nodes[0]!, f], all, { ...edge, input: "Features" })).toBe(false);
  // The same name does not make it the same value.
  expect(hasOutput(component("s", [], [["a=data/data"], ["b=data/data"]]), 1, "a")).toBe(false);
});

test("the layout is the chosen one, or the first that fits the cables", () => {
  const plainNode = node("l", "data_loader");
  expect(outputLayout(plainNode, loader, [])).toBe(0);
  expect(outputLayout(node("f", "model_fitter"), fit, ["X"])).toBe(1);
  expect(outputLayout({ ...plainNode, gui_meta: { output_group: 2 } }, loader, ["X"])).toBe(2);
  expect(outputLayout({ ...plainNode, gui_meta: { output_group: 9 } }, loader, [])).toBe(0);
});

test("connections skip nodes that no longer exist", () => {
  expect(connections(nodes).map((e) => `${e.source}:${e.sourcePort}>${e.input}`)).toEqual([
    "l:X>X", "m:model>Model",
  ]);
  expect(withoutRefs(nodes[2]!.in_ports, new Set(["l", "gone"]))).toEqual({ Model: "m:model" });
  expect([...downstream(nodes, "m")]).toEqual(["m", "f"]);
});

test("only matching ports connect, and never in a circle", () => {
  const edge = (source: string, sourcePort: string, target: string, input: string) =>
    !whyNot(nodes, catalog, { source, sourcePort, target, input });
  expect(edge("l", "y", "f", "y")).toBe(true);
  expect(edge("m", "model", "f", "y")).toBe(false);
  expect(edge("f", "X", "f", "X")).toBe(false);
  expect(whyNot(nodes, catalog, { source: "l", sourcePort: "0:1", target: "f", input: "y" })).toBe("This port no longer exists");
  const circle = [node("a", "model_fitter", { X: "b:X" }), node("b", "model_fitter")];
  expect(!whyNot(circle, catalog, { source: "a", sourcePort: "X", target: "b", input: "X" })).toBe(false);
});

test("state derived from the graph", () => {
  expect(needsData(node("l", "data_loader"))).toBe(true);
  expect(needsData({ ...node("l", "data_loader"), params: { dataset_name: "iris" } })).toBe(false);
  expect(missingInputs(node("x", "model_fitter", { X: "l:X" }), fit)).toEqual(["Model", "y"]);
  expect([...outdated([node("l", "data_loader", {}, "pending"), ...nodes.slice(1)])]).toEqual(["f"]);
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
      component("node_loader", [], [["result=Result/any"]]),
      taking("model_fitter", "Model", "model", ["model", "fitted_model", "node", "any"]),
      taking("predictor", "Fitted Model", "fitted_model", ["fitted_model", "node", "any"]),
    ].map((c) => [c.name, c]),
  );
  const loaded = { ...node("s", "node_loader"), params: { node_path: "saved/x.joblib" } };
  const placed = [node("r", "ridge"), node("i", "simple_imputer"), loaded, node("f", "model_fitter"), node("p", "predictor")];
  const why = (source: string, target: string, input: string, kinds?: Map<string, string>) =>
    whyNot(placed, all, { source, sourcePort: { r: "model", i: "preprocessor" }[source] ?? "result", target, input }, kinds);
  expect(why("r", "f", "Model")).toBeNull();
  expect(why("i", "f", "Model")).toBe("'Model fitter' needs a model, but 'Simple imputer' gives a preprocessor");
  expect(why("r", "p", "Fitted Model")).toBe("'Predictor' needs a trained model, but 'Ridge' gives an untrained model");
  expect(why("s", "p", "Fitted Model")).toBeNull(); // saved before kinds were recorded
  expect(why("s", "p", "Fitted Model", new Map([["saved/x.joblib", "fitted_model"]]))).toBeNull();
  expect(why("s", "p", "Fitted Model", new Map([["saved/x.joblib", "preprocessor"]]))).toContain("gives a preprocessor");
  loaded.params = { node_path: "C:\\x\\Table.CSV" };
  expect(why("s", "p", "Fitted Model")).toContain("gives data");
  loaded.params = { node_path: "C:\\x\\net.pth" };
  expect(why("s", "p", "Fitted Model")).toBeNull();
  loaded.params = { node_path: "" };
  expect(why("s", "p", "Fitted Model")).toBeNull(); // nothing is chosen yet, so it can still be anything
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
  expect([...recomputedIn({ id: "r", status: "completed", error: null, node_ids: [], steps })]).toEqual([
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
    node("in", "subflow_input"), node("iris", "iris"), node("t", "train", { Model: "in:Value" }),
    node("p", "predict"), node("out", "subflow_output", { Value: "t:m" }),
  ];
  const why = (source: string, target: string, input: string) =>
    whyNot(drawn, kinds, { source, sourcePort: { iris: "X", t: "m" }[source] ?? "Value", target, input });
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
    inside("y", "subflow_input", { Value: "iris:y" }, 90),
    inside("X", "subflow_input", { Value: "iris:X" }),
    inside("fit", "model_fitter", { X: "X:Value", y: "y:Value" }),
    inside("out", "subflow_output", { Value: "fit:fitted_model" }),
    node("test", "predictor", { "Fitted Model": "out:Value" }),
  ];
  const parts = subflowParts(drawn).get("f")!;
  expect(parts.inputs.map((n) => n.id)).toEqual(["X", "y"]); // as drawn, from the top
  expect(parts.steps.map((n) => n.id)).toEqual(["fit"]);
  const between = cables(drawn);
  expect(between.map((c) => `${c.source}/${c.sourcePort}>${c.target}/${c.input}`)).toEqual([
    "iris/y>f/y", "iris/X>f/X", "f/out>test/Fitted Model",
  ]);
  for (const { real, ...cable } of between) expect(realConnection(drawn, cable)).toEqual(real);
  expect([cardOf(drawn, "fit"), cardOf(drawn, "iris")]).toEqual(["f", "iris"]);
  expect(subflowStatus(parts.all)).toBe("completed");
  expect(subflowStatus([...parts.all, { ...parts.steps[0]!, status: "skipped" }])).toBe("skipped");
  expect(subflowStatus([])).toBe("pending");
});

test("the canvas ends a little past the outermost nodes", () => {
  const at = (location_x: number, location_y: number, parent_id: string | null = null) =>
    ({ id: `${location_x}`, node_name: "n", parent_id, gui_meta: { location_x, location_y } }) as unknown as ApiNode;
  expect(roomAround([], 1000, 600)).toEqual([[-850, -510], [1850, 1110]]);
  // The nodes in a subflow are not on the canvas themselves.
  expect(roomAround([at(0, 100), at(800, -50), at(9000, 9000, "frame")], 1000, 600)).toEqual([[-850, -560], [1850, 810]]);
  expect(roomAround([at(1e9, 0)], 1000, 600)[1][0]).toBe(11050);
});

test("a Loader's output is what it loads", () => {
  const all = new Map([["node_loader", component("node_loader", [], [["result=Result/any"]])]]);
  const about = { node_name: "", description: "", outputs: null, format: "", saved_at: null, updates: false, used_in: [], level: "workflow" as const };
  const kinds = savedKindsOf([
    { ...about, id: "1", name: "rows", kind: "data", port_type: "data", path: null },
    { ...about, id: "2", name: "trained", kind: "model", port_type: "fitted_model", path: "D:\\mine\\x.joblib" },
    { ...about, id: "3", name: "old", kind: "model", port_type: null, path: "saved/old.joblib" },
  ]);
  const shown = (params: ApiNode["params"]) => {
    const loader = { ...node("l", "node_loader"), params };
    return outputPorts(componentOf(all, loader, kinds)).map((p) => `${p.key}: ${p.name}, ${p.carries}`).join();
  };
  expect(shown({})).toBe("result: Result, any");
  expect(shown({ saved_id: "1" })).toBe("result: Data, data");
  expect(shown({ saved_id: "2" })).toBe("result: Node, model");
  expect(shown({ saved_id: "3" })).toBe("result: Node, model");
  expect(shown({ node_path: "D:\\mine\\x.joblib" })).toBe("result: Node, model");
  for (const file of ["a.csv", "A.CSV", "b.npz"]) expect(shown({ node_path: `C:\\x\\${file}` })).toBe("result: Data, data");
  for (const file of ["a.pth", "b.joblib"]) expect(shown({ node_path: `/x/${file}` })).toBe("result: Node, model");
});

test("a Trained node gives what it holds, and only where that fits", () => {
  const all = new Map([["inference_trained", component("inference_trained", [], [["result=Trained/node"]])]]);
  const kinds = new Map([["1", "fitted_model"], ["2", "fitted_preprocessor"]]);
  const shown = (params: ApiNode["params"]) =>
    componentOf(all, { ...node("t", "inference_trained"), params }, kinds)!.outputs![0]!.ports.map((p) => `${p.name}, ${p.type}`).join();
  expect(shown({ saved_id: "1" })).toBe("Model, fitted_model");
  expect(shown({ saved_id: "2" })).toBe("Preprocessor, fitted_preprocessor");
  expect(shown({ saved_id: "gone" })).toBe("Trained, node");
  expect(shown({})).toBe("Trained, node");
});

test("the columns of a request", () => {
  expect(requestOf(null)).toEqual({ columns: [], sample: [] });
  const age = { name: "age", type: "number" as const };
  const city = { name: "city", type: "text" as const };
  expect(requestOf({ columns: [age, city], sample: [3] }).sample).toEqual([3, null]);
  expect(newColumns('age, "sepal length (cm)",,city\tcity', [age]).map((c) => c.name)).toEqual(["sepal length (cm)", "city"]);
  expect([parseCell(" 5.1 ", "number"), parseCell(" ", "number"), parseCell("5", "text"), parseCell("", "text")]).toEqual([5.1, null, "5", null]);
  expect(() => parseCell("5,1", "number")).toThrow("must be a number");

  const request = (params: ApiNode["params"]) => toFillIn({ ...node("r", "inference_request"), params });
  expect(request(null)).toBe("Add columns");
  expect(request({ columns: [age] })).toBe("Fill in the sample row");
  expect(request({ columns: [age, city], sample: [0, null] })).toBe("");
  expect(request({ columns: [NEW_IMAGE], sample: [null] })).toBe("Choose a sample image");
  expect(request({ columns: [NEW_IMAGE], sample: ["/9j/"] })).toBe("");
  expect(toFillIn(node("t", "inference_trained"))).toBe("Choose what was trained");
});

test("a Response shows the answer, not its size", () => {
  const answer = (shape: number[], rows: unknown[][]) => answerOf({ port: "Value", kind: "array", shape, rows });
  expect(answer([1], [[2]])).toBe("Answer: 2");
  expect(answer([1, 2], [["a", "b"]])).toBe("Answer: a, b");
  expect(answer([3], [[2], [1], [0]])).toBe("3");
  expect(answerOf({ port: "Value", kind: "scalar", value: 0.5 })).toBe("Answer: 0.5");
});
