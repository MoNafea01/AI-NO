import { msg } from "../i18n";
import { type KeyboardEvent, type PointerEvent, useRef, useState } from "react";
import { type Port, portLabel } from "../graph";

/** The ports of one side of a node, to drag into another order. The arrow keys move the one in focus. */
export function PortOrder(props: { label: string; ports: Port[]; onChange: (keys: string[]) => void }) {
  const list = useRef<HTMLUListElement>(null);
  // While one is dragged: it, and where everything would be if it was dropped now.
  const [drag, setDrag] = useState<{ key: string; keys: string[] } | null>(null);
  const keys = props.ports.map((p) => p.key);
  const shown = drag ? drag.keys.flatMap((key) => props.ports.find((p) => p.key === key) ?? []) : props.ports;

  function moved(all: string[], key: string, to: number): string[] {
    const others = all.filter((k) => k !== key);
    return [...others.slice(0, to), key, ...others.slice(to)];
  }

  function onPointerMove(event: PointerEvent) {
    if (!drag) return;
    // Its place is after every other one whose middle is above the pointer.
    const rows = [...list.current!.children] as HTMLElement[];
    const above = rows.filter((row, i) => {
      const { top, height } = row.getBoundingClientRect();
      return drag.keys[i] !== drag.key && top + height / 2 < event.clientY;
    });
    const next = moved(drag.keys, drag.key, above.length);
    if (next.join() !== drag.keys.join()) setDrag({ ...drag, keys: next });
  }

  function drop() {
    if (!drag) return;
    setDrag(null);
    if (drag.keys.join() !== keys.join()) props.onChange(drag.keys);
  }

  function onKeyDown(event: KeyboardEvent, key: string) {
    if (event.key === "Escape" && drag) {
      event.stopPropagation();
      return setDrag(null);
    }
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!step || drag) return;
    event.preventDefault();
    event.stopPropagation(); // the canvas moves the selected node with the arrows
    const to = keys.indexOf(key) + step;
    if (to >= 0 && to < keys.length) props.onChange(moved(keys, key, to));
  }

  return (
    <ul className="port-order" ref={list} aria-label={msg.portOrder.orderOfThe(props.label.toLowerCase())}>
      {shown.map((port, i) => (
        <li key={port.key} className={`${port.carries}${drag?.key === port.key ? " dragged" : ""}`}>
          <button
            type="button"
            title={msg.portOrder.dragToMoveOr}
            aria-label={msg.portOrder.ofUseTheArrow(portLabel(port.name), i + 1, shown.length)}
            onPointerDown={(e) => {
              if (e.button) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              setDrag({ key: port.key, keys });
            }}
            onPointerMove={onPointerMove}
            onPointerUp={drop}
            onPointerCancel={() => setDrag(null)}
            onKeyDown={(e) => onKeyDown(e, port.key)}
          >
            <svg viewBox="0 0 10 16" aria-hidden="true">
              <path d="M3 3v.01M7 3v.01M3 8v.01M7 8v.01M3 13v.01M7 13v.01" />
            </svg>
            <span dir="auto">{portLabel(port.name)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
