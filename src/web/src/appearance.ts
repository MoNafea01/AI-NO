import { useSyncExternalStore } from "react";

export const THEMES = [
  { id: "bench", label: "Patch bench", note: "Quiet surfaces and curved cables" },
  { id: "circuit", label: "Circuit drawing", note: "Coloured nodes on a ruled sheet" },
  { id: "metro", label: "Metro map", note: "Thick lines that turn at 45°" },
] as const;
export const MODES = [
  { id: "system", label: "System" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
] as const;

export interface Appearance {
  theme: (typeof THEMES)[number]["id"];
  mode: (typeof MODES)[number]["id"];
}

const KEY = "aino.appearance"; // index.html reads it too, so that the first paint is already right

/** What was saved, or the defaults for anything missing or unknown. */
export function parseAppearance(saved: string | null): Appearance {
  let data: Partial<Appearance> | null = null;
  try {
    data = JSON.parse(saved ?? "null");
  } catch {
    // Not ours, or damaged: use the defaults.
  }
  return {
    theme: THEMES.find((t) => t.id === data?.theme)?.id ?? "bench",
    mode: MODES.find((m) => m.id === data?.mode)?.id ?? "system",
  };
}

function load(): Appearance {
  try {
    return parseAppearance(localStorage.getItem(KEY));
  } catch {
    return parseAppearance(null); // storage is blocked
  }
}

let current = load();
const listeners = new Set<() => void>();

function paint() {
  Object.assign(document.documentElement.dataset, current);
}

function change(next: Appearance) {
  current = next;
  paint();
  for (const listener of listeners) listener();
}

export function setAppearance(patch: Partial<Appearance>) {
  const next = { ...current, ...patch };
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // Storage is blocked: the choice lasts until the page is closed.
  }
  change(next);
}

/** Applies the saved choice and follows the other tabs. */
export function startAppearance() {
  paint();
  window.addEventListener("storage", (event) => {
    if (event.key === KEY || event.key === null) change(load());
  });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
export const useAppearance = () => useSyncExternalStore(subscribe, () => current);
