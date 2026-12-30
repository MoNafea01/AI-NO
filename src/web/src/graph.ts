import { portName, typeName } from "./i18n/nodes";
/** Pure functions over the catalog and the graph: ports, connections, derived state. */

import { msg } from "./i18n";
import {
  type ApiNode, type Component, type Direction, isActive, type NodeStatus, type Output, type Params, type PortDef,
  type PortGroup, type Ports, type Run, type RunStep, type Saved, type StepProgress,
} from "./api";

/** "any": it can be data as well as a model, and nothing says yet. */
export type Carries = "data" | "model" | "any" | "done";

/** An input or an output. Connections name it by its key. */
export interface Port {
  key: string;
  name: string;
  carries: Carries;
}

export const carries = (type: string): Carries =>
  type === "data" || type === "any" ? type : type === "trigger" ? "done" : "model";

export const portLabel = (name: string) => {
  const text = name.replaceAll("_", " ").trim();
  return portName(/^\w(\s|$)/.test(text) ? text : text.charAt(0).toUpperCase() + text.slice(1)); // "y train" stays
};

/** What to call a node in a sentence; one without a name of its own is called after its type. */
export function nodeTitle(node: ApiNode): string {
  const name = node.gui_meta?.displayed_name;
  return typeName(node.node_name, name) ?? (!name || name === node.node_name ? portLabel(node.node_name) : name);
}

/**
 * The catalog lists alternative sets of ports for many nodes: a data loader can give
 * "X and y", "X only" or "y only". A node shows one set at a time, called its layout.
 */
export function layouts(component: Component | undefined, side: "inputs" | "outputs"): PortGroup[] {
  return component?.[side] ?? [];
}

/** The outputs that a Loader gives, if they are those of a node that were saved together. */
export const loadedOutputs = (node: Pick<ApiNode, "node_name" | "params">): PortDef[] => {
  const found = node.node_name === "node_loader" ? node.params?.outputs : undefined;
  return Array.isArray(found) ? (found as PortDef[]) : [];
};

/** The files a Loader reads. */
export const SAVED_FILES = ["pth", "joblib", "csv", "npz", "json", "zip"];
/** What is in a file, as far as its name tells. */
const FILE_KINDS: Record<string, string> = { pth: "fitted_model", joblib: "node", csv: "data", npz: "data" };
export const kindOfFile = (path: string): string | undefined => FILE_KINDS[path.split(".").pop()!.toLowerCase()];

/** What a Loader reads: a saved result's id, or a file's path. */
export const savedName = (params: ApiNode["params"]) =>
  String(params?.saved_id || params?.node_path || "");

/** The names a Trained node goes by, after what it holds. */
const TRAINED_NAMES: Record<string, string> = { get fitted_model() { return msg.graph.model; }, get fitted_preprocessor() { return msg.graph.preprocessor; } };

/** The kind of a saved result, like a port's type. */
export const kindOfSaved = (s: Pick<Saved, "kind" | "port_type">) => s.port_type ?? (s.kind === "data" ? "data" : "node");

/** The kind of each saved result that is one output, by what a Loader names it. */
export type SavedKinds = Map<string, string>;
export const savedKindsOf = (saved: Saved[]): SavedKinds =>
  new Map(
    saved.filter((s) => !s.outputs).flatMap((s) => [s.id, ...(isFullPath(s.path ?? "") ? [s.path!] : [])].map((name) => [name, kindOfSaved(s)])),
  );

/**
 * What the catalog says about a node, with the outputs it really has: a Loader gives what it loads,
 * and anything until something is chosen. So does a Trained node.
 */
export function componentOf(
  components: Map<string, Component>,
  node: ApiNode | undefined,
  savedKinds: SavedKinds = new Map(),
): Component | undefined {
  const component = components.get(node?.node_name ?? "");
  if (!component || (node?.node_name !== "node_loader" && node?.node_name !== "inference_trained")) return component;
  const ports = loadedOutputs(node);
  if (ports.length) return { ...component, outputs: [{ name: msg.graph.allOutputs, ports }] };
  const file = savedName(node.params);
  const type = savedKinds.get(file) ?? kindOfFile(file);
  if (!type) return component;
  const name = node.node_name === "inference_trained" ? TRAINED_NAMES[type] : type === "data" ? msg.graph.data : msg.graph.node;
  if (!name) return component;
  const outputs = layouts(component, "outputs").map((g) => ({ ...g, ports: g.ports.map((p) => ({ ...p, name, type })) }));
  return { ...component, outputs };
}

