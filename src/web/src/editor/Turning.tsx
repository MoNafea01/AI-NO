import { msg } from "../i18n";
import { useEffect } from "react";
import type { Direction } from "../api";
import { canTurn, type Turn } from "../graph";

const ARROW = "M13.5 3.5v4h-4"; // the head of the rotation arrow
const TURNS: { turn: Turn; label: string; keys: string; paths: string[]; mirrored?: boolean }[] = [
  { turn: "flipX", get label() { return msg.turning.flipHorizontally; }, keys: "H", paths: ["M8 2v12", "M5.5 4.5v7L1.5 11.5z", "M10.5 4.5v7l4 0z"] },
  { turn: "flipY", get label() { return msg.turning.flipVertically; }, keys: "V", paths: ["M2 8h12", "M4.5 5.5h7L11.5 1.5z", "M4.5 10.5h7l0 4z"] },
  { turn: "rotateLeft", get label() { return msg.turning.rotateLeft; }, keys: "Shift+R", paths: ["M13 7.5A5.2 5.2 0 1 0 12 11.5", ARROW], mirrored: true },
  { turn: "rotateRight", get label() { return msg.turning.rotateRight; }, keys: "R", paths: ["M13 7.5A5.2 5.2 0 1 0 12 11.5", ARROW] },
];

export function TurnButtons({ direction, onTurn }: { direction: Direction; onTurn: (turn: Turn) => void }) {
  return (
    <div className="turn-buttons" role="group" aria-label={msg.turning.portPositions}>
      {TURNS.map(({ turn, label, keys, paths, mirrored }) => (
        <button
          key={turn}
          aria-label={label}
          title={canTurn(direction, turn) ? `${label} (${keys})` : msg.turning.rotateTheNodeFirst(label)}
          disabled={!canTurn(direction, turn)}
          onClick={() => onTurn(turn)}
        >
          <svg viewBox="0 0 16 16" aria-hidden="true" transform={mirrored ? "scale(-1 1)" : undefined}>
            {paths.map((d) => (
              <path key={d} d={d} />
            ))}
          </svg>
        </button>
      ))}
    </div>
  );
}

/** H, V, R and Shift+R. Goes by the key's place, so it also works with an Arabic layout. */
export function useTurnKeys(onTurn: (turn: Turn) => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if ((event.target as Element).closest?.("input, select, textarea, dialog, [role=menu]")) return;
      if (document.querySelector("dialog[open]")) return;
      const turn = { KeyH: "flipX", KeyV: "flipY", KeyR: event.shiftKey ? "rotateLeft" : "rotateRight" }[event.code];
      if (turn) onTurn(turn as Turn);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onTurn]);
}
