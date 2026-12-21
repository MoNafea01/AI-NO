/** Colours the user can change, and every token of themes.css that has to follow them. */

export const PARTS = [
  { id: "primary", label: "Buttons", note: "Run and the other main buttons" },
  { id: "bar", label: "Top bar", note: "Its text turns light or dark to stay readable" },
  { id: "accent", label: "Selection", note: "The outline of a selected node or field" },
  { id: "data", label: "Data", note: "Cables, ports and nodes that carry data" },
  { id: "model", label: "Models", note: "Cables, ports and nodes that carry a model" },
] as const;
export type Part = (typeof PARTS)[number]["id"];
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

/** The tokens to override for these colours, on top of the theme. */
export function tokens(colours: Colours, theme: string): Record<string, string> {
  const { primary, bar, accent, data, model } = colours;
  const result: Record<string, string> = {};
  if (data) result["--data"] = data;
  if (model) result["--model"] = model;
  if (accent) result["--accent"] = accent;
  if (theme === "circuit") {
    // Here a node's head is filled with its colour, and the buttons take the colour of data.
    if (data) Object.assign(result, { "--on-data": textOn(data), "--on-primary": textOn(data) });
    if (model) result["--on-model"] = textOn(model);
  }
  if (primary) Object.assign(result, { "--primary": primary, "--on-primary": textOn(primary) });
  if (bar) {
    const ink = textOn(bar);
    const mix = (share: number) => `color-mix(in srgb, ${ink} ${share}%, ${bar})`;
    Object.assign(result, {
      "--bar": bar,
      "--bar-line": mix(18),
      "--bar-hover": mix(9),
      "--bar-current": mix(14),
      "--on-bar": ink,
      "--on-bar-muted": mix(86),
      // The usual accent and status colours may not show on this bar; their words still tell.
      "--bar-accent": ink,
      "--bar-ok": ink,
      "--bar-busy": ink,
      "--bar-bad": ink,
    });
  }
  return result;
}

/** A warning for a colour that would be hard to see, or nothing. */
export function hardToSee(part: Part, colour: string, dark: boolean): string | undefined {
  if (part === "primary" || part === "bar") return undefined; // the text on them adapts
  return contrast(colour, dark ? "#1c2028" : LIGHT) < 3
    ? `Hard to see on a ${dark ? "dark" : "light"} background. Try a ${dark ? "lighter" : "darker"} one.`
    : undefined;
}
