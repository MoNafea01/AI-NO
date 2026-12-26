import { expect, test } from "vitest";
import type { TableColumn } from "./api";
import { missingText, othersText, rangeText, short, tableText } from "./table";

const column = (of: Partial<TableColumn>): TableColumn => ({ name: "a", kind: "text", missing: 0, distinct: 0, ...of });

test("how large a table is, and what is missing", () => {
  const table = { rows: 1200, column_count: 2, missing: 0, has_target: true, columns: [column({}), column({})] };
  expect(tableText(table)).toBe("1,200 rows and 2 columns. No value is missing.");
  expect(tableText({ ...table, missing: 3, columns: [column({ missing: 3 }), column({})] })).toBe(
    "1,200 rows and 2 columns. 3 values are missing, in 1 column.",
  );
  expect(tableText({ ...table, missing: 1, column_count: 500 })).toBe("1,200 rows and 500 columns. 1 value is missing.");
  expect(tableText({ ...table, rows: 0 })).toBe("0 rows and 2 columns.");
  expect(missingText(0, 10)).toBe("");
  expect(missingText(1, 1000)).toBe("1 missing (under 1%)");
  expect(missingText(999, 1000)).toBe("999 missing (99%)");
  expect(missingText(10, 10)).toBe("All missing");
});

test("numbers, ranges and the other values", () => {
  expect([1234.567, 0.12345, 0, 5e12, -0.00001].map(short)).toEqual(["1,234.57", "0.1235", "0", "5.00e+12", "-1.00e-5"]);
  expect(rangeText(column({ min: 0, max: 10, bars: [1, 4] }), 1)).toBe("5 to 10: 4 rows");
  const values = [{ value: "x", count: 5 }];
  expect(othersText(column({ values, distinct: 3, missing: 1 }), 10)).toBe("2 other values in 4 rows");
  expect(othersText(column({ values, distinct: 1 }), 5)).toBe("");
  const once = column({ values: [{ value: "x", count: 1 }], distinct: 1200 });
  expect(othersText(once, 1200)).toBe("1,200 different values, each in one row");
});
