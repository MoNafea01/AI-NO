/** What is said about the numbers of an endpoint: pure functions. */

import type { Bar, Counts } from "./api";

export const PERIODS = [
  { hours: 24, name: "24 hours" },
  { hours: 168, name: "7 days" },
  { hours: 720, name: "30 days" },
];

export const countText = (n: number): string => n.toLocaleString("en");

export function timeText(ms: number | null): string {
  if (ms === null) return "–";
  if (ms < 10) return `${ms.toFixed(1)} ms`;
  if (ms < 1000) return `${Math.round(ms)} ms`;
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
  if (step === 24) return at.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return step === 1 ? time : `${at.toLocaleDateString("en-GB", { weekday: "short" })} ${time}`;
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

/** The answers given most, the rest as one. */
export function answersOf({ classes }: Counts): { names: string[]; label: string; rows: number }[] {
  const all = Object.entries(classes).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const rest = all.length > MOST_SHOWN ? all.splice(MOST_SHOWN - 1) : [];
  const shown = all.map(([name, rows]) => ({ names: [name], label: name, rows }));
  if (rest.length)
    shown.push({ names: rest.map(([n]) => n), label: `${rest.length} others`, rows: rest.reduce((sum, [, n]) => sum + n, 0) });
  return shown;
}

/** The part of the rows of a bar that got one of these answers; null if it has no classes. */
export function shareIn({ classes }: Counts, names: string[]): number | null {
  const all = Object.values(classes).reduce((sum, n) => sum + n, 0);
  return all ? names.reduce((sum, name) => sum + (classes[name] ?? 0), 0) / all : null;
}
