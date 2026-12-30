import { msg } from "./i18n";
import type { Training } from "./api";

export type Epochs = Pick<Training, "epochs" | "at">;

/** Which epochs the scores belong to. */
export const epochsAt = (training: Epochs): number[] => training.at ?? training.epochs.map((_, i) => i + 1);

export interface Score {
  name: string;
  /** Of each epoch, on the rows it learned from. */
  learned: number[];
  /** The same on the rows kept aside, if there are any. */
  checked: number[] | null;
  top: number;
}

const NAMES: Record<string, string> = { get loss() { return msg.training.loss; }, get accuracy() { return msg.training.accuracy; }, get mse() { return msg.training.meanSquaredError; }, get mae() { return msg.training.meanAbsoluteError; } };

/** One chart for each score. Accuracy always goes to 1, so that a small step does not look like a large one. */
export function trainingScores({ epochs }: Epochs): Score[] {
  return Object.keys(epochs[0] ?? {})
    .filter((key) => !key.startsWith("val_"))
    .map((key) => {
      const learned = epochs.map((e) => e[key]!);
      const checked = `val_${key}` in epochs[0]! ? epochs.map((e) => e[`val_${key}`]!) : null;
      return {
        name: NAMES[key] ?? key,
        learned,
        checked,
        top: key === "accuracy" ? 1 : Math.max(...learned, ...(checked ?? [])) || 1,
      };
    });
}
