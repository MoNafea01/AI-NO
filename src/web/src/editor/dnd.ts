import type { DragEvent } from "react";
import type { Saved } from "../api";

/** What can be added to a workflow. */
export type NewNode =
  | { kind: "component"; name: string }
  | { kind: "file"; name: string }
  | { kind: "subflow"; id: string; name: string }
  | { kind: "trained"; id: string; name: string }
  | { kind: "saved"; id: string; name: string; outputs: Saved["outputs"] };

/** Marks what is dragged from the palette onto the canvas. */
export const DRAG_TYPE = "application/x-aino-node";

export const dragged = (item: NewNode) => ({
  draggable: true,
  onDragStart: (event: DragEvent) => {
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(item));
    event.dataTransfer.effectAllowed = "copyMove"; // onto the canvas, or into the bin
  },
});
