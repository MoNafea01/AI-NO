import { beforeEach, expect, test, vi } from "vitest";
import { hideIntro, introHidden, showIntro } from "./intro";

const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});

test("the introduction stays hidden in this browser until it is asked for again", () => {
  expect(introHidden()).toBe(false);
  hideIntro();
  expect(introHidden()).toBe(true);
  showIntro();
  expect(introHidden()).toBe(false);
});

test("it can be put away even if the browser keeps nothing", () => {
  const blocked = () => {
    throw new Error("blocked");
  };
  vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked, removeItem: blocked });
  hideIntro();
  expect(introHidden()).toBe(true);
  showIntro();
  expect(introHidden()).toBe(false);
});
