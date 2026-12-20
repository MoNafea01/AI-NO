import { expect, test } from "vitest";
import { parseAppearance } from "./appearance";

test("a saved look is used, and anything missing, unknown or damaged falls back", () => {
  const usual = { theme: "bench", mode: "system" };
  expect(parseAppearance('{"theme":"circuit","mode":"dark"}')).toEqual({ theme: "circuit", mode: "dark" });
  expect(parseAppearance('{"theme":"gone","mode":"dark"}')).toEqual({ theme: "bench", mode: "dark" });
  for (const saved of [null, "null", "{", "3", '"dark"', "[]"]) expect(parseAppearance(saved)).toEqual(usual);
});
