import { expect, it } from "vitest";
import { epochsAt, trainingScores } from "./training";

const epochs = [
  { loss: 1.5, accuracy: 0.4, val_loss: 1.8, val_accuracy: 0.5 },
  { loss: 0.6, accuracy: 0.8, val_loss: 0.9, val_accuracy: 0.7 },
];

it("draws each score with its check", () => {
  expect(trainingScores({ epochs })).toEqual([
    { name: "Loss", learned: [1.5, 0.6], checked: [1.8, 0.9], top: 1.8 },
    { name: "Accuracy", learned: [0.4, 0.8], checked: [0.5, 0.7], top: 1 },
  ]);
  expect(trainingScores({ epochs: [{ loss: 0 }] })).toEqual([{ name: "Loss", learned: [0], checked: null, top: 1 }]);
  expect(trainingScores({ epochs: [] })).toEqual([]);
});

it("knows which epochs they are", () => {
  expect(epochsAt({ epochs, at: [1, 200] })).toEqual([1, 200]);
  expect(epochsAt({ epochs })).toEqual([1, 2]); // from before they were numbered
});