const asPort = ({ key, name, type }: PortDef): Port => ({ key, name, carries: carries(type) });

/** The output with this key. One in several layouts gives the same value in each of them. */
export const findOutput = (component: Component | undefined, key: string): PortDef | undefined =>
  layouts(component, "outputs").flatMap((g) => g.ports).find((p) => p.key === key);

export const hasOutput = (component: Component | undefined, layout: number, key: string): boolean =>
  !!layouts(component, "outputs")[layout]?.ports.some((p) => p.key === key);

/** The layout chosen for a node, or else the first one that has every port in use. */
export function outputLayout(node: ApiNode, component: Component | undefined, used: Iterable<string>): number {
  const all = layouts(component, "outputs");
  const chosen = node.gui_meta?.output_group;
  if (chosen != null && all[chosen]) return chosen;
  const keys = [...used];
  return Math.max(0, all.findIndex((_, g) => keys.every((key) => hasOutput(component, g, key))));
}

export function inputLayout(node: ApiNode, component: Component | undefined): number {
  const all = layouts(component, "inputs");
  const chosen = node.gui_meta?.input_group;
  if (chosen != null && all[chosen]) return chosen;
  const used = Object.keys(node.in_ports ?? {});
  if (component?.name === "joiner") {
    const wanted = used.length > 2 ? 4 : 2;
    const matching = all.findIndex(
      (group) => group.ports.length === wanted && used.every((key) => group.ports.some((p) => p.key === key)),
    );
    if (matching >= 0) return matching;
  }
  return Math.max(0, all.findIndex((g) => used.every((key) => g.ports.some((p) => p.key === key))));
}

/** In the order the user gave the ports; those without a place in it stay as they were, at the end. */
export function inOrder<T>(ports: T[], order: string[] = [], keyOf: (port: T) => string): T[] {
  if (!order.length) return ports;
  const place = (port: T) => {
    const at = order.indexOf(keyOf(port));
    return at < 0 ? order.length : at;
  };
  return [...ports].sort((a, b) => place(a) - place(b));
}

/** The order to keep after these ports were put in this one: ports of other layouts keep theirs. */
export const newOrder = (shown: string[], before: string[] = []): string[] => [
  ...shown,
  ...before.filter((key) => !shown.includes(key)),
];

/** How a node is drawn, besides its name and place: what a copy of it takes along. */
export const lookOf = ({ gui_meta }: Pick<ApiNode, "gui_meta">) => ({
  input_group: gui_meta?.input_group,
  output_group: gui_meta?.output_group,
  direction: gui_meta?.direction,
  input_order: gui_meta?.input_order,
  output_order: gui_meta?.output_order,
  marked_inputs: gui_meta?.marked_inputs,
});

/** The ports of a layout, then any other port that still has a cable. */
export function outputPorts(component: Component | undefined, layout = 0, used: Iterable<string> = [], order?: string[]): Port[] {
  const others = [...new Set(used)].filter((key) => !hasOutput(component, layout, key));
  const ports = [
    ...(layouts(component, "outputs")[layout]?.ports ?? []),
    ...others.flatMap((key) => findOutput(component, key) ?? []),
  ].map(asPort);
  return inOrder(ports, order, (p) => p.key);
}

/** What a node is for, which gives it its colour: a node without outputs does something, such as saving. */
export function mainOutput(component: Component | undefined, layout = 0): Carries {
  const shown = new Set(outputPorts(component, layout).map((p) => p.carries));
  const [only] = shown;
  // A set that passes the inputs along as well does not change what the node is for.
  return (shown.size === 1 ? only : outputPorts(component)[0]?.carries) ?? "done";
}

export function inputPorts(component: Component | undefined, layout = 0, used: string[] = [], order?: string[]): Port[] {
  const all = layouts(component, "inputs");
  const ports = new Map<string, PortDef>((all[layout]?.ports ?? []).map((p) => [p.key, p]));
  for (const port of all.flatMap((g) => g.ports)) {
    if (used.includes(port.key) && !ports.has(port.key)) ports.set(port.key, port);
  }
  return inOrder([...ports.values()].map(asPort), order, (p) => p.key);
}

