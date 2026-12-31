import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { OutputView, TrainingView } from "./Inspector";
import { columnsInView, FullText } from "./Table";
import { TrainingChart } from "./TrainingChart";

const training = {
  device: "cpu", seconds: 1, rows: 100,
  epochs: [
    { loss: 0.8, accuracy: 0.5, val_loss: 0.9, val_accuracy: 0.4 },
    { loss: 0.4, accuracy: 0.8, val_loss: 0.6, val_accuracy: 0.7 },
  ],
};

test("only a long value can be opened", () => {
  expect(renderToStaticMarkup(<FullText text="short" />)).toBe("<bdi>short</bdi>");
  expect(renderToStaticMarkup(<FullText text={"long ".repeat(10)} />)).toContain('<button type="button" class="full-text" aria-expanded="false"');
});

test("the columns in view are those whose middle shows", () => {
  const columns = [0, 150, 300, 450].map((left) => ({ left, width: 150 }));
  expect(columnsInView(columns, 0, 320)).toEqual([0, 1]);
  expect(columnsInView(columns, 280, 320)).toEqual([2, 3]);
});

test("a chart has a scale, the last values and an epoch to step through", () => {
  const html = renderToStaticMarkup(<TrainingChart training={training} />);
  expect(html).toContain("<span>1</span><span>0.5</span><span>0</span>");
  expect(html).toContain("Validation <b>0.7</b>");
  expect(html).toContain('aria-valuetext="Epoch 2: Training 0.4, Validation 0.6"');
});

test("the log sets one score beside its validation", () => {
  const html = renderToStaticMarkup(<TrainingView training={training} />);
  expect(html).toContain("<th>Epoch</th><th>Training</th><th>Validation</th></tr>");
  expect(html).toContain("<td>1</td><td>0.8</td><td>0.9</td>");
  expect(html).toContain("<option>Accuracy</option>");
});

test("layers are named, with their ids out of the way", () => {
  const html = renderToStaticMarkup(
    <OutputView name="Network" output={{ port: "model", kind: "network", layers: [{ class: "Linear", name: "linear_01a2c8" }] }} />,
  );
  expect(html).toContain('<ol class="layers"><li>Linear</li></ol>');
  expect(html).toContain("<code>linear_01a2c8</code>");
});
