import { BaseEdge, type Edge, EdgeLabelRenderer, type EdgeProps, getBezierPath } from "@xyflow/react";
import type { Carries } from "../graph";

export type WireEdge = Edge<{ carries: Carries; reading: string; flowing: boolean; old: boolean }, "wire">;

/** A cable, coloured by what it carries and labelled with what went through it. */
export function Wire(props: EdgeProps<WireEdge>) {
  const [path, x, y] = getBezierPath(props);
  const { carries = "data", reading, flowing, old } = props.data ?? {};
  const state = `${flowing ? " flowing" : ""}${old ? " old" : ""}${props.selected ? " selected" : ""}`;
  return (
    <>
      <BaseEdge id={props.id} path={path} className={`wire ${carries}${state}`} interactionWidth={18} />
      {reading && (
        <EdgeLabelRenderer>
          <span
            className={`wire-reading ${carries}${old ? " old" : ""}`}
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
          >
            {reading}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  );
}
