import { expect, test } from "vitest";
import { pace, used } from "./pace";

test("a page that nobody touches asks less often", () => {
  const start = Date.now();
  used(start);
  const after = (minutes: number) => pace(3000, start + minutes * 60_000);
  expect([after(0), after(0.9), after(1.1), after(4.9), after(5.1)]).toEqual([3000, 3000, 15_000, 15_000, false]);
  expect(used(start + 50_000)).toBe(false);
  expect(used(start + 20 * 60_000)).toBe(true); // so it has to ask at once
  expect(after(20.5)).toBe(3000);
});
