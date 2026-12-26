/** What is said about the table of a Data Loader: pure functions. */

import type { TableColumn, TableSummary } from "./api";

const n = (count: number) => count.toLocaleString("en");
const counted = (count: number, word: string) => `${n(count)} ${word}${count === 1 ? "" : "s"}`;

export function tableText({ rows, column_count, missing, columns }: TableSummary): string {
  const size = `${counted(rows, "row")} and ${counted(column_count, "column")}.`;
  if (!rows) return size;
  if (!missing) return `${size} No value is missing.`;
  const text = `${size} ${counted(missing, "value")} ${missing === 1 ? "is" : "are"} missing`;
  // Of a very wide table not every column is known.
  return columns.length < column_count ? `${text}.` : `${text}, in ${counted(columns.filter((c) => c.missing).length, "column")}.`;
}

/** Short enough for a narrow column: large and small numbers get an exponent. */
export function short(value: number): string {
  const size = Math.abs(value);
  if (size && (size >= 1e9 || size < 1e-3)) return value.toExponential(2);
  return value.toLocaleString("en", { maximumFractionDigits: size < 1 ? 4 : 2 });
}

/** The share of the rows without a value; what is there is never rounded to none or all. */
export function missingText(missing: number, rows: number): string {
  if (!missing) return "";
  if (missing === rows) return "All missing";
  const share = (missing / rows) * 100;
  return `${n(missing)} missing (${share < 1 ? "under 1" : Math.min(99, Math.round(share))}%)`;
}

/** Names or numbers of rows: no value is there twice, so none is the most frequent. */
export const allDifferent = ({ values, distinct }: TableColumn): boolean =>
  !!values && distinct > values.length && values[0]?.count === 1;

/** The values that are not in the list of the most frequent ones. */
export function othersText(of: TableColumn, rows: number): string {
  const { values = [], distinct, missing } = of;
  const others = distinct - values.length;
  if (others <= 0) return "";
  if (allDifferent(of)) return `${n(distinct)} different values, each in one row`;
  const count = rows - missing - values.reduce((sum, v) => sum + v.count, 0);
  return `${counted(others, "other value")} in ${counted(count, "row")}`;
}

/** The numbers that the bar at `index` counts. */
export function rangeText({ min = 0, max = 0, bars = [] }: TableColumn, index: number): string {
  const step = (max - min) / bars.length;
  return `${short(min + step * index)} to ${short(min + step * (index + 1))}: ${counted(bars[index] ?? 0, "row")}`;
}
