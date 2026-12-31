import { useSyncExternalStore } from "react";

/** Whether the introduction on the first page was put away, in this browser. */
const KEY = "aino.intro-hidden";
const listeners = new Set<() => void>();
let kept = false;

export function introHidden(): boolean {
  try {
    return localStorage.getItem(KEY) !== null;
  } catch {
    return kept; // storage is blocked: it lasts as long as the page
  }
}

function keep(hidden: boolean) {
  kept = hidden;
  try {
    if (hidden) localStorage.setItem(KEY, "1");
    else localStorage.removeItem(KEY);
  } catch {
    // Storage is blocked.
  }
  for (const listener of listeners) listener();
}
export const hideIntro = () => keep(true);
export const showIntro = () => keep(false);

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
export const useIntroHidden = () => useSyncExternalStore(subscribe, introHidden);
