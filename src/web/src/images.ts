/** What is said about the images of a Data Loader: pure functions. */

import type { ImageClass, ImageClasses } from "./api";

const countText = (n: number, one: string, more: string) => `${n.toLocaleString("en")} ${n === 1 ? one : more}`;

export function imagesText({ classes, outside }: ImageClasses): string {
  const total = classes.reduce((sum, c) => sum + c.count, 0);
  const text = `${countText(total, "image", "images")} in ${countText(classes.length, "class", "classes")}.`;
  if (!outside) return text;
  return `${text} ${countText(outside, "more is", "more are")} outside the folders of the classes, so ${outside === 1 ? "it is" : "they are"} not used.`;
}

/** When some class has far fewer images than another. */
export function unevenText(classes: ImageClass[]): string {
  if (classes.length < 2) return "";
  const [least, most] = [Math.min, Math.max].map((of) => of(...classes.map((c) => c.count))) as [number, number];
  if (most < least * 4) return "";
  const named = (count: number) => `${classes.find((c) => c.count === count)!.name} has ${count.toLocaleString("en")}`;
  return `${named(least)} and ${named(most)}. A model learns a class with few images less well.`;
}
