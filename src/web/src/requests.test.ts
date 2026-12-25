import { expect, test } from "vitest";
import { type Column, NEW_IMAGE } from "./graph";
import { exampleOf, LANGUAGES } from "./requests";

const columns: Column[] = [
  { name: "age", type: "number" },
  { name: "owner's city", type: "text" },
];
const make = (language: Parameters<typeof exampleOf>[0], city: string | null = "القاهرة") =>
  exampleOf(language, "http://localhost/p/x", columns, [3, city]);

test("an example sends the sample row", () => {
  expect(make("Python")).toContain(`    "owner's city": "القاهرة",`);
  expect(make("Python", null)).toContain(`    "owner's city": None,`);
  expect(make("curl")).toContain(`-d '{"rows":[{"age":3,"owner'\\''s city":"القاهرة"}]}'`);
  expect(make("PowerShell")).toContain(`$body = '{"rows":[{"age":3,"owner''s city":"القاهرة"}]}'`);
});

test("an example for images sends a file", () => {
  for (const language of LANGUAGES) {
    const text = exampleOf(language, "http://localhost/p/x", [NEW_IMAGE], ["/9j/"]);
    expect(text).toContain("photo.jpg");
    expect(text).toContain("image/jpeg");
    expect(text).not.toContain("/9j/");
  }
});