export interface Connection {
  source: string;
  sourcePort: string; // the output port's key
  target: string;
  input: string; // the input port's key
}

export function connections(nodes: ApiNode[]): Connection[] {
  const ids = new Set(nodes.map((n) => n.id));
  return nodes.flatMap((node) =>
    Object.entries(node.in_ports ?? {}).flatMap(([input, ref]) => {
      const [source = "", sourcePort = ""] = ref.split(":");
      return ids.has(source) ? [{ source, sourcePort, target: node.id, input }] : [];
    }),
  );
}

/** Ids of the node and everything that depends on it. */
export function downstream(nodes: ApiNode[], start: string): Set<string> {
  const edges = connections(nodes);
  const found = new Set([start]);
  const queue = [start];
  while (queue.length) {
    const id = queue.pop()!;
    for (const edge of edges) {
      if (edge.source === id && !found.has(edge.target)) {
        found.add(edge.target);
        queue.push(edge.target);
      }
    }
  }
  return found;
}

const NEEDS: Record<string, string> = {
  data: "data",
  get model() { return msg.graph.aModel; },
  get fitted_model() { return msg.graph.aTrainedModel; },
  get preprocessor() { return msg.graph.aPreprocessor; },
  get fitted_preprocessor() { return msg.graph.aFittedPreprocessor; },
  get layer() { return msg.graph.aNetworkLayer; },
  get network() { return msg.graph.aNeuralNetwork; },
  get node() { return msg.graph.aNode; },
};
const GIVES: Record<string, string> = { ...NEEDS, get model() { return msg.graph.anUntrainedModel; }, get network() { return msg.graph.anUntrainedNetwork; } };

export const isSubflowPort = (node: ApiNode) => node.node_name === "subflow_input" || node.node_name === "subflow_output";

const inputPort = (components: Map<string, Component>, node: ApiNode | undefined, key: string) =>
  layouts(components.get(node?.node_name ?? ""), "inputs").flatMap((group) => group.ports).find((p) => p.key === key);

/** The inputs that use what a Subflow Input gives. */
function usersOf(nodes: ApiNode[], components: Map<string, Component>, id: string): PortDef[] {
  return connections(nodes)
    .filter((c) => c.source === id)
    .flatMap((c) => inputPort(components, nodes.find((n) => n.id === c.target), c.input) ?? [])
    .filter((port) => port.type !== "any");
}

/** What goes through each input and output of a subflow, as far as its connections tell. */
export function subflowKinds(nodes: ApiNode[], components: Map<string, Component>, savedKinds?: SavedKinds): Map<string, string> {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const found = new Map<string, string>();
  const kindOf = (node: ApiNode, before: ApiNode[] = []): string | undefined => {
    if (before.includes(node)) return;
    const used = node.node_name === "subflow_input" ? usersOf(nodes, components, node.id)[0]?.type : undefined;
    if (used) return used;
    const [id = "", key = ""] = (node.in_ports?.Value ?? "").split(":");
    const source = byId.get(id);
    if (!source) return;
    if (isSubflowPort(source)) return kindOf(source, [...before, node]);
    return findOutput(componentOf(components, source, savedKinds), key)?.type;
  };
  for (const node of nodes) if (isSubflowPort(node)) found.set(node.id, kindOf(node) ?? "any");
  return found;
}

// ── Subflows in a workflow ─────────────────────────────────────────────
// The canvas shows a subflow as one card: its "subflow" node. The nodes in it are ordinary nodes with
// that card as `parent_id`, and cables really go to the subflow's inputs and outputs among them.

export const isSubflow = (node: ApiNode) => node.node_name === "subflow";

/** The node to select and show on the canvas for this one. */
export const cardOf = (nodes: ApiNode[], id: string) => nodes.find((n) => n.id === id)?.parent_id ?? id;

/** What to call a node on the canvas, or in a subflow on it. */
export function placeTitle(nodes: ApiNode[], node: ApiNode): string {
  const frame = node.parent_id ? nodes.find((n) => n.id === node.parent_id) : undefined;
  return frame ? `${nodeTitle(frame)} › ${nodeTitle(node)}` : nodeTitle(node);
}

export interface SubflowParts {
  inputs: ApiNode[];
  outputs: ApiNode[];
  /** Those that do the work. */
  steps: ApiNode[];
  all: ApiNode[];
}

