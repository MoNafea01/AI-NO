import { expect, test } from "vitest";
import type { Example, Tried } from "./api";
import { addedText, gotWorse, scoreText, worstFirst } from "./golden";

const example = (id: string): Example => ({ id, row: null, name: id, answer: "red" });
const all = ["a", "b", "c", "d"].map(example);
const tried = (answers: Tried["answers"]): Tried => ({ problem: null, now: null, before: null, answers });

test("a score in words", () => {
  expect(scoreText({ total: 50, right: 46 })).toBe("46 of 50 right");
  expect(scoreText({ total: 50, off: 0.25 })).toBe("Off by 0.25 on average");
});

test("what was added", () => {
  expect(addedText({ added: 1, skipped: 0, already: 0, left_out: 0 }, false)).toBe("Added 1 example");
  expect(addedText({ added: 200, skipped: 2, already: 1, left_out: 30 }, true)).toBe(
    "Added 200 examples. 2 could not be read. 1 was there already. 30 left out, as there is no room for more",
  );
});

test("what got worse comes first, then what is wrong", () => {
  const right = { said: "red", right: true };
  const wrong = { said: "blue", right: false };
  const t = tried({ a: right, b: { ...wrong, before: wrong }, c: { ...wrong, before: right }, d: right });
  expect(worstFirst(all, t).map((e) => e.id)).toEqual(["c", "b", "a", "d"]);
  expect([gotWorse(t, "b"), gotWorse(t, "c")]).toEqual([false, true]);
  expect(worstFirst(all, undefined)).toBe(all);
  const numbers = tried({ a: { said: 1, off: 1 }, b: { said: 1, off: 5 }, c: { said: 1, off: 0 }, d: { said: 1, off: 2 } });
  expect(worstFirst(all, numbers).map((e) => e.id)).toEqual(["b", "d", "a", "c"]);
});
