import { Handle, type Node, type NodeProps, NodeToolbar, Position, useUpdateNodeInternals } from "@xyflow/react";
import { useEffect } from "react";
import type { ApiNode, Direction, NodeResult } from "../api";
import { type Carries, describe, directionOf, type InPort, isVertical, type OutPort, portLabel, type Turn } from "../graph";
import { TurnButtons } from "./Turning";

export type CardData = {
  node: ApiNode;
  title: string;
  kind: string;
  carries: Carries;
  inputs: InPort[];
  outputs: OutPort[];
  inputLayout: number;
  outputLayout: number;
  result: NodeResult | undefined;
  todo: string;
  outdated: boolean;
  reused: boolean;
  /** Why the last run computed it again, if it had a result before. */
  recomputed: string | undefined;
  /** How many of a flow's nodes are done. */
  progress: string | undefined;
  /** The last run went wrong and its problems are on show: the failed node stands out. */
  alert: boolean;
  onTurn: (ids: string[], turn: Turn) => void;
};
export type CardNode = Node<CardData, "card">;

/** Where the outputs are, then where the inputs are. */
const SIDES: Record<Direction, [Position, Position]> = {
  right: [Position.Right, Position.Left],
  down: [Position.Bottom, Position.Top],
  left: [Position.Left, Position.Right],
  up: [Position.Top, Position.Bottom],
};

export const WORDS: Record<ApiNode["status"], string> = {
  pending: "Not run yet",
  running: "Running…",
  completed: "Done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Stopped",
};

function reading({ node, result, todo, outdated, progress, outputs: ports }: CardData): string {
  if (node.status === "running") return progress ? `Running, ${progress}` : WORDS.running;
  if (node.status === "failed" || node.status === "skipped") return WORDS[node.status];
  if (todo) return todo;
  const ran = node.status === "completed" || (node.status === "pending" && !!result?.outputs.length);
  if (ran && (outdated || node.status === "pending")) return "Changed, run again";
  if (!ran) return WORDS[node.status];
  if (!ports.length && node.node_name !== "flow_output") return WORDS.completed; // it works for its side effect, such as saving a file
  // With several outputs the readings are on the cables instead.
  const outputs = result?.outputs ?? [];
  return outputs.length === 1 ? describe(outputs[0]!) : WORDS.completed;
}

export function NodeCard({ data, selected }: NodeProps<CardNode>) {
  const { node, title, kind, inputs, outputs, outdated, todo } = data;
  // Another set of ports can leave the card as tall as it was, which React Flow would not notice.
  const measure = useUpdateNodeInternals();
  const direction = directionOf(node);
  const [outSide, inSide] = SIDES[direction];
  useEffect(() => measure(node.id), [measure, node.id, direction, data.inputLayout, data.outputLayout]);
  const state = node.status === "completed" && outdated ? "outdated" : node.status;
  const reused = state === "completed" && data.reused;
  return (
    <div className={`card to-${direction} ${state}${selected ? " selected" : ""}${data.alert ? " alert" : ""}`}>
      <NodeToolbar position={isVertical(direction) ? Position.Left : Position.Top} offset={14}>
        <TurnButtons direction={direction} onTurn={(turn) => data.onTurn([node.id], turn)} />
      </NodeToolbar>
      <div className={`card-head ${data.carries}`}>
        <strong dir="auto">{title}</strong>
        {title !== kind && <span>{kind}</span>}
      </div>
      <ul className="ports in">
        {inputs.map((port) => (
          <li key={port.key} className={port.carries}>
            <Handle type="target" position={inSide} id={port.key} aria-label={`Input ${portLabel(port.name)}`} />
            {portLabel(port.name)}
          </li>
        ))}
      </ul>
      <ul className="ports out">
        {outputs.map((port) => (
          <li key={port.ref} className={port.carries}>
            {portLabel(port.name)}
            <Handle type="source" position={outSide} id={port.ref} aria-label={`Output ${portLabel(port.name)}`} />
          </li>
        ))}
      </ul>
      <output className={todo && node.status === "pending" ? "reading todo" : "reading"}>
        {reading(data)}
        {reused && (
          <small className="reused" title="Nothing it depends on changed, so the last run's result was kept">
            Reused
          </small>
        )}
        {state === "completed" && data.recomputed && (
          <small className="reused" title={data.recomputed}>
            Ran again
          </small>
        )}
      </output>
    </div>
  );
}