/** What is in each subflow of a workflow, with its ports in the order they are drawn in the subflow. */
export function subflowParts(nodes: ApiNode[]): Map<string, SubflowParts> {
  const place = (n: ApiNode) => [n.gui_meta?.location_y ?? 0, n.gui_meta?.location_x ?? 0] as const;
  const parts = new Map(
    nodes.filter(isSubflow).map((n): [string, SubflowParts] => [n.id, { inputs: [], outputs: [], steps: [], all: [] }]),
  );
  const inside = nodes
    .filter((n) => n.parent_id)
    .sort((a, b) => place(a)[0] - place(b)[0] || place(a)[1] - place(b)[1]);
  for (const node of inside) {
    const subflow = parts.get(node.parent_id!);
    if (!subflow) continue;
    subflow.all.push(node);
    const kind = { subflow_input: subflow.inputs, subflow_output: subflow.outputs }[node.node_name] ?? subflow.steps;
    kind.push(node);
  }
  return parts;
}

/** A subflow's own state, from the nodes in it. */
export function subflowStatus(inside: ApiNode[]): NodeStatus {
  const has = (status: NodeStatus) => inside.some((n) => n.status === status);
  if (inside.length && inside.every((n) => n.status === "completed")) return "completed";
  return (["running", "failed", "skipped", "cancelled"] as const).find(has) ?? "pending";
}

/** The cables between cards. `real` is the connection each one stands for. */
export function cables(nodes: ApiNode[]): (Connection & { real: Connection })[] {
  const frames = new Map(nodes.flatMap((n) => (n.parent_id ? [[n.id, n.parent_id] as const] : [])));
  return connections(nodes).flatMap((real) => {
    const [from, to] = [frames.get(real.source), frames.get(real.target)];
    if (from && from === to) return [];
    return {
      real,
      ...(from ? { source: from, sourcePort: real.source } : { source: real.source, sourcePort: real.sourcePort }),
      ...(to ? { target: to, input: real.target } : { target: real.target, input: real.input }),
    };
  });
}

/** The connection that a cable drawn between two cards stands for. */
export function realConnection(nodes: ApiNode[], cable: Connection): Connection {
  const subflows = new Set(nodes.filter(isSubflow).map((n) => n.id));
  return {
    ...(subflows.has(cable.source)
      ? { source: cable.sourcePort, sourcePort: msg.graph.value }
      : { source: cable.source, sourcePort: cable.sourcePort }),
    ...(subflows.has(cable.target)
      ? { target: cable.input, input: msg.graph.value }
      : { target: cable.target, input: cable.input }),
  };
}

// ── Markers ─────────────────────────────────────────────────────────

/** The cable to this input is not drawn: a marker at each end stands for it. */
export const isMarked = (node: ApiNode | undefined, input: string): boolean =>
  !!node?.gui_meta?.marked_inputs?.includes(input);

/** An output with cables drawn as markers. All of them have its name. */
export interface Marker {
  source: string;
  sourcePort: string;
  label: string;
  /** The card it is on. */
  from: string;
}

/** The markers of a workflow by "<node>:<output>". Two outputs with one name also get their card's. */
export function markersOf(nodes: ApiNode[], components: Map<string, Component>, savedKinds?: SavedKinds): Map<string, Marker> {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const found = new Map<string, Marker>();
  for (const { real } of cables(nodes)) {
    const source = byId.get(real.source)!;
    if (!isMarked(byId.get(real.target), real.input)) continue;
    const port = findOutput(componentOf(components, source, savedKinds), real.sourcePort)?.name ?? real.sourcePort;
    found.set(`${real.source}:${real.sourcePort}`, {
      source: real.source,
      sourcePort: real.sourcePort,
      label: isSubflowPort(source) ? nodeTitle(source) : portLabel(port),
      from: nodeTitle(byId.get(source.parent_id ?? "") ?? source),
    });
  }
  const all = [...found.values()];
  const shared = new Set(all.map((m) => m.label).filter((label, i, labels) => labels.indexOf(label) !== i));
  for (const marker of all) if (shared.has(marker.label) && marker.from !== marker.label) marker.label += ` (${marker.from})`;
  return found;
}

