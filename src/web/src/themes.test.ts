import { expect, test } from "vitest";
import { THEMES } from "./appearance";
import { contrast } from "./colours";
import css from "./themes.css?raw";

/** The tokens of a theme's own block, the first that names it. */
const block = (id: string) => css.match(new RegExp(`\\[data-theme="${id}"\\] \\{([^}]*)\\}`))?.[1] ?? "";
const names = (id: string) => [...block(id).matchAll(/(--[\w-]+):/g)].map((m) => m[1]).sort();

test("every theme in the list has its own look, with the same tokens as the others", () => {
  expect(names("bench").length).toBeGreaterThan(30);
  for (const { id } of THEMES) expect(names(id), id).toEqual(names("bench"));
});

test("Atelier's text and status colours can be read, light and dark", () => {
  const pairs = [...block("atelier").matchAll(/(--[\w-]+): light-dark\((#\w+), (#\w+)\)/g)];
  const of = Object.fromEntries(pairs.map(([, name, light, dark]) => [name, [light!, dark!]]));
  for (const shade of [0, 1]) {
    for (const text of ["--ink", "--muted", "--data", "--model", "--done", "--ok", "--busy", "--bad"]) {
      for (const behind of ["--canvas", "--surface", "--sunken"]) {
        expect(contrast(of[text]![shade]!, of[behind]![shade]!), `${text} on ${behind}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  }
});
