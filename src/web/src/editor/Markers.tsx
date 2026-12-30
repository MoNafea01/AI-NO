import { msg } from "../i18n";
import { Position, useViewportStore } from "@xyflow/react";
import { createContext, type KeyboardEvent, useContext, useEffect, useRef } from "react";
import type { Carries, Marker } from "../graph";

/** What the markers of one cable say. */
export interface MarkerEnds {
  label: string;
  from: string;
  to: string;
  /** Every cable that the marker at the output stands for. */
  group: string[];
}

export const MarkerActions = createContext<{
  /** Cables to show for as long as the pointer is on one of their markers. */
  lit: string[];
  light: (ids: string[]) => void;
  /** Go to the other end: of the next cable, if there are several. */
  follow: (ids: string[], to: "source" | "target") => void;
  /** Select one of the cables, without moving. */
  select: (ids: string[]) => void;
  show: (id: string, asMarkers: boolean) => void;
}>({ lit: [], light: () => {}, follow: () => {}, select: () => {}, show: () => {} });

const OUTWARD: Record<Position, [number, number, string]> = {
  [Position.Right]: [9, 0, "translate(0, -50%)"],
  [Position.Left]: [-9, 0, "translate(-100%, -50%)"],
  [Position.Bottom]: [0, 9, "translate(-50%, 0)"],
  [Position.Top]: [0, -9, "translate(-50%, -100%)"],
};

/** Stands beside a port for a cable that is not drawn. */
export function MarkerChip(props: {
  end: "source" | "target";
  id: string;
  x: number;
  y: number;
  side: Position;
  carries: Carries;
  old: boolean;
  reading: string;
  marker: MarkerEnds;
  /** Its cable is the only thing selected. */
  alone?: boolean;
}) {
  const { end, side, marker } = props;
  const { lit, light, follow, select, show } = useContext(MarkerActions);
  const ids = end === "source" ? marker.group : [props.id];
  const [dx, dy, shift] = OUTWARD[side];
  const go = () => follow(ids, end === "source" ? "target" : "source");
  const upright = side === Position.Top || side === Position.Bottom;
  const several = ids.length > 1;
  const where = end === "target" ? msg.markers.from(marker.from) : several ? msg.markers.toNodes(ids.length) : msg.markers.to(marker.to);
  const text = msg.markers.doubleClickToGo(where, props.reading && `, ${props.reading}`, several ? msg.markers.toTheNextOne : "there");
  return (
    <div
      className={`marker nodrag nopan${upright ? " upright" : ""}`}
      style={{ transform: `translate(${props.x + dx}px, ${props.y + dy}px) ${shift}` }}
    >
      <button
        type="button"
        className={`marker-chip ${props.carries}${props.old ? " old" : ""}${ids.some((id) => lit.includes(id)) ? " lit" : ""}`}
        title={text}
        aria-label={`${marker.label}. ${text}`}
        onPointerEnter={() => light(ids)}
        onPointerLeave={() => light([])}
        onFocus={(e) => e.currentTarget.matches(":focus-visible") && light(ids)}
        onBlur={() => light([])}
        // One click only selects, so that the canvas does not jump by accident. Enter has no second click.
        onClick={(e) => (e.detail === 0 ? go() : select(ids))}
        onDoubleClick={go}
      >
        <bdi>{marker.label}</bdi>
        {end === "source" && several && <small>×{ids.length}</small>}
      </button>
      {props.alone && (
        <button type="button" className="wire-action" onClick={() => show(props.id, false)}>
          {msg.markers.showAsCable}
        </button>
      )}
    </div>
  );
}

/** The markers that an empty input can take, to connect it without drawing a cable. */
export function MarkerPicker(props: {
  /** Where the input is on the canvas. */
  at: { x: number; y: number };
  markers: Marker[];
  onPick: (marker: Marker) => void;
  onClose: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const { at, onClose } = props;
  // It moves with the canvas, which makes room for the side panel after the click.
  const [dx, dy, zoom] = useViewportStore((s) => s.transform);
  const { width, height } = useViewportStore();
  const [x, y] = [at.x * zoom + dx, at.y * zoom + dy];
  useEffect(() => {
    root.current?.querySelector("button")?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) onClose();
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [onClose]);

  function onKeyDown(event: KeyboardEvent) {
    event.stopPropagation(); // the canvas uses the same keys
    if (event.key === "Escape") return onClose();
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const all = [...root.current!.querySelectorAll("button")];
    all[(all.indexOf(document.activeElement as HTMLButtonElement) + step + all.length) % all.length]?.focus();
  }

  return (
    <div
      ref={root}
      role="menu"
      aria-label={msg.markers.connectToAMarker}
      className="menu-items marker-picker nodrag nopan nowheel"
      style={{
        left: Math.max(8, Math.min(x, width - 230)),
        ...(y > height / 2 ? { top: "auto", bottom: height - y + 12 } : { top: y + 12 }),
      }}
      onKeyDown={onKeyDown}
    >
      <small>{msg.markers.connectTo}</small>
      {props.markers.map((m) => (
        <button key={`${m.source}:${m.sourcePort}`} type="button" role="menuitem" onClick={() => props.onPick(m)}>
          <bdi>{m.label}</bdi> {!m.label.includes(m.from) && <small>{msg.markers.from2} <bdi>{m.from}</bdi></small>}
        </button>
      ))}
    </div>
  );
}