/**
 * Why two ports cannot be connected, or null if they can. `savedKinds` is
 * there because a Loader gives whatever was saved.
 */
export function whyNot(
  nodes: ApiNode[],
  components: Map<string, Component>,
  edge: Connection,
  savedKinds?: SavedKinds,
): string | null {
  const source = nodes.find((n) => n.id === edge.source);
  const target = nodes.find((n) => n.id === edge.target);
  if (!source || !target) return msg.graph.thisPortNoLonger;
  if (source === target) return msg.graph.aNodeCannotBe;
  const from =
    source.node_name === "subflow_output"
      ? { type: subflowKinds(nodes, components, savedKinds).get(source.id)! }
      : findOutput(componentOf(components, source, savedKinds), edge.sourcePort);
  const to = inputPort(components, target, edge.input);
  if (!from || !to) return msg.graph.thisPortNoLonger;
  const kind = from.type;
  const takes = (port: PortDef, type: string) => (port.accepts ?? [port.type]).includes(type);
  const others = nodes.map((n) => {
    if (n !== target) return n;
    const { [edge.input]: _replaced, ...in_ports } = n.in_ports ?? {};
    return { ...n, in_ports };
  });
  // A Subflow Input stands for one thing: everything it goes to must be able to share it.
  const clash =
    source.node_name === "subflow_input" && to.type !== "any"
      ? usersOf(others, components, source.id).find((port) => !takes(port, to.type) && !takes(to, port.type))
      : undefined;
  if (clash) {
    const [needs, used] = [NEEDS[to.type] ?? to.type, NEEDS[clash.type] ?? clash.type];
    return msg.graph.needsButIsAlready(nodeTitle(target), needs, placeTitle(nodes, source), used);
  }
  const asked =
    target.node_name === "subflow_input"
      ? (usersOf(nodes, components, target.id).find((port) => !takes(port, kind)) ?? to)
      : to;
  if (!takes(asked, kind)) {
    const [needs, gives] = [NEEDS[asked.type] ?? asked.type, GIVES[kind] ?? kind];
    return msg.graph.needsButGives(placeTitle(nodes, target), needs, placeTitle(nodes, source), gives);
  }
  return downstream(nodes, target.id).has(source.id) ? msg.graph.thisWouldMakeA : null;
}

/** Ports without any reference to the given nodes; the same object if there is none. */
export function withoutRefs(ports: Ports | null, ids: Set<string>): Ports {
  const entries = Object.entries(ports ?? {});
  const kept = entries.filter(([, ref]) => !ids.has(ref.split(":")[0]!));
  return kept.length === entries.length ? (ports ?? {}) : Object.fromEntries(kept);
}

/** Inputs that still need a cable. */
export function missingInputs(node: ApiNode, component: Component | undefined): string[] {
  const connected = node.in_ports ?? {};
  // Without a chosen layout, one cable is enough for a node that can work with part of its inputs.
  if (node.gui_meta?.input_group == null && node.node_name === "train_test_splitter" && Object.keys(connected).length) {
    return [];
  }
  return inputPorts(component, inputLayout(node, component))
    .filter((p) => !connected[p.key])
    .map((p) => portLabel(p.name));
}

/** A loader can be placed first and given its data later. */
export const needsData = (node: ApiNode) =>
  node.node_name === "data_loader" && !node.params?.dataset_name && !node.params?.dataset_path;

/** The two ends of an inference flow. */
export const isInferenceEnd = (node: ApiNode) =>
  node.node_name === "inference_request" || node.node_name === "inference_response";

/** What to choose or fill in before a node can run, besides its cables; empty if nothing. */
export function toFillIn(node: ApiNode): string {
  if (needsData(node)) return msg.graph.chooseData;
  if (node.node_name === "inference_trained" && !node.params?.saved_id) return msg.graph.chooseWhatWasTrained;
  if (node.node_name !== "inference_request") return "";
  const { columns, sample } = requestOf(node.params);
  if (!columns.length) return msg.graph.addColumns;
  if (sample.some((v) => v !== null)) return "";
  return imageOf(columns) ? msg.graph.chooseASampleImage : msg.graph.fillInTheSample;
}

// ── The columns of a request ──

export interface Column {
  name: string;
  type: "number" | "text" | "image";
  /** Of an image, which is alone: height, width and 1 or 3 channels. */
  shape?: [number, number, number];
}
/** An image is its file, in base64. */
export type Cell = number | string | null;

