import { expect, test } from "vitest";
import { withoutIds } from "./visits";

test("the visit counter does not learn which project is open", () => {
  const [project, workflow] = ["01a2a835-1284-783e-ad00-bebbd6c64cd8", "01a2a835-12b8-7621-93fd-29a8d8a27bb7"];
  expect(withoutIds(`https://x.app/projects/${project}/${workflow}?a=b#c`)).toBe("https://x.app/projects/id/id");
  expect(withoutIds("https://x.app/subflows")).toBe("https://x.app/subflows");
});
