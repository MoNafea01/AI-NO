import { BaseEdge, type Edge, EdgeLabelRenderer, type EdgeProps, getBezierPath, getSmoothStepPath, Position } from "@xyflow/react";
import { useAppearance } from "../appearance";
import { type Carries, slanted } from "../graph";

export type WireEdge = Edge<{ carries: Carries; reading: string; flowing: boolean; old: boolean }, "wire">;

const OPPOSITE = {
  [Position.Left]: Position.Right,
  [Position.Right]: Position.Left,
  [Position.Top]: Position.Bottom,
  [Position.Bottom]: Position.Top,
};

/** Straight runs with rounded corners, as in a circuit drawing. */
function tracePath(props: EdgeProps<WireEdge>) {
  // Cables that leave the same node turn at different points, so that they never lie on each other.
  const port = Number(props.sourceHandleId?.split(":")[1] ?? 0);
  const { sourceX, sourceY, targetX, targetY, sourcePosition: from, targetPosition: to } = props;
  const vertical = from === Position.Top || from === Position.Bottom;
  const forward = from === Position.Right || from === Position.Bottom ? 1 : -1;
  const lane = ((vertical ? targetX > sourceX : targetY > sourceY) ? 3 - port : port) * 11;
  // How far the target is in the direction the cable leaves, if the two ports face each other.
  const gap = to === OPPOSITE[from] ? forward * (vertical ? targetY - sourceY : targetX - sourceX) : 0;
  const turn = forward * (gap / 2 + (lane - 16) * Math.min(1, gap / 100));
  return getSmoothStepPath({
    ...props,
    borderRadius: 10,
    offset: gap > 40 ? 6 : 16 + lane,
    centerX: gap > 40 && !vertical ? sourceX + turn : undefined,
    centerY: gap > 40 && vertical ? sourceY + turn : undefined,
  });
}

/** The same runs with their corners cut, as on a metro map. */
function metroPath(props: EdgeProps<WireEdge>): ReturnType<typeof tracePath> {
  const [trace, ...label] = tracePath(props);
  // Each corner of the trace is the control point of a small curve.
  const corners = [...trace.matchAll(/Q\s*([-\d.e]+)[ ,]+([-\d.e]+)/g)].map((m) => [Number(m[1]), Number(m[2])] as const);
  return [slanted([[props.sourceX, props.sourceY], ...corners, [props.targetX, props.targetY]]), ...label];
}

const PATHS = { bench: getBezierPath, circuit: tracePath, metro: metroPath };

/** A cable, coloured by what it carries and labelled with what went through it. */
export function Wire(props: EdgeProps<WireEdge>) {
  const { theme } = useAppearance();
  const [path, x, y] = PATHS[theme](props);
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
