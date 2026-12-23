import { expect, test } from "vitest";
import { pace, used } from "./pace";

test("a page that nobody touches asks less often", () => {
  const start = Date.now();
  used(start);
  const after = (minutes: number) => pace(3000, start + minutes * 60_000);
  expect([after(0), after(4), after(6), after(29), after(31)]).toEqual([3000, 3000, 30_000, 30_000, 600_000]);
  expect(used(start + 60_000)).toBe(false);
  expect(used(start + 20 * 60_000)).toBe(true); // so it has to ask at once
  expect(after(21)).toBe(3000);
});
