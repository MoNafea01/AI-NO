/** What is said about the numbers of an endpoint: pure functions. */

import { language, locale, msg } from "./i18n";
import type { Bar, Counts } from "./api";

export const PERIODS = [
  { hours: 24, get name() { return msg.monitoring.n24Hours; } },
  { hours: 168, get name() { return msg.monitoring.n7Days; } },
  { hours: 720, get name() { return msg.monitoring.n30Days; } },
];

export const countText = (n: number): string => n.toLocaleString("en");

export function timeText(ms: number | null): string {
  if (ms === null) return "–";
  if (ms < 10) return msg.monitoring.ms(ms.toFixed(1));
  if (ms < 1000) return msg.monitoring.ms(Math.round(ms));
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** Never 0 % of something, and never all when it is not. */
export function shareText(part: number, of: number): string {
  if (!part || !of) return "0%";
  const percent = (part / of) * 100;
  if (percent < 1) return "<1%";
  if (percent > 99 && part < of) return ">99%";
  return `${Math.round(percent)}%`;
}

export function whenText(start: string, step: number): string {
  const at = new Date(start);
  if (step === 24) return at.toLocaleDateString(language === "ar" ? locale() : "en-GB", { day: "numeric", month: "short" });
  const time = at.toLocaleTimeString(language === "ar" ? locale() : "en-GB", { hour: "2-digit", minute: "2-digit" });
  return step === 1 ? time : `${at.toLocaleDateString(language === "ar" ? locale() : "en-GB", { weekday: "short" })} ${time}`;
}

/** The bars in which another version began to answer, with its number. */
export function changesOf(bars: Bar[]): Map<number, number> {
  const found = new Map<number, number>();
  let last: number[] | undefined;
  bars.forEach(({ versions }, i) => {
    if (!versions.length) return;
    const fresh = last && versions.filter((v) => !last!.includes(v));
    if (fresh?.length) found.set(i, fresh[fresh.length - 1]!);
    // Two in the first bar: the older one was there before.
    else if (!last && versions.length > 1) found.set(i, versions[versions.length - 1]!);
    last = versions;
  });
  return found;
}

const MOST_SHOWN = 8;

/** The answers given most, the rest as one. Also those of the training that were never given. */
export function answersOf({ classes }: Counts, trained: Record<string, number> = {}): { names: string[]; label: string; rows: number }[] {
  const never = Object.keys(trained).filter((name) => !(name in classes));
  const all = [...Object.entries(classes), ...never.map((name): [string, number] => [name, 0])].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const rest = all.length > MOST_SHOWN ? all.splice(MOST_SHOWN - 1) : [];
  const shown = all.map(([name, rows]) => ({ names: [name], label: name, rows }));
  if (rest.length)
    shown.push({ names: rest.map(([n]) => n), label: msg.monitoring.others(rest.length), rows: rest.reduce((sum, [, n]) => sum + n, 0) });
  return shown;
}

// Of fewer answers, the parts say little.
const ENOUGH = 100;
const FAR = 0.1;

/** The answer whose part is furthest from its part in the training, if it is far; both as parts of 1. */
export function furthest({ classes }: Counts, trained: Record<string, number>): { name: string; now: number; then: number } | null {
  const rows = Object.values(classes).reduce((sum, n) => sum + n, 0);
  if (rows < ENOUGH) return null;
  const all = [...new Set([...Object.keys(classes), ...Object.keys(trained)])];
  const compared = all.map((name) => ({ name, now: (classes[name] ?? 0) / rows, then: trained[name] ?? 0 }));
  const most = compared.sort((a, b) => Math.abs(b.now - b.then) - Math.abs(a.now - a.then))[0];
  return most && Math.abs(most.now - most.then) >= FAR ? most : null;
}

/** The part of the rows of a bar that got one of these answers; null if it has no classes. */
export function shareIn({ classes }: Counts, names: string[]): number | null {
  const all = Object.values(classes).reduce((sum, n) => sum + n, 0);
  return all ? names.reduce((sum, name) => sum + (classes[name] ?? 0), 0) / all : null;
}
