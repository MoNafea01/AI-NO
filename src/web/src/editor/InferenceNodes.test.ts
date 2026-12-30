import { describe, expect, it } from "vitest";
import { columnNameError } from "./InferenceNodes";

describe("request column names", () => {
  it("explains empty and duplicate names, including surrounding spaces", () => {
    expect(columnNameError("  ", [])).toBe("Enter a column name.");
    expect(columnNameError(" age ", ["age"])).toBe("This column name is already used.");
    expect(columnNameError("city", ["age"])).toBe("");
  });
});
