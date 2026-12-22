import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Edits } from "./edits";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

test("edits of one second are sent together, with the last value of each", () => {
  const send = vi.fn();
  const edits = new Edits(send);
  edits.add("a", { location_x: 1, location_y: 1 });
  vi.advanceTimersByTime(600);
  edits.add("a", { location_x: 2 });
  edits.add("b", { params: { C: 1 } });
  expect(edits.empty).toBe(false);
  expect(send).not.toHaveBeenCalled();
  vi.advanceTimersByTime(400); // the second counts from the first edit, so steady editing is saved too
  expect(send.mock.calls).toEqual([[[{ id: "a", location_x: 2, location_y: 1 }, { id: "b", params: { C: 1 } }]]]);
  expect(edits.empty).toBe(true);
  vi.advanceTimersByTime(5000);
  expect(send).toHaveBeenCalledTimes(1); // nothing new, nothing sent
});

test("flushing sends at once, and only once", () => {
  const send = vi.fn();
  const edits = new Edits(send);
  edits.flush();
  edits.add("a", { displayed_name: "A" });
  edits.flush();
  vi.advanceTimersByTime(5000);
  expect(send).toHaveBeenCalledTimes(1);
  edits.add("a", { displayed_name: "B" });
  vi.advanceTimersByTime(1000);
  expect(send).toHaveBeenLastCalledWith([{ id: "a", displayed_name: "B" }]);
});
