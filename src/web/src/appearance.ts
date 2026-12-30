import { type Language, msg, parseLanguage, setLanguage } from "./i18n";
import { useSyncExternalStore } from "react";
import { api } from "./api";
import { type Colours, type Part, parseColours, tokens } from "./colours";

export const THEMES = [
  { id: "bench", get label() { return msg.appearance.patchBench; }, get note() { return msg.appearance.quietSurfacesAndCurved; } },
  { id: "circuit", get label() { return msg.appearance.circuitDrawing; }, get note() { return msg.appearance.colouredNodesOnA; } },
  { id: "metro", get label() { return msg.appearance.metroMap; }, get note() { return msg.appearance.thickLinesThatTurn; } },
  { id: "atelier", get label() { return msg.appearance.atelier; }, get note() { return msg.appearance.warmPaperInkAnd; } },
] as const;
export const MODES = [
  { id: "system", get label() { return msg.appearance.system; } },
  { id: "light", get label() { return msg.appearance.light; } },
  { id: "dark", get label() { return msg.appearance.dark; } },
] as const;

type Theme = (typeof THEMES)[number]["id"];
type Shade = "light" | "dark";
/** The user's own colours, apart for each theme and for light and dark. */
type Custom = Partial<Record<Theme, Partial<Record<Shade, Colours>>>>;

export interface Appearance {
  theme: Theme;
  mode: (typeof MODES)[number]["id"];
  colours: Custom;
  language: Language;
}
/**
 * `updatedAt` says which copy is newer: this browser's or the account's. It is null
 * when this copy is not a choice of the signed-in user.
 */
interface Kept extends Appearance {
  updatedAt: string | null;
}

const KEY = "aino.appearance"; // index.html reads it too, so that the first paint is already right

/** What was saved, or the defaults for anything missing or unknown. */
export function parseAppearance(saved: unknown): Appearance {
  const data = (saved && typeof saved === "object" ? saved : {}) as Partial<Record<keyof Appearance, unknown>>;
  const custom = (data.colours ?? {}) as Record<string, Record<string, unknown> | undefined>;
  const colours: Custom = {};
  for (const { id } of THEMES) {
    for (const shade of ["light", "dark"] as const) {
      const own = parseColours(custom[id]?.[shade]);
      if (Object.keys(own).length) colours[id] = { ...colours[id], [shade]: own };
    }
  }
  return {
    theme: THEMES.find((t) => t.id === data.theme)?.id ?? "bench",
    mode: MODES.find((m) => m.id === data.mode)?.id ?? "system",
    colours,
    language: parseLanguage(data.language),
  };
}

function load(): Kept {
  let data: Record<string, unknown> | null = null;
  try {
    data = JSON.parse(localStorage.getItem(KEY) ?? "null");
  } catch {
    // Storage is blocked, or what is there is damaged: use the defaults.
  }
  const time = data?.updatedAt;
  return {
    ...parseAppearance(data),
    updatedAt: typeof time === "string" ? time : null,
  };
}

let current = load();
const listeners = new Set<() => void>();
const systemDark = () => window.matchMedia("(prefers-color-scheme: dark)");

export const isDark = ({ mode }: Pick<Appearance, "mode">) =>
  mode === "dark" || (mode === "system" && systemDark().matches);
const shadeOf = (look: Appearance): Shade => (isDark(look) ? "dark" : "light");

/** The user's colours for a theme, as style tokens. */
export const tokensOf = (look: Appearance, theme: Theme, shade = shadeOf(look)) =>
  tokens(look.colours[theme]?.[shade] ?? {}, theme);

let painted: string[] = [];
function paint() {
  setLanguage(current.language);
  const root = document.documentElement;
  Object.assign(root.dataset, { theme: current.theme, mode: current.mode });
  const style = tokensOf(current, current.theme);
  // The first time, this includes what index.html has set.
  for (const name of painted.length ? painted : [...root.style]) root.style.removeProperty(name);
  for (const [name, value] of Object.entries(style)) root.style.setProperty(name, value);
  painted = Object.keys(style);
}

function change(next: Kept) {
  current = next;
  paint();
  for (const listener of listeners) listener();
}

function keep(next: Kept) {
  const vars = { light: tokensOf(next, next.theme, "light"), dark: tokensOf(next, next.theme, "dark") };
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...next, vars }));
  } catch {
    // Storage is blocked: the account still has it.
  }
  change(next);
}

export function setAppearance(patch: Partial<Appearance>) {
  // Later than the copy it replaces, even if this computer's clock is behind.
  const last = current.updatedAt ? Date.parse(current.updatedAt) : 0;
  keep({ ...current, ...patch, updatedAt: new Date(Math.max(Date.now(), last + 1)).toISOString() });
  clearTimeout(sending);
  sending = setTimeout(() => void sendAppearance(), 600); // dragging in a colour picker makes many changes
}

/** Changes one colour of the theme in use, for the light or dark that is on now; without one, back to the theme's. */
export function setColour(part: Part, colour: string | undefined) {
  const { [part]: _, ...others } = current.colours[current.theme]?.[shadeOf(current)] ?? {};
  setColours(colour ? { ...others, [part]: colour } : others);
}
export function setColours(own: Colours) {
  const { theme, colours } = current;
  setAppearance({ colours: { ...colours, [theme]: { ...colours[theme], [shadeOf(current)]: own } } });
}

// ── The account's copy ──────────────────────────────────────────────

let sending: ReturnType<typeof setTimeout> | undefined;
let unsent = false;

function setUnsent(value: boolean) {
  if (unsent === value) return;
  unsent = value;
  for (const listener of listeners) listener();
}

/** Takes the account's copy if it is newer than this one. */
function take(saved: { appearance: unknown; updated_at: string | null }) {
  const mine = current.updatedAt;
  if (saved.updated_at && (!mine || Date.parse(saved.updated_at) > Date.parse(mine))) {
    keep({ ...parseAppearance(saved.appearance), updatedAt: saved.updated_at });
  }
}

export async function sendAppearance() {
  clearTimeout(sending);
  const { updatedAt, ...appearance } = current;
  if (!updatedAt) return;
  try {
    take(await api.savePreferences({ appearance, updated_at: updatedAt }));
    setUnsent(false);
  } catch {
    setUnsent(true); // this browser has it, and the next sync sends it
  }
}

/** Brings this browser and the account to the same, newer, copy. */
export async function syncAppearance() {
  let saved;
  try {
    saved = await api.preferences();
  } catch {
    return; // not reachable: this browser's copy is in use, and the next sync tries again
  }
  const mine = current.updatedAt ? Date.parse(current.updatedAt) : 0;
  const theirs = saved.updated_at ? Date.parse(saved.updated_at) : -1;
  if (mine > theirs) await sendAppearance();
  else take(saved);
}

/** After signing out the look stays, but it must not become the next account's. */
export function forgetAccount() {
  clearTimeout(sending);
  keep({ ...current, updatedAt: null });
}

/** Applies the saved choice and follows the other tabs, and the system's light or dark. */
export function startAppearance() {
  paint();
  window.addEventListener("storage", (event) => {
    if (event.key === KEY) change(load());
  });
  systemDark().addEventListener("change", () => change({ ...current }));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
export const useAppearance = (): Appearance => useSyncExternalStore(subscribe, () => current);
export const useUnsent = () => useSyncExternalStore(subscribe, () => unsent);
