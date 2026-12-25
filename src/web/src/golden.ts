/** What is said about the examples of an inference flow: pure functions. */

import type { Added, Example, InferenceVersion, Judged, Score, Trained, Tried } from "./api";
import { formatValue } from "./graph";

export function scoreText(score: Score): string {
  return score.right === undefined ? `Off by ${formatValue(score.off ?? 0)} on average` : `${score.right} of ${score.total} right`;
}

/** A good score says little about examples that the model learned from. */
export function seenText(seen: number | null | undefined, total: number): string {
  if (seen == null) return "Not known if it was trained on some of them";
  if (!seen) return "It was trained on none of them";
  return `It was trained on ${seen === total ? "all" : seen} of them`;
}

const WHEN = new Intl.DateTimeFormat("en", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** Tells a saved result from others of the same name: its versions in this flow, or where it is kept, and when. */
export function whichText(t: Trained, versions: InferenceVersion[] = []): string {
  const parts = [];
  if (t.here) {
    const [last, ...others] = t.versions;
    parts.push(last === undefined ? "Not published" : others.length ? `Versions ${t.versions.join(", ")}` : `Version ${last}`);
    const score = versions.find((v) => v.number === last)?.score;
    if (score) parts.push(scoreText(score));
  } else parts.push(t.project ?? "All projects");
  return [...parts, WHEN.format(new Date(t.saved_at))].join(" · ");
}

/** What `/examples` adds and leaves, in words. */
export function addedText({ added, skipped, already, left_out }: Added, images: boolean): string {
  const parts = [`Added ${added} ${added === 1 ? "example" : "examples"}`];
  if (skipped) parts.push(`${skipped} ${images ? "could not be read" : skipped === 1 ? "had no answer" : "had no answers"}`);
  if (already) parts.push(`${already} ${already === 1 ? "was" : "were"} there already`);
  if (left_out) parts.push(`${left_out} left out, as there is no room for more`);
  return parts.join(". ");
}

const isWrong = (j: Judged | undefined) => j?.right === false;

/** Right in the version in use, and wrong now. */
export const gotWorse = (tried: Tried, id: string): boolean => {
  const judged = tried.answers[id];
  return isWrong(judged) && judged?.before?.right === true;
};

/** Those to look at first: what got worse, then what is wrong or furthest off. */
export function worstFirst(examples: Example[], tried: Tried | undefined): Example[] {
  if (!tried) return examples;
  const rank = (e: Example) => {
    const judged = tried.answers[e.id];
    return gotWorse(tried, e.id) ? 2 : isWrong(judged) ? 1 : judged?.off !== undefined ? judged.off : 0;
  };
  return examples.map((e) => [rank(e), e] as const).sort((a, b) => b[0] - a[0]).map(([, e]) => e);
}

/** The examples with one right answer, and what was said instead. */
export interface ByAnswer {
  answer: string;
  total: number;
  right: number;
  /** What it was mistaken for, the most often first. */
  instead: [said: string, count: number][];
}

/** By right answer, the worst first. Empty if the answers are numbers, which are not right or wrong. */
export function byAnswer(tried: Tried): ByAnswer[] {
  const found = new Map<string, { total: number; right: number; instead: Map<string, number> }>();
  for (const { wanted, said, right } of Object.values(tried.answers)) {
    if (wanted === undefined || right === undefined) continue;
    const one = found.get(wanted) ?? { total: 0, right: 0, instead: new Map<string, number>() };
    found.set(wanted, one);
    one.total++;
    if (right) one.right++;
    else one.instead.set(String(said), (one.instead.get(String(said)) ?? 0) + 1);
  }
  return [...found]
    .map(([answer, { total, right, instead }]) => ({
      answer,
      total,
      right,
      instead: [...instead].sort((a, b) => b[1] - a[1] || inOrder(a[0], b[0])),
    }))
    .sort((a, b) => a.right / a.total - b.right / b.total || inOrder(a.answer, b.answer));
}

const inOrder = (a: string, b: string) => a.localeCompare(b, "en", { numeric: true });

/** Every answer that is right for an example or that was given, in order. */
export const namesIn = (groups: ByAnswer[]): string[] =>
  [...new Set(groups.flatMap((g) => [g.answer, ...g.instead.map(([said]) => said)]))].sort(inOrder);

/** A right answer that the flow now gives more or less often than the version in use. */
export interface Change {
  answer: string;
  total: number;
  now: number;
  before: number;
}

/**
 * What changed for each right answer, the largest loss first. The whole score can rise while one of them falls.
 * Only with the examples that both are compared with, as in `unseen`.
 */
export function changesByAnswer(tried: Tried): { changed: Change[]; same: number } {
  const found = new Map<string, Change>();
  for (const { wanted, right, before } of Object.values(tried.answers)) {
    if (wanted === undefined || right === undefined || before?.right === undefined) continue;
    const one = found.get(wanted) ?? { answer: wanted, total: 0, now: 0, before: 0 };
    found.set(wanted, one);
    one.total++;
    one.now += right ? 1 : 0;
    one.before += before.right ? 1 : 0;
  }
  const all = [...found.values()];
  const changed = all.filter((c) => c.now !== c.before);
  changed.sort((a, b) => a.now - a.before - (b.now - b.before) || inOrder(a.answer, b.answer));
  return { changed, same: all.length - changed.length };
}

/** What it was mistaken for, in words. */
export function insteadText({ instead }: ByAnswer): string {
  const shown = instead.slice(0, 3).map(([said, count]) => `${said} (${count})`);
  if (instead.length > 3) shown.push(`${instead.length - 3} more`);
  return shown.length ? `Answered instead: ${shown.join(", ")}` : "";
}

/** Which examples the list shows. */
export interface Filter {
  wrong?: boolean;
  wanted?: string;
  said?: string;
}

export function filtered(examples: Example[], tried: Tried | undefined, { wrong, wanted, said }: Filter): Example[] {
  if (!tried || (!wrong && wanted === undefined)) return examples;
  return examples.filter((e) => {
    const judged = tried.answers[e.id];
    return (
      !!judged &&
      (!wrong || isWrong(judged)) &&
      (wanted === undefined || judged.wanted === wanted) &&
      (said === undefined || String(judged.said) === said)
    );
  });
}

/** For answers that are numbers: how far off half of them are at most, and the worst. */
export function offText(tried: Tried): string {
  const offs = Object.values(tried.answers).flatMap((j) => j.off ?? []).sort((a, b) => a - b);
  if (offs.length < 2) return "";
  const half = offs[Math.ceil(offs.length / 2) - 1]!;
  return `Half are off by ${formatValue(half)} or less. The worst is off by ${formatValue(offs[offs.length - 1]!)}.`;
}
