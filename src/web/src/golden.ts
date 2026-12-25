/** What is said about the examples of an inference flow: pure functions. */

import type { Added, Example, Judged, Score, Tried } from "./api";
import { formatValue } from "./graph";

export function scoreText(score: Score): string {
  return score.right === undefined ? `Off by ${formatValue(score.off ?? 0)} on average` : `${score.right} of ${score.total} right`;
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
