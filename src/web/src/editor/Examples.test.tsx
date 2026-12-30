import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { Tried } from "../api";
import { Scores } from "./Examples";

const tried: Tried = {
  problem: null, now: { total: 45, right: 44 }, seen: 1,
  before: { number: 2, total: 45, right: 42, seen: 0 },
  unseen: { now: { total: 44, right: 43 }, before: { total: 44, right: 41 } }, answers: {},
};

describe("example comparisons", () => {
  it("puts the independent comparison and its difference before all examples", () => {
    const html = renderToStaticMarkup(createElement(Scores, { tried, now: "Current flow" }));
    expect(html.indexOf("Comparison on 44 independent examples")).toBeLessThan(html.indexOf("All examples"));
    expect(html).toContain("Difference: +2 right");
    expect(html).toContain("43 of 44 right");
  });
  it("explains when no independent examples remain", () => {
    const html = renderToStaticMarkup(createElement(Scores, { tried: { ...tried, unseen: null }, now: "Current flow" }));
    expect(html).toContain("they can&#x27;t be compared");
  });
});
