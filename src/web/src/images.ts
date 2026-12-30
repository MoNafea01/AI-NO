/** What is said about the images of a Data Loader: pure functions. */

import { msg } from "./i18n";
import type { ImageClass, ImageClasses } from "./api";

const countText = (n: number, one: string, more: string) => `${n.toLocaleString("en")} ${n === 1 ? one : more}`;

export function imagesText({ classes, outside }: ImageClasses): string {
  const total = classes.reduce((sum, c) => sum + c.count, 0);
  const text = msg.images.inText(msg.amount.image(total), msg.amount.classes(classes.length));
  if (!outside) return text;
  return msg.images.outsideTheFoldersOf(text, countText(outside, msg.images.moreIs, msg.images.moreAre), outside === 1 ? msg.images.itIs : msg.images.theyAre);
}

/** When some class has far fewer images than another. */
export function unevenText(classes: ImageClass[]): string {
  if (classes.length < 2) return "";
  const [least, most] = [Math.min, Math.max].map((of) => of(...classes.map((c) => c.count))) as [number, number];
  if (most < least * 4) return "";
  const named = (count: number) => msg.images.has(classes.find((c) => c.count === count)!.name, count.toLocaleString("en"));
  return msg.images.andAModelLearns(named(least), named(most));
}
