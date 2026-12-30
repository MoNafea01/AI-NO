/** The icons of the app, on a 24px grid. Each goes with words or a label, so screen readers skip them. */
const PATHS = {
  back: "M19 12H5.5M11 18l-6-6 6-6",
  computer: "M3.5 4.5h17v11.5h-17zM8.5 19.5h7M12 16v3.5",
  home: "M3.5 10.5 12 3.5l8.5 7V20h-6v-5h-5v5h-6Z",
  keyboard: "M2.5 6h19v12h-19zM6 10h.5M10 10h.5M14 10h.5M17.5 10h.5M7.5 14h9",
  layers: "M12 3.5 3.5 8l8.5 4.5L20.5 8ZM3.5 12.5 12 17l8.5-4.5M3.5 16.5 12 21l8.5-4.5",
  next: "m10 7 5 5-5 5",
  prepare: "M4 5h16l-6 7.5V18l-4 2v-7.5Z",
  shield: "M12 3.5l7.5 3v5.6c0 4.3-3.1 7.4-7.5 8.4-4.4-1-7.5-4.1-7.5-8.4V6.5ZM9 12l2 2 4-4",
  sidebar: "M3.5 4.5h17v15h-17zM9.5 4.5v15",
  sparkle: "M11 3.5l1.7 4.8 4.8 1.7-4.8 1.7L11 16.5l-1.7-4.8L4.5 10l4.8-1.7ZM18 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8Z",
  target: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17ZM12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9ZM12 12h.1",
  account: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4.5 20.5c.8-3.6 3.8-5.5 7.5-5.5s6.7 1.9 7.5 5.5",
  bell: "M5.5 17h13c-1.3-1.4-1.9-2.9-1.9-5.5v-1.4a4.6 4.6 0 0 0-9.2 0v1.4c0 2.6-.6 4.1-1.9 5.5ZM10 20a2.2 2.2 0 0 0 4 0",
  blocks: "M3.5 4h7v6h-7zM13.5 14h7v6h-7zM10.5 7H17v7M7 10v7h6.5",
  book: "M12 6.5C10 5 7.5 4.5 3.5 5v13.5c4-.5 6.5 0 8.5 1.5 2-1.5 4.5-2 8.5-1.5V5c-4-.5-6.5 0-8.5 1.5ZM12 6.5V20",
  chart: "M4 4v16h16M8.5 16v-4M12.5 16V8M16.5 16v-6",
  check: "m5 12.5 4.5 4.5L19 7.5",
  chevron: "m7 10 5 5 5-5",
  copy: "M9 9h11v11H9zM15 9V4H4v11h5",
  data: "M12 9c4.1 0 7.5-1.3 7.5-3S16.1 3 12 3 4.5 4.3 4.5 6 7.9 9 12 9ZM4.5 6v12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3V6M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3",
  download: "M12 4v11m-4.5-4.5L12 15l4.5-4.5M5 20h14",
  grid: "M4 4h6.500v6.500H4zM13.5 4H20v6.500h-6.500zM4 13.500h6.500V20H4zM13.5 13.500H20V20h-6.500z",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM9.5 9.300a2.6 2.6 0 0 1 5.1.700c0 1.8-2.6 2.1-2.6 4M12 17.300v.100",
  history: "M4.5 9A8 8 0 1 1 4 12M4 4.500V9h4.500M12 8v4.500l3 1.8",
  list: "M4 6h16M4 12h16M4 18h16",
  more: "M5.5 12h.010M12 12h.010M18.5 12h.010",
  offline: "m3 3 18 18M8.5 16a5 5 0 0 1 7 0M5 12.500a10 10 0 0 1 4-2.300M12 19.500v.010M14.5 10.200a10 10 0 0 1 4.5 2.3",
  online: "M8.5 16a5 5 0 0 1 7 0M5 12.500a10 10 0 0 1 14 0M12 19.500v.010",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3.5 9h17M3.5 15h17M12 3c-2.5 2.4-3.6 5.4-3.6 9s1.1 6.6 3.6 9c2.5-2.4 3.6-5.4 3.6-9S14.5 5.4 12 3Z",
  palette: "M12 3a9 9 0 1 0 0 18c1.5 0 2.2-1 1.8-2.3-.500-1.4.300-2.7 2-2.700H18a3 3 0 0 0 3-3c0-5.5-4-10-9-10ZM7.5 12.500v.010M9 8.500v.010M13 7v.010M16.5 9.500v.010",
  pencil: "M4 20l1-4L16 5l3 3L8 19l-4 1ZM14 7l3 3",
  play: "M7.5 5v14l11-7-11-7Z",
  plus: "M12 5v14M5 12h14",
  publish: "M20.5 3.5 3.5 10.500l7 3 3 7 7-17ZM10.5 13.500l4-4",
  redo: "m15 5 4.5 4.500L15 14M19.5 9.500H10a5.5 5.5 0 0 0 0 11h6",
  signIn: "M14 4h6v16h-6M3.5 12H15m-4-4 4 4-4 4",
  signOut: "M10 4H4v16h6M9 12h11.500m-4-4 4 4-4 4",
  settings: "M12 15.200a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.400ZM10.3 3h3.400l.500 2.6 1.7 1 2.5-.900 1.7 3-2 1.700v2l2 1.7-1.7 3-2.5-.900-1.7 1-.500 2.600h-3.400l-.500-2.6-1.7-1-2.5.900-1.7-3 2-1.700v-2l-2-1.7 1.7-3 2.5.900 1.7-1 .500-2.600Z",
  stop: "M6.5 6.500h11v11h-11z",
  sync: "M4.5 11a7.5 7.5 0 0 1 13-4.500L20 9M20 4v5h-5M19.5 13a7.5 7.5 0 0 1-13 4.500L4 15M4 20v-5h5",
  trash: "M4 7h16M9 7V4.500h6V7M6 7l1 13h10l1-13M10 11v5M14 11v5",
  undo: "M9 5 4.5 9.5 9 14M4.5 9.500H14a5.5 5.5 0 0 1 0 11H8",
  upload: "M12 15V4m-4.5 4.500L12 4l4.5 4.500M5 20h14",
  close: "M6 6l12 12M18 6 6 18",
  saved: "M6.5 3.500h11V21L12 17l-5.5 4V3.500Z",
  trained: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM8 12l3 3 5-6",
  projects: "M3.5 6.500h6l2 2.500h9v10h-17v-12.500Z",
  subflows: "M4 4h16v16H4zM8 9h4v6h4",
  inference: "M13 3 5 13.500h6L10 21l8-10.500h-6L13 3Z",
} as const;
/** These point along the reading direction, so a right-to-left layout mirrors them. */
const DIRECTIONAL = new Set<string>(["back", "next", "undo", "redo", "signIn", "signOut", "sidebar"]);

export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className={DIRECTIONAL.has(name) ? "icon flip" : "icon"} viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}