/** The columns and the sample row, which has a value or null for each of them. */
export function requestOf(params: ApiNode["params"]): { columns: Column[]; sample: Cell[] } {
  const columns = Array.isArray(params?.columns) ? (params.columns as Column[]) : [];
  const sample = Array.isArray(params?.sample) ? (params.sample as Cell[]) : [];
  return { columns, sample: columns.map((_, i) => sample[i] ?? null) };
}

/** The image that a request has in place of a table. */
export const imageOf = (columns: Column[]) => columns.find((c) => c.type === "image");

export const NEW_IMAGE: Column = { name: "image", type: "image", shape: [128, 128, 3] };

/** What was typed for a column; throws if it is not a number and must be one. */
export function parseCell(text: string, type: Column["type"]): Cell {
  if (type !== "number") return text === "" ? null : text;
  if (!text.trim()) return null;
  const value = Number(text);
  if (!Number.isFinite(value)) throw new Error(msg.graph.thisMustBeA);
  return value;
}

/** Names typed or pasted together, such as the first line of a CSV file, without those already there. */
export function newColumns(text: string, there: Column[]): Column[] {
  const taken = new Set(there.map((c) => c.name));
  const names = text.split(/[,;\t\r\n]+/).map((n) => n.trim().replace(/^"(.*)"$/, "$1").trim());
  return [...new Set(names)].filter((n) => n && !taken.has(n)).map((name) => ({ name, type: "number" }));
}

/** A place on this computer, rather than inside the project. */
export const isFullPath = (path: string) => /^([a-z]:[\\/]|\/)/i.test(path);

/** Nodes whose own result is complete but based on something that has changed since. */
export function outdated(nodes: ApiNode[]): Set<string> {
  const result = new Set<string>();
  for (const node of nodes) {
    if (node.status === "completed") continue;
    for (const id of downstream(nodes, node.id)) if (id !== node.id) result.add(id);
  }
  return result;
}

/**
 * The nodes as a run's state shows them. A step is recorded as "pending" when its
 * node starts and keeps that until the node ends; once the run is over, nothing is
 * still running.
 */
export function withRun(nodes: ApiNode[], run: Run): ApiNode[] {
  const steps = new Map(run.steps.map((s) => [s.node_id, s]));
  const active = isActive(run.status);
  return nodes.map((n) => {
    const step = steps.get(n.id);
    let status = n.status;
    if (step && step.status !== "pending") status = step.status;
    else if (step && active) status = "running";
    else if (!active && status === "running") status = "pending";
    return status === n.status ? n : { ...n, status };
  });
}

/** As in "0.4 s", "12 s", "3 min 5 s" and "1 h 20 min". */
export function timeText(seconds: number): string {
  if (seconds < 0.1 && seconds > 0) return "<0.1 s";
  if (seconds < 9.95) return `${Number(seconds.toFixed(1))} s`;
  const whole = Math.round(seconds);
  if (whole < 60) return `${whole} s`;
  if (whole < 3600) return msg.graph.min(Math.floor(whole / 60), whole % 60 ? ` ${whole % 60} s` : "");
  const minutes = Math.round(whole / 60);
  return `${Math.floor(minutes / 60)} h${minutes % 60 ? msg.graph.min2(minutes % 60) : ""}`;
}

/** What is left is a guess, so it is said in round numbers. */
export const leftText = (seconds: number) =>
  seconds < 5 ? msg.graph.aFewSeconds : msg.graph.about(timeText(seconds < 90 ? Math.ceil(seconds / 10) * 10 : Math.round(seconds / 60) * 60));

/** What a node is doing, if it can tell. */
export function doing(progress: StepProgress | null | undefined): string {
  if (!progress) return "";
  if (progress.epoch) return msg.graph.epochOf(progress.epoch, progress.epochs);
  return msg.graph.of(progress.done.toLocaleString("en"), progress.total.toLocaleString("en"), progress.unit ?? "").trim();
}

/** The steps of a run that have begun and are not over, by node. */
export const runningSteps = (run: Run | null): Map<string, RunStep> =>
  new Map(
    (run && isActive(run.status) ? run.steps : [])
      .filter((s) => s.status === "pending" || s.status === "running")
      .map((s) => [s.node_id, s]),
  );

