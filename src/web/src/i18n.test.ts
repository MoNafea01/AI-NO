import { expect, test } from "vitest";
import { parseAppearance } from "./appearance";
import { locale, msg, parseLanguage, setLanguage } from "./i18n";
import { ar } from "./i18n/ar";
import { en } from "./i18n/en";
import { componentName, typeName } from "./i18n/nodes";
import { plural } from "./i18n/plural";
import components from "../../app/core/components.json";

type Messages = Record<string, Record<string, string | ((...args: never[]) => string)>>;
const keys = (of: Messages) => Object.entries(of).flatMap(([screen, all]) => Object.keys(all).map((k) => `${screen}.${k}`)).sort();

test("both languages have every message, and none is empty", () => {
  expect(keys(ar as unknown as Messages)).toEqual(keys(en as unknown as Messages));
  for (const dictionary of [en, ar] as unknown as Messages[]) {
    for (const all of Object.values(dictionary)) {
      for (const value of Object.values(all)) if (typeof value === "string") expect(value.trim()).not.toBe("");
    }
  }
});

test("a count takes its Arabic form", () => {
  const forms = { zero: "z", one: "one", two: "two", few: "# few", many: "# many", other: "# other" };
  expect([0, 1, 2, 3, 11, 100].map((n) => plural(n, forms))).toEqual(["z", "one", "two", "3 few", "11 many", "100 other"]);
  expect(plural("1,011", forms)).toBe("1,011 many");
  expect(ar.amount.node(2)).toBe("عقدتان");
  expect(ar.amount.row(1500)).toBe("1,500 صف");
  expect(en.amount.classes(1)).toBe("1 class");
});

test("the saved language is used, and else the browser's", () => {
  expect(parseLanguage("ar", "en-US")).toBe("ar");
  expect(parseLanguage("en", "ar-EG")).toBe("en");
  expect(parseLanguage(undefined, "ar-EG")).toBe("ar");
  expect(parseLanguage("fr", "fr")).toBe("en");
  expect(parseAppearance({ language: "ar" }).language).toBe("ar");
});

test("choosing a language changes the words and keeps the digits 0-9", () => {
  setLanguage("ar");
  expect(msg).toBe(ar);
  expect(new Intl.NumberFormat(locale()).format(12)).toBe("12");
  setLanguage("en");
  expect(msg).toBe(en);
});

test("every node of the catalog has an Arabic name, which gives way to the user's own", () => {
  setLanguage("ar");
  for (const c of Object.values(components).flat() as { name: string; display_name: string }[]) {
    expect(typeName(c.name), c.name).toBeTruthy();
    expect(typeName(c.name, c.display_name), c.name).toBeTruthy();
  }
  expect(typeName("svc", "My model")).toBeUndefined();
  setLanguage("en");
  expect(componentName({ name: "svc", displayed_name: "SVC" })).toBe("SVC");
});
