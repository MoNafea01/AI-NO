import { expect, test } from "vitest";
import { imagesText, unevenText } from "./images";

const classes = (counts: Record<string, number>) => Object.entries(counts).map(([name, count]) => ({ name, count, images: [] }));

test("what images there are", () => {
  expect(imagesText({ outside: 0, classes: classes({ glass: 1200, paper: 34 }) })).toBe("1,234 images in 2 classes.");
  expect(imagesText({ outside: 1, classes: classes({ glass: 1 }) })).toBe(
    "1 image in 1 class. 1 more is outside the folders of the classes, so it is not used.",
  );
});

test("a class with far fewer images", () => {
  expect(unevenText(classes({ glass: 100, paper: 26 }))).toBe("");
  expect(unevenText(classes({ glass: 100 }))).toBe("");
  expect(unevenText(classes({ glass: 1000, paper: 25, metal: 300 }))).toBe(
    "paper has 25 and glass has 1,000. A model learns a class with few images less well.",
  );
});
