/** Pure functions over the catalog and the graph: ports, connections, derived state. */

import type { ApiNode, Component, NodeResult, Output, Params, PortDef, Ports } from "./api";

export type Carries = "data" | "model" | "done";

export interface OutPort {
  ref: string; // "group:port", as used in connections
  name: string;
  carries: Carries;
  extra: boolean; // not shown unless asked for or connected
}
export interface InPort {
  name: string;
  carries: Carries;
}

export const carries = (type: string): Carries =>
  type === "data" ? "data" : type === "trigger" ? "done" : "model";

const plain = (name: string) => name.toLowerCase().replaceAll("_", " ").trim();
export const portLabel = (name: string) => {
  const text = name.replaceAll("_", " ").trim();
  return text.length > 1 ? text[0]!.toUpperCase() + text.slice(1) : text;
};

/** What to call a node in a sentence; one without a name of its own is called after its type. */
export function nodeTitle(node: ApiNode): string {
  const name = node.gui_meta?.displayed_name;
  return !name || name === node.node_name ? portLabel(node.node_name) : name;
}

/** The catalog offers a four-way join, but the engine joins two datasets. */
const inputGroups = (component: Component) =>
  component.name === "joiner"
    ? (component.inputs ?? []).filter((g) => g.ports.length === 2)
    : (component.inputs ?? []);

/** Input groups are alternatives that overlap ("X and y", "X only"): show each port once. */
export function inputPorts(component: Component | undefined): InPort[] {
  const ports = new Map<string, PortDef>();
  for (const group of component ? inputGroups(component) : []) {
    for (const port of group.ports) if (!ports.has(port.name)) ports.set(port.name, port);
  }
  return [...ports.values()].map((p) => ({ name: p.name, carries: carries(p.type) }));
}

/** The first output group holds what the node makes; the others repackage it. */
export function outputPorts(component: Component | undefined): OutPort[] {
  const seen = new Set<string>();
  const ports: OutPort[] = [];
  (component?.outputs ?? []).forEach((group, g) =>
    group.ports.forEach((port, p) => {
      const key = plain(port.name);
      const extra = g > 0;
      if (extra && seen.has(key)) return;
      seen.add(key);
      ports.push({ ref: `${g}:${p}`, name: port.name, carries: carries(port.type), extra });
    }),
  );
  return ports;
}

/** Any port the catalog has, including those `outputPorts` leaves out as duplicates. */
export function findOutput(component: Component | undefined, ref: string): OutPort | undefined {
  const [g, p] = ref.split(":").map(Number);
  const port = component?.outputs?.[g ?? -1]?.ports[p ?? -1];
  return port && { ref, name: port.name, carries: carries(port.type), extra: g !== 0 };
}

export interface Connection {
  source: string;
  sourcePort: string;
  target: string;
  input: string;
}

export function connections(nodes: ApiNode[]): Connection[] {
  const ids = new Set(nodes.map((n) => n.id));
  return nodes.flatMap((node) =>
    Object.entries(node.in_ports ?? {}).flatMap(([input, ref]) => {
      const [source = "", ...port] = ref.split(":");
      return ids.has(source)
        ? [{ source, sourcePort: port.join(":") || "0:0", target: node.id, input }]
        : [];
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

export function canConnect(
  nodes: ApiNode[],
  components: Map<string, Component>,
  edge: Connection,
): boolean {
  const source = nodes.find((n) => n.id === edge.source);
  const target = nodes.find((n) => n.id === edge.target);
  if (!source || !target || source === target) return false;
  const from = findOutput(components.get(source.node_name), edge.sourcePort);
  const to = inputPorts(components.get(target.node_name)).find((p) => p.name === edge.input);
  if (!from || !to || from.carries !== to.carries) return false;
  return !downstream(nodes, target.id).has(source.id); // no cycles
}

/** Ports without any reference to the given nodes; the same object if there is none. */
export function withoutRefs(ports: Ports | null, ids: Set<string>): Ports {
  const entries = Object.entries(ports ?? {});
  const kept = entries.filter(([, ref]) => !ids.has(ref.split(":")[0]!));
  return kept.length === entries.length ? (ports ?? {}) : Object.fromEntries(kept);
}

/** Inputs that still need a cable. These nodes take any one of their inputs. */
export function missingInputs(node: ApiNode, component: Component | undefined): string[] {
  const connected = node.in_ports ?? {};
  const missing = inputPorts(component).filter((p) => !connected[p.name]);
  const anyOne = ["node_saver", "node_template_saver", "train_test_splitter"];
  if (anyOne.includes(node.node_name) && Object.keys(connected).length) return [];
  return missing.map((p) => portLabel(p.name));
}

/** Nodes whose own result is complete but based on something that has changed since. */
export function outdated(nodes: ApiNode[]): Set<string> {
  const result = new Set<string>();
  for (const node of nodes) {
    if (node.status === "completed") continue;
    for (const id of downstream(nodes, node.id)) if (id !== node.id) result.add(id);
  }
  return result;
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
        ? `${number.format(output.parameters)} weights`
        : `${output.layers?.length ?? 0} layers`;
    case "model":
    case "object":
      return output.class ?? "Object";
    default:
      return "empty";
  }
}

/** The stored output behind a port; aliases of group 0 are matched by name. */
export function outputAt(
  result: NodeResult | undefined,
  component: Component | undefined,
  ref: string,
): Output | undefined {
  const direct = result?.outputs.find((o) => o.port === ref);
  if (direct || !result) return direct;
  const name = findOutput(component, ref)?.name;
  const alias = component?.outputs?.[0]?.ports.findIndex((p) => plain(p.name) === plain(name ?? ""));
  return alias === undefined || alias < 0
    ? undefined
    : result.outputs.find((o) => o.port === `0:${alias}`);
}

// ── Parameters ──────────────────────────────────────────────────────

/** Parameters the engine keeps for itself; the user never edits them. */
const INTERNAL = new Set(["model_name", "model_type", "preprocessor_name", "preprocessor_type", "task"]);

export const isInternalParam = (name: string) => INTERNAL.has(name);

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
    if (part === "" || !Number.isFinite(n)) throw new Error("Enter a number");
    return n;
  };
  const toInteger = (part: string) => {
    const n = toNumber(part);
    if (!Number.isInteger(n)) throw new Error("Enter a whole number");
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