export interface Problem {
  id: string;
  name: string;
  error: string;
  /** False once the node has been deleted from the workflow. */
  present: boolean;
}

/** What went wrong in a run: the nodes that failed, and the ones skipped because of them. */
export function runProblems(run: Run, nodes: ApiNode[]): { failed: Problem[]; skipped: Problem[] } {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const listed = (status: string) =>
    run.steps
      .filter((s) => s.status === status)
      .map((s) => {
        const node = byId.get(s.node_id);
        return { id: s.node_id, name: node ? placeTitle(nodes, node) : msg.graph.aDeletedNode, error: s.error ?? "", present: !!node };
      });
  return { failed: listed("failed"), skipped: listed("skipped") };
}

/**
 * The nodes whose result the last run did not compute: it was kept from an earlier run,
 * as nothing it depends on had changed, or the run did not need the node at all.
 */
export function reusedIn(run: Run | null, nodes: ApiNode[]): Set<string> {
  if (!run) return new Set();
  const steps = new Map(run.steps.map((s) => [s.node_id, s]));
  // While it runs, a node it has not reached yet may still be computed.
  if (isActive(run.status)) return new Set(run.steps.filter((s) => s.reused).map((s) => s.node_id));
  return new Set(
    nodes.filter((n) => n.status === "completed" && (steps.get(n.id)?.reused ?? !steps.has(n.id))).map((n) => n.id),
  );
}

/** Why the last run computed a node again, for the nodes that already had a result. */
export function recomputedIn(run: Run | null): Map<string, string> {
  return new Map((run?.steps ?? []).flatMap((s) => (s.reason ? [[s.node_id, s.reason] as const] : [])));
}

/** Sections of the palette whose nodes are shown by family. */
const BY_FAMILY = new Set(["models", "preprocessors"]);
const FAMILIES = () => new Map([
  ["linear_models", msg.graph.linearModels],
  ["svm", "SVM"],
  ["tree", msg.graph.decisionTrees],
  ["ensemble", msg.graph.ensembles],
  ["naive_bayes", msg.graph.naiveBayes],
  ["knn", msg.graph.nearestNeighbours],
  ["scaler", msg.graph.scalers],
  ["encoder", msg.graph.encoders],
  ["imputer", msg.graph.imputers],
  ["binarizer", msg.graph.binarizers],
]);
export const familyName = (family: string) => FAMILIES().get(family) ?? portLabel(family);

/** A palette section's nodes: one group per family where it has them, else a single group. */
export function familyGroups(section: string, items: Component[]): { family: string | null; items: Component[] }[] {
  if (!BY_FAMILY.has(section)) return [{ family: null, items }];
  const groups = new Map<string, Component[]>();
  for (const item of items) groups.set(item.family, [...(groups.get(item.family) ?? []), item]);
  return [...groups].map(([family, members]) => ({ family, items: members }));
}

// ── Turning a node ──────────────────────────────────────────────────

const CLOCKWISE: Direction[] = ["right", "down", "left", "up"];

export type Turn = "flipX" | "flipY" | "rotateRight" | "rotateLeft";

export const directionOf = (node: ApiNode): Direction => node.gui_meta?.direction ?? "right";
export const isVertical = (direction: Direction) => direction === "down" || direction === "up";

/** A flip only does something along the line the ports are on. */
export const canTurn = (direction: Direction, turn: Turn) =>
  turn === "flipX" ? !isVertical(direction) : turn === "flipY" ? isVertical(direction) : true;

export function turned(direction: Direction, turn: Turn): Direction {
  if (!canTurn(direction, turn)) return direction;
  const steps = turn === "rotateRight" ? 1 : turn === "rotateLeft" ? 3 : 2;
  return CLOCKWISE[(CLOCKWISE.indexOf(direction) + steps) % 4]!;
}

// ── Describing results ──────────────────────────────────────────────

const number = new Intl.NumberFormat("en", { maximumSignificantDigits: 4 });

export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "–";
  if (typeof value === "number") return number.format(value);
  return String(value);
}

export function describe(output: Output): string {
  switch (output.kind) {
    case "array":
      return output.shape?.join(" × ") || "empty";
    case "scalar":
      return formatValue(output.value);
    case "network":
      return output.parameters
        ? msg.graph.weights(number.format(output.parameters))
        : msg.graph.layers(output.layers?.length ?? 0);
    case "model":
    case "object":
      return output.class ?? msg.graph.object;
    default:
      return "empty";
  }
}

