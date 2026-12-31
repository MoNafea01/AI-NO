import { msg } from "./i18n";
/** Colours the user can change, and every token of themes.css that has to follow them. */

/** An id is also the name of the part's token. Text on a background turns light or dark to stay readable. */
export const PART_GROUPS = [
  {
    get label() { return msg.colours.backgrounds; },
    parts: [
      { id: "bar", get label() { return msg.colours.topBar; }, get note() { return msg.colours.theProjectsNameAnd; } },
      { id: "flow-bar", get label() { return msg.colours.workflowBar; }, get note() { return msg.colours.theTabsAndRun; } },
      { id: "panel", get label() { return msg.colours.sidePanels; }, get note() { return msg.colours.theListOfNodes; } },
      { id: "stage", get label() { return msg.colours.canvas; }, get note() { return msg.colours.theSheetBehindThe; } },
      { id: "node", get label() { return msg.colours.nodes; }, get note() { return msg.colours.theBodyOfA; } },
    ],
  },
  {
    get label() { return msg.colours.nodesAndCables; },
    parts: [
      { id: "data", get label() { return msg.colours.data; }, get note() { return msg.colours.cablesPortsAndNodes; } },
      { id: "model", get label() { return msg.colours.models; }, get note() { return msg.colours.cablesPortsAndNodes2; } },
      { id: "done", get label() { return msg.colours.doneSignal; }, get note() { return msg.colours.cablesPortsAndNodes3; } },
    ],
  },
  {
    get label() { return msg.colours.controls; },
    parts: [
      { id: "primary", get label() { return msg.colours.buttons; }, get note() { return msg.colours.runAndTheOther; } },
      { id: "accent", get label() { return msg.colours.selection; }, get note() { return msg.colours.theOutlineOfA; } },
    ],
  },
] as const;
export type Part = (typeof PART_GROUPS)[number]["parts"][number]["id"];
export const PARTS: readonly { id: Part; label: string; note: string }[] = PART_GROUPS.flatMap((g) => [...g.parts]);
export type Colours = Partial<Record<Part, string>>;

const HEX = /^#[0-9a-f]{6}$/i;
const LIGHT = "#ffffff";
const DARK = "#10151c";

/** Keeps only what is really a colour of a part we know: this goes into the page's style. */
export function parseColours(saved: unknown): Colours {
  const values = (saved ?? {}) as Record<string, unknown>;
  return Object.fromEntries(
    PARTS.map(({ id }) => [id, values[id]] as const).filter(([, v]) => typeof v === "string" && HEX.test(v)),
  ) as Colours;
}

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG contrast, from 1 (the same) to 21 (black on white). */
export function contrast(a: string, b: string): number {
  const [low = 0, high = 0] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}

/** The text colour that reads best on `background`. */
export const textOn = (background: string) =>
  contrast(background, LIGHT) >= contrast(background, DARK) ? LIGHT : DARK;

const isDarkColour = (colour: string) => textOn(colour) === LIGHT;
const mixOn = (background: string) => (share: number) =>
  `color-mix(in srgb, ${textOn(background)} ${share}%, ${background})`;

function barTokens(name: "bar" | "flow-bar", colour: string): Record<string, string> {
  const ink = textOn(colour);
  const mix = mixOn(colour);
  return {
    [`--${name}`]: colour,
    [`--${name}-line`]: mix(18),
    [`--${name}-hover`]: mix(9),
    [`--on-${name}`]: ink,
    [`--on-${name}-muted`]: mix(86),
    // The usual accent and status colours may not show on this bar; their words still tell.
    [`--${name}-accent`]: ink,
    [`--${name}-ok`]: ink,
    [`--${name}-busy`]: ink,
    [`--${name}-bad`]: ink,
  };
}

/** The scheme gives the area the theme's text and status colours for light or dark, whichever suits it. */
function areaTokens(name: "panel" | "node", colour: string): Record<string, string> {
  const mix = mixOn(colour);
  return {
    [`--${name}`]: colour,
    [`--${name}-scheme`]: isDarkColour(colour) ? "dark" : "light",
    [`--${name}-muted`]: mix(80),
    [`--${name}-line`]: mix(20),
    [`--${name}-sunken`]: mix(6),
  };
}

/** The tokens to override for these colours, on top of the theme. */
export function tokens(colours: Colours, theme: string): Record<string, string> {
  const { primary, bar, "flow-bar": flowBar, panel, stage, node, accent, data, model, done } = colours;
  const result: Record<string, string> = {};
  if (data) result["--data"] = data;
  if (model) result["--model"] = model;
  if (done) result["--done"] = done;
  if (accent) result["--accent"] = accent;
  if (theme === "circuit") {
    // Here a node's head is filled with its colour, and the buttons take the colour of data.
    if (data) Object.assign(result, { "--on-data": textOn(data), "--on-primary": textOn(data) });
    if (model) result["--on-model"] = textOn(model);
    if (done) result["--on-done"] = textOn(done);
  }
  if (primary) Object.assign(result, { "--primary": primary, "--on-primary": textOn(primary) });
  if (bar) Object.assign(result, barTokens("bar", bar));
  if (flowBar) Object.assign(result, barTokens("flow-bar", flowBar));
  if (panel) Object.assign(result, areaTokens("panel", panel));
  if (node) Object.assign(result, areaTokens("node", node));
  if (stage) {
    result["--stage"] = stage;
    result["--stage-scheme"] = isDarkColour(stage) ? "dark" : "light";
    result["--stage-grid"] = mixOn(stage)(12);
  }
  return result;
}

/** A warning for a colour that would be hard to see, or nothing. */
export function hardToSee(part: Part, colour: string, dark: boolean, own: Colours = {}): string | undefined {
  if (part === "primary" || part === "bar" || part === "flow-bar") return undefined; // all that is on them adapts
  if (part === "panel" || part === "stage" || part === "node") {
    return contrast(colour, textOn(colour)) < 7
      ? msg.colours.statusColoursAndSmall
      : undefined;
  }
  const usual = dark ? "#1c2028" : LIGHT;
  const behind = [own.stage ?? usual, own.node ?? usual].find((background) => contrast(colour, background) < 3);
  if (!behind) return undefined;
  const onDark = isDarkColour(behind);
  return msg.colours.hardToSeeOn(onDark ? msg.colours.darkWord : msg.colours.lightWord, onDark ? msg.colours.lighterWord : msg.colours.darkerWord);
}
