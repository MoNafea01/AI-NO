import { Handle, type Node, type NodeProps, useViewportStore, Position, useUpdateNodeInternals } from "@xyflow/react";
import { useEffect } from "react";
import type { ApiNode, Direction, NodeResult, Run, RunStep } from "../api";
import { answerOf, type Carries, describe, directionOf, doing, isInferenceEnd, isSubflowPort, type Port, portLabel, timeText } from "../graph";
import { Bar, Elapsed } from "./Progress";

export type CardData = {
  node: ApiNode;
  title: string;
  kind: string;
  carries: Carries;
  inputs: Port[];
  outputs: Port[];
  inputLayout: number;
  outputLayout: number;
  result: NodeResult | undefined;
  todo: string;
  outdated: boolean;
  reused: boolean;
  /** Why the last run computed it again, if it had a result before. */
  recomputed: string | undefined;
  /** How many of a subflow's nodes are done. */
  progress: string | undefined;
  /** While it runs, its step in that run. */
  working: { step: RunStep; run: Run } | undefined;
  /** The last run went wrong and its problems are on show: the failed node stands out. */
  alert: boolean;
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

function reading({ node, result, todo, outdated, progress, working, outputs: ports }: CardData): string {
  if (node.status === "running") return progress ? `Running, ${progress}` : doing(working?.step.progress) || WORDS.running;
  if (node.status === "failed" || node.status === "skipped") return WORDS[node.status];
  if (todo) return todo;
  const ran = node.status === "completed" || (node.status === "pending" && !!result?.outputs.length);
  if (ran && (outdated || node.status === "pending")) return "Changed, run again";
  if (!ran) return WORDS[node.status];
  if (!ports.length && !isSubflowPort(node) && !isInferenceEnd(node)) return WORDS.completed; // it works for its side effect, such as saving a file
  // With several outputs the readings are on the cables instead.
  const outputs = result?.outputs ?? [];
  if (node.node_name === "inference_response" && outputs[0]) return answerOf(outputs[0]);
  return outputs.length === 1 ? describe(outputs[0]!) : WORDS.completed;
}

export function NodeCard({ data, selected }: NodeProps<CardNode>) {
  const { node, title, kind, inputs, outputs, outdated, todo } = data;
  // Other ports, or another order, can leave the card as tall as it was, which React Flow would not notice.
  const measure = useUpdateNodeInternals();
  const direction = directionOf(node);
  const [outSide, inSide] = SIDES[direction];
  const shown = [inputs, outputs].map((ports) => ports.map((p) => p.key).join()).join("/");
  useEffect(() => measure(node.id), [measure, node.id, direction, shown]);
  const state = node.status === "completed" && outdated ? "outdated" : node.status;
  const reused = state === "completed" && data.reused;
  const look = `card to-${direction} ${state}${selected ? " selected" : ""}${data.alert ? " alert" : ""}`;
  const zoom = useViewportStore((s) => s.transform[2]);
  const style = { "--port-size": `${44 / zoom}px` } as React.CSSProperties;
  const summary = zoom < 0.85 && (
    <div className="card-summary">
      <strong dir="auto">{title}</strong>
      <span>{state === "outdated" ? "Changed" : WORDS[node.status]}</span>
    </div>
  );
  if (isSubflowPort(node) || isInferenceEnd(node)) {
    // Not a step but an end of the flow, so it does not look like one: a small capsule.
    const isInput = node.node_name === "subflow_input" || node.node_name === "inference_request";
    return (
      <div className={`${look} ports subflow-port`} style={style}>
        {summary}
        <div className={`capsule ${data.carries}`} title={title === kind ? kind : `${kind}: ${title}`}>
          {inputs.map((port) => (
            <Handle key={port.key} type="target" position={inSide} id={port.key} aria-label={`Input ${portLabel(port.name)}`} />
          ))}
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d={isInput ? "M9 2.5h4.5v11H9M2 8h7.5M6.5 5l3 3-3 3" : "M7 2.5H2.5v11H7M6 8h7.5M10.5 5l3 3-3 3"} />
          </svg>
          <div>
            <small>{isInferenceEnd(node) ? "Endpoint" : isInput ? "Input" : "Output"}</small>
            <strong dir="auto">{title}</strong>
            <output className={todo && node.status === "pending" ? "todo" : undefined}>{reading(data)}</output>
          </div>
          {outputs.map((port) => (
            <Handle key={port.key} type="source" position={outSide} id={port.key} aria-label={`Output ${portLabel(port.name)}`} />
          ))}
        </div>
      </div>
    );
  }
  return (
    <div className={look} style={style}>
      {summary}
      <div className={`card-head ${data.carries}`}>
        <strong dir="auto">{title}</strong>
        {title !== kind && <span>{kind}</span>}
      </div>
      <ul className="ports in">
        {inputs.map((port) => (
          <li key={port.key} className={port.carries}>
            <Handle type="target" position={inSide} id={port.key} aria-label={`Input ${portLabel(port.name)}`} />
            <span title={portLabel(port.name)}>{portLabel(port.name)}</span>
          </li>
        ))}
      </ul>
      <ul className="ports out">
        {outputs.map((port) => (
          <li key={port.key} className={port.carries}>
            <span title={portLabel(port.name)}>{portLabel(port.name)}</span>
            <Handle type="source" position={outSide} id={port.key} aria-label={`Output ${portLabel(port.name)}`} />
          </li>
        ))}
      </ul>
      <output className={todo && node.status === "pending" ? "reading todo" : "reading"}>
        {reading(data)}
        {data.working && (
          <>
            {" "}
            <Elapsed since={data.working.step.started_at} ahead={data.working.run.ahead} />
            <Bar progress={data.working.step.progress} />
          </>
        )}
        {state === "completed" && data.result?.seconds != null && (
          <small className="took" title={reused ? "How long it took when it was computed" : "How long it took"}>
            {timeText(data.result.seconds)}
          </small>
        )}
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
