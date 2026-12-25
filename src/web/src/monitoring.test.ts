import { expect, test } from "vitest";
import type { Bar } from "./api";
import { answersOf, changesOf, shareIn, shareText, timeText, whenText } from "./monitoring";

const bar = (versions: number[], classes: Record<string, number> = {}): Bar => ({
  start: "2026-12-25T14:00:00+02:00", versions, classes, requests: 1, rows: 1, failed: 0, errors: {},
  usual_ms: null, slow_ms: null, sure: null, mean: null, least: null, most: null,
});

test("times and shares", () => {
  expect([null, 4.26, 44.4, 1530, 12_400].map(timeText)).toEqual(["–", "4.3 ms", "44 ms", "1.5 s", "12 s"]);
  expect([shareText(0, 5), shareText(1, 1000), shareText(999, 1000), shareText(5, 5), shareText(1, 3), shareText(0, 0)]).toEqual(
    ["0%", "<1%", ">99%", "100%", "33%", "0%"],
  );
  const local = new Date(2026, 11, 25, 14).toISOString();
  expect([1, 6, 24].map((step) => whenText(local, step))).toEqual(["14:00", "Fri 14:00", "25 Dec"]);
});

test("where another version began", () => {
  expect([...changesOf([bar([]), bar([1]), bar([]), bar([1, 2]), bar([2]), bar([1])])]).toEqual([[3, 2], [5, 1]]);
  expect([...changesOf([bar([1, 2]), bar([2])])]).toEqual([[0, 2]]);
  expect(changesOf([bar([1])]).size).toBe(0);
});

test("the answers given most", () => {
  expect(answersOf(bar([], { a: 1, b: 3 })).map((a) => a.label)).toEqual(["b", "a"]);
  const many = answersOf(bar([], Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`c${i}`, 20 - i]))));
  expect(many).toHaveLength(8);
  expect(many[7]).toMatchObject({ label: "5 others", rows: 13 + 12 + 11 + 10 + 9 });
  expect(shareIn(bar([], { a: 1, b: 3 }), ["b"])).toBe(0.75);
  expect(shareIn(bar([]), ["b"])).toBeNull();
});
