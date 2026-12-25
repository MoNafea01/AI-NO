import { expect, test } from "vitest";
import type { Example, InferenceVersion, Trained, Tried } from "./api";
import { addedText, byAnswer, changesByAnswer, filtered, gotWorse, insteadText, namesIn, offText, scoreText, seenText, whichText, worstFirst } from "./golden";

const example = (id: string): Example => ({ id, row: null, name: id, answer: "red" });
const all = ["a", "b", "c", "d"].map(example);
const tried = (answers: Tried["answers"]): Tried => ({ problem: null, now: null, seen: null, before: null, unseen: null, answers });

test("a score in words", () => {
  expect(scoreText({ total: 50, right: 46 })).toBe("46 of 50 right");
  expect(scoreText({ total: 50, off: 0.25 })).toBe("Off by 0.25 on average");
});

test("what it was trained on", () => {
  expect(seenText(35, 200)).toBe("It was trained on 35 of them");
  expect(seenText(200, 200)).toBe("It was trained on all of them");
  expect(seenText(0, 200)).toBe("It was trained on none of them");
  expect(seenText(null, 200)).toBe("Not known if it was trained on some of them");
});

test("which of the saved results of one name it is", () => {
  const saved = (about: Partial<Trained>) =>
    ({ project: "Colours", versions: [], here: true, saved_at: "2026-12-25T10:00:00Z", ...about }) as Trained;
  const versions = [{ number: 4, score: { total: 200, right: 48 } }, { number: 2, score: null }] as InferenceVersion[];
  const said = (about: Partial<Trained>) => whichText(saved(about), versions).split(" · ").slice(0, -1).join(" · ");
  expect(said({ versions: [4] })).toBe("Version 4 · 48 of 200 right");
  expect(said({ versions: [2, 1] })).toBe("Versions 2, 1");
  expect(said({})).toBe("Not published");
  expect(said({ here: false })).toBe("Colours");
  expect(said({ here: false, project: null })).toBe("All projects");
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

test("how it does with each right answer", () => {
  const judged = (wanted: string, said: string) => ({ wanted, said, right: wanted === said });
  const t = tried({ a: judged("paper", "glass"), b: judged("paper", "paper"), c: judged("glass", "glass"), d: judged("10", "2") });
  const groups = byAnswer(t);
  expect(groups.map((g) => [g.answer, g.right, g.total])).toEqual([["10", 0, 1], ["paper", 1, 2], ["glass", 1, 1]]);
  expect(groups.map(insteadText)).toEqual(["Answered instead: 2 (1)", "Answered instead: glass (1)", ""]);
  expect(namesIn(groups)).toEqual(["2", "10", "glass", "paper"]);

  const shown = (filter: Parameters<typeof filtered>[2]) => filtered(all, t, filter).map((e) => e.id);
  expect(shown({ wrong: true })).toEqual(["a", "d"]);
  expect(shown({ wanted: "paper" })).toEqual(["a", "b"]);
  expect(shown({ wanted: "paper", said: "glass" })).toEqual(["a"]);
  expect(filtered(all, undefined, { wrong: true })).toBe(all);
});

test("an answer that got worse, though the score is the same", () => {
  const judged = (wanted: string, right: boolean, before?: boolean) => ({
    ...{ wanted, said: right ? wanted : "x", right },
    ...(before === undefined ? {} : { before: { said: "y", right: before } }),
  });
  const t = tried({ a: judged("paper", false, true), b: judged("glass", true, false), c: judged("metal", true, true), d: judged("paper", true) });
  expect(changesByAnswer(t)).toEqual({
    changed: [
      { answer: "paper", total: 1, now: 0, before: 1 },
      { answer: "glass", total: 1, now: 1, before: 0 },
    ],
    same: 1,
  });
});

test("numbers are not right or wrong", () => {
  const t = tried({ a: { said: 1, off: 1 }, b: { said: 1, off: 5 }, c: { said: 1, off: 0 }, d: { said: 1, off: 2 } });
  expect(byAnswer(t)).toEqual([]);
  expect(changesByAnswer(t)).toEqual({ changed: [], same: 0 });
  expect(offText(t)).toBe("Half are off by 1 or less. The worst is off by 5.");
  expect(offText(tried({ a: { said: "x", right: true } }))).toBe("");
});