/** What a Response gives back for one row. Its size, like other data has, would look like an answer itself. */
export function answerOf(output: Output): string {
  if (output.kind === "scalar") return msg.graph.answer(formatValue(output.value));
  const [row] = output.rows ?? [];
  if (output.kind !== "array" || !row || output.shape?.[0] !== 1) return describe(output);
  return msg.graph.answer(row.map(formatValue).join(", "));
}

// ── The canvas ──

/** How far a node can be from the middle, in every direction. The API has the same limit (`schemas/request.py`). */
const FARTHEST = 10_000;
export const WHOLE_CANVAS: [[number, number], [number, number]] = [[-FARTHEST, -FARTHEST], [FARTHEST, FARTHEST]];
const CARD = 200;
/** How much of what is on the screen can be empty canvas past the last node. */
const EMPTY = 0.85;

/**
 * The part of the canvas to move around in, when this much of it is on the screen. It grows with the workflow, and
 * a node can always be seen.
 */
export function roomAround(nodes: ApiNode[], width: number, height: number): [[number, number], [number, number]] {
  const cards = nodes.filter((n) => !n.parent_id);
  const side = (key: "location_x" | "location_y", seen: number) => {
    const room = seen * EMPTY;
    const all = cards.map((n) => n.gui_meta?.[key] ?? 0);
    if (!all.length) return [-room, seen + room] as const;
    const within = (value: number) => Math.max(-FARTHEST, Math.min(FARTHEST, value));
    return [within(Math.min(...all)) - room, within(Math.max(...all)) + CARD + room] as const;
  };
  const [x, y] = [side("location_x", width), side("location_y", height)];
  return [[x[0], y[0]], [x[1], y[1]]];
}

// ── Parameters ──────────────────────────────────────────────────────

export function showParam(value: unknown): string {
  if (value === null || value === undefined) return "";
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** Turn what was typed into a value, or throw with a message that says what is expected. */
export function parseParam(type: string, text: string): unknown {
  const value = text.trim();
  if (value === "") return type === "str" || type.startsWith("path") ? "" : null;
  const toNumber = (part: string) => {
    const n = Number(part);
    if (part === "" || !Number.isFinite(n)) throw new Error(msg.graph.enterANumber);
    return n;
  };
  const toInteger = (part: string) => {
    const n = toNumber(part);
    if (!Number.isInteger(n)) throw new Error(msg.graph.enterAWholeNumber);
    return n;
  };
  const parts = () => value.replace(/^[[(]|[\])]$/g, "").split(",").map((p) => p.trim()).filter(Boolean);
  if (type === "int") return toInteger(value);
  if (type === "float") return toNumber(value);
  if (type === "tuple") return parts().map(toNumber);
  if (type === "list_int") return parts().map(toInteger);
  if (type === "list_str") return parts();
  return value;
}

export const changedParams = (node: ApiNode, name: string, value: unknown): Params => ({
  // The server replaces the whole object, so everything else has to be sent along.
  ...(node.params ?? {}),
  [name]: value,
});

/** Two values of a parameter are the same; one that is missing counts as empty. */
export const sameParam = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** A line through the points that cuts its corners at 45 degrees; short steps become one slope. */
export function slanted(points: readonly (readonly [number, number])[]): string {
  const last = points.length - 1;
  let path = `M${points[0]!.join(" ")}`;
  for (let i = 1; i < last; i++) {
    const [x, y] = points[i]!;
    const arm = (to: number) => {
      const [tx, ty] = points[to]!;
      const length = Math.hypot(tx - x, ty - y);
      // Two corners share the piece between them; at an end, a short straight piece stays.
      const room = to === 0 || to === last ? Math.max(0, length - 12) : length / 2;
      return { room, dx: (tx - x) / (length || 1), dy: (ty - y) / (length || 1) };
    };
    const [a, b] = [arm(i - 1), arm(i + 1)];
    const cut = Math.min(a.room, b.room);
    path += `L${x + a.dx * cut} ${y + a.dy * cut}L${x + b.dx * cut} ${y + b.dy * cut}`;
  }
  return `${path}L${points[last]!.join(" ")}`;
}
