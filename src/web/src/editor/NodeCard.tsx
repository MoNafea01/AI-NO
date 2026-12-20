import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";
import type { ApiNode, NodeResult } from "../api";
import { describe, type InPort, type OutPort, portLabel } from "../graph";

export type CardData = {
  node: ApiNode;
  title: string;
  kind: string;
  inputs: InPort[];
  outputs: OutPort[];
  hidden: number;
  result: NodeResult | undefined;
  missing: string[];
  outdated: boolean;
  onMore: (id: string) => void;
};
export type CardNode = Node<CardData, "card">;

const WORDS: Record<ApiNode["status"], string> = {
  pending: "Not run yet",
  running: "Running…",
  completed: "Done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Stopped",
};

function reading({ node, result, missing, outdated }: CardData): string {
  if (node.status === "running") return WORDS.running;
  if (node.status === "failed" || node.status === "skipped") return WORDS[node.status];
  if (missing.length) return `Connect ${missing.join(", ")}`;
  const ran = node.status === "completed" || (node.status === "pending" && !!result?.outputs.length);
  if (ran && (outdated || node.status === "pending")) return "Changed, run again";
  if (!ran) return WORDS[node.status];
  // With several outputs the readings are on the cables instead.
  const outputs = result?.outputs ?? [];
  return outputs.length === 1 ? describe(outputs[0]!) : WORDS.completed;
}

export function NodeCard({ data, selected }: NodeProps<CardNode>) {
  const { node, title, kind, inputs, outputs, hidden, outdated, missing } = data;
  const state = node.status === "completed" && outdated ? "outdated" : node.status;
  return (
    <div className={`card ${state}${selected ? " selected" : ""}`}>
      <div className="card-head">
        <strong dir="auto">{title}</strong>
        {title !== kind && <span>{kind}</span>}
      </div>
      <div className="card-ports">
        <ul>
          {inputs.map((port) => (
            <li key={port.name} className={port.carries}>
              <Handle type="target" position={Position.Left} id={port.name} aria-label={`Input ${portLabel(port.name)}`} />
              {portLabel(port.name)}
            </li>
          ))}
        </ul>
        <ul className="out">
          {outputs.map((port) => (
            <li key={port.ref} className={port.carries}>
              {portLabel(port.name)}
              <Handle type="source" position={Position.Right} id={port.ref} aria-label={`Output ${portLabel(port.name)}`} />
            </li>
          ))}
          {hidden > 0 && (
            <li>
              <button className="more nodrag" onClick={() => data.onMore(node.id)}>
                {hidden} more
              </button>
            </li>
          )}
        </ul>
      </div>
      <output className={missing.length && node.status === "pending" ? "reading todo" : "reading"}>
        {reading(data)}
      </output>
    </div>
  );
}
