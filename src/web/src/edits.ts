import type { NodePatch } from "./api";

/**
 * Collects edits, so that many of them travel in one request.
 *
 * The first edit starts the clock. When it ends, `send` gets one patch for each node that changed, with
 * only the last value of everything that was edited.
 */
export class Edits {
  private patches = new Map<string, NodePatch>();
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor(
    private send: (edits: (NodePatch & { id: string })[]) => void,
    private wait = 1000,
  ) {}

  get empty(): boolean {
    return this.patches.size === 0;
  }

  add(id: string, patch: NodePatch): void {
    this.patches.set(id, { ...this.patches.get(id), ...patch });
    this.timer ??= setTimeout(() => this.flush(), this.wait);
  }

  /** Send what there is now, without waiting. */
  flush(): void {
    clearTimeout(this.timer);
    this.timer = undefined;
    if (this.empty) return;
    const edits = [...this.patches].map(([id, patch]) => ({ ...patch, id }));
    this.patches.clear();
    this.send(edits);
  }
}
