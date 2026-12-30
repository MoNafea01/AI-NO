import { useSyncExternalStore } from "react";
import { ar } from "./ar";
import { en } from "./en";

export type Dict = typeof en;
export const LANGUAGES = [
  { id: "en", label: "English" },
  { id: "ar", label: "عربي" },
] as const;
export type Language = (typeof LANGUAGES)[number]["id"];

const dictionaries: Record<Language, Dict> = { en, ar };

export let language: Language = "en";
/** The words of the language in use. A live binding: read it while rendering, never once at the top of a module. */
export let msg: Dict = en;

const listeners = new Set<() => void>();

/** The saved choice, or else what the browser asks for. */
export function parseLanguage(saved: unknown, browser = globalThis.navigator?.language ?? "en"): Language {
  return LANGUAGES.find((l) => l.id === saved)?.id ?? (/^ar\b/i.test(browser) ? "ar" : "en");
}

export function setLanguage(next: Language) {
  if (globalThis.document) Object.assign(document.documentElement, { lang: next, dir: next === "ar" ? "rtl" : "ltr" });
  if (next === language) return;
  language = next;
  msg = dictionaries[next];
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** The words, for a component that must be drawn again when the language changes. */
export function useT(): Dict {
  return useSyncExternalStore(subscribe, () => msg);
}

/** Dates and times in the language in use, with the digits 0-9 in both. */
export const locale = () => (language === "ar" ? "ar-u-nu-latn-ca-gregory" : "en");
export const formatNumber = (n: number, options?: Intl.NumberFormatOptions) => n.toLocaleString("en", options);
