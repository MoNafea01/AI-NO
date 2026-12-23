/**
 * How often to ask for changes. Each time keeps the server and its database awake, so a page that nobody has
 * touched for a while asks less, and then no more until somebody does. A hidden page does not ask at all: the
 * queries stop by themselves.
 */
const IDLE = 60_000;
const LONG_IDLE = 5 * 60_000;

let active = Date.now();

export function pace(usual: number, now = Date.now()): number | false {
  const idle = now - active;
  return idle < IDLE ? usual : idle < LONG_IDLE ? 15_000 : false;
}

/** The page is in use: somebody touched it, or a change arrived. Says whether it was left alone before. */
export function used(now = Date.now()): boolean {
  const wasIdle = now - active >= IDLE;
  active = now;
  return wasIdle;
}
