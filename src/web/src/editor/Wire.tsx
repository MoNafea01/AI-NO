import { msg, useT } from "../i18n";
import {
  BaseEdge, type Edge, EdgeLabelRenderer, type EdgeProps, getBezierPath, getSmoothStepPath, Position,
  useEdgesStore, useNodesStore, useViewportStore,
} from "@xyflow/react";
import { useContext } from "react";
import { useAppearance } from "../appearance";
import { type Carries, slanted } from "../graph";
import { MarkerActions, MarkerChip, type MarkerEnds } from "./Markers";

export type WireEdge = Edge<
  {
    carries: Carries;
    reading: string;
    flowing: boolean;
    old: boolean;
    lane: number;
    /** Set if a marker at each end stands for the cable. */
    marker: MarkerEnds | undefined;
  },
  "wire"
>;

const OPPOSITE = {
  [Position.Left]: Position.Right,
  [Position.Right]: Position.Left,
  [Position.Top]: Position.Bottom,
  [Position.Bottom]: Position.Top,
};

/** Straight runs with rounded corners, as in a circuit drawing. */
function tracePath(props: EdgeProps<WireEdge>) {
  // Cables that leave the same node turn at different points, so that they never lie on each other.
  const port = props.data?.lane ?? 0;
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

const PATHS = { bench: getBezierPath, circuit: tracePath, metro: metroPath, atelier: getBezierPath };

/** A cable, coloured by what it carries and labelled with what went through it. */
export function Wire(props: EdgeProps<WireEdge>) {
  useT(); // React Flow keeps what did not change, and the words did
  const { theme } = useAppearance();
  const { lit, show } = useContext(MarkerActions);
  // With several things selected the button would be on every cable between them.
  const onlyCable = useEdgesStore((s) => !!props.selected && s.edges.filter((e) => e.selected).length === 1);
  const alone = !useNodesStore((s) => s.nodes.some((n) => n.selected)) && onlyCable;
  const zoom = useViewportStore((s) => s.transform[2]);
  const [path, x, y] = PATHS[theme](props);
  const { carries = "data", reading, flowing, old, marker } = props.data ?? {};
  const scale = Math.max(1, 1 / zoom);
  const state = `${flowing ? " flowing" : ""}${old ? " old" : ""}${props.selected ? " selected" : ""}`;
  // A cable at work is always drawn, so that a long step is seen to move.
  const drawn = !marker || flowing || props.selected || lit.includes(props.id);
  return (
    <>
      {drawn && (
        <BaseEdge
          id={props.id}
          path={path}
          className={`wire ${carries}${state}${marker ? " of-markers" : ""}`}
          interactionWidth={marker ? 0 : 18}
        />
      )}
      {drawn && reading && zoom < 0.95 && !alone && (
        <text className="wire-focus" textAnchor="middle" transform={`translate(${x} ${y}) scale(${scale})`}>
          {reading}
        </text>
      )}
      <EdgeLabelRenderer>
        {drawn && reading && (zoom >= 0.95 || alone) && (
          <span
            className={`wire-reading ${carries}${old ? " old" : ""}`}
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px) scale(${scale})` }}
          >
            {reading}
          </span>
        )}
        {alone && !marker && (
          <button
            type="button"
            className="wire-action nodrag nopan"
            style={{ transformOrigin: "top center", transform: `translate(-50%, ${14 * scale}px) translate(${x}px, ${y}px) scale(${scale})` }}
            title={msg.wire.hideThisCableAnd}
            onClick={() => show(props.id, true)}
          >
            {msg.wire.showAsMarkers}
          </button>
        )}
        {marker && marker.group[0] === props.id && (
          <MarkerChip end="source" id={props.id} x={props.sourceX} y={props.sourceY} side={props.sourcePosition}
            carries={carries} old={!!old} reading={reading ?? ""} marker={marker} />
        )}
        {marker && (
          <MarkerChip end="target" id={props.id} x={props.targetX} y={props.targetY} side={props.targetPosition}
            carries={carries} old={!!old} reading={reading ?? ""} marker={marker} alone={alone} />
        )}
      </EdgeLabelRenderer>
    </>
  );
}
