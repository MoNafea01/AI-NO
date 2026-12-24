import { expect, test } from "vitest";
import type { Component, PortGroup } from "./api";
import { countClasses, fashionDesign, garbageDesign, irisDesign } from "./examples";

type Listed = { name: string; parameters: Component["params"]; inputs: PortGroup[]; outputs: PortGroup[] };
const files = import.meta.glob<Record<string, Listed[]>>("../../app/core/components.json", { eager: true, import: "default" });
const catalog = Object.values(Object.values(files)[0]!)
  .flat()
  .map((c) => ({ ...c, params: c.parameters }) as unknown as Component);

const keys = (groups: PortGroup[] | null) => (groups ?? []).flatMap((g) => g.ports.map((p) => p.key));

test.each([irisDesign(catalog), fashionDesign(catalog), garbageDesign(catalog, 5)])("$name fits the nodes there are", ({ nodes }) => {
  for (const node of nodes) {
    const component = catalog.find((c) => c.name === node.node_name)!;
    expect(Object.keys(node.in_ports).sort()).toEqual([...new Set(keys(component.inputs))].sort());
    expect((component.params ?? []).map((p) => p.name)).toEqual(expect.arrayContaining(Object.keys(node.params)));
    for (const [id, output] of Object.values(node.in_ports).map((from) => from.split(":"))) {
      const source = nodes.find((n) => n.id === id)!;
      expect(source.workflow_id).toBe(node.workflow_id);
      expect(keys(catalog.find((c) => c.name === source.node_name)!.outputs)).toContain(output);
    }
  }
});

/** The list of files at the end of a zip file, which is all that is read. */
function zip(names: string[]) {
  const entries = names.map((name) => {
    const text = new TextEncoder().encode(name);
    const entry = new Uint8Array(46 + text.length);
    new DataView(entry.buffer).setUint32(0, 0x02014b50, true);
    new DataView(entry.buffer).setUint16(28, text.length, true);
    entry.set(text, 46);
    return entry;
  });
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint32(12, entries.reduce((sum, e) => sum + e.length, 0), true);
  end.setUint32(16, 3, true);
  return new Blob(["any", ...entries, end]);
}

test("counts the classes of a zip file", async () => {
  const names = ["set/", "set/shoes/1.jpg", "set/shoes/2.PNG", "set/paper/1.jpeg", "__MACOSX/set/x/1.jpg", "set/notes/a.txt", "top.jpg"];
  expect(await countClasses(zip(names))).toBe(2);
  await expect(countClasses(zip(["shoes/1.jpg"]))).rejects.toThrow("at least two folders");
  await expect(countClasses(new Blob(["not a zip"]))).rejects.toThrow("can't be read");
});
