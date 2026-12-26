import { useState, type PointerEvent } from "react";
import { formatValue } from "../graph";
import { epochsAt, type Epochs, type Score, trainingScores } from "../training";

/** How the loss and the other scores change from epoch to epoch. `total` leaves room for those to come. */
export function TrainingChart({ training, total }: { training: Epochs; total?: number }) {
  const at = epochsAt(training);
  const last = Math.max(total ?? 0, at.at(-1) ?? 0);
  if (last < 2) return null; // one epoch makes no line
  return (
    <div className="training-charts">
      {trainingScores(training).map((score) => (
        <ScoreChart key={score.name} score={score} at={at} last={last} />
      ))}
    </div>
  );
}

function ScoreChart({ score, at, last }: { score: Score; at: number[]; last: number }) {
  const { name, learned, checked, top } = score;
  const [near, setNear] = useState<number | null>(null);
  const x = (i: number) => ((at[i]! - 1) / (last - 1)) * 100;
  const y = (value: number) => (value / top) * 100;
  const pick = (e: PointerEvent<HTMLElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const wanted = ((e.clientX - box.left) / box.width) * 100;
    setNear(at.reduce((best, _, i) => (Math.abs(x(i) - wanted) < Math.abs(x(best) - wanted) ? i : best), 0));
  };
  const line = (values: number[], look: string) => (
    <>
      <svg className={look} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d={values.map((v, i) => `${i ? "L" : "M"}${x(i)} ${100 - y(v)}`).join("")} />
      </svg>
      {values.map((v, i) =>
        i === near || values.length === 1 ? <i key={i} className={`dot ${look}`} style={{ left: `${x(i)}%`, bottom: `${y(v)}%` }} /> : null,
      )}
    </>
  );
  const end = learned.length - 1;
  const said = `${name} from epoch ${at[0]} to ${at[end]}: ${formatValue(learned[0])} to ${formatValue(learned[end])}`;
  const checkSaid = checked ? `. On the rows kept aside: ${formatValue(checked[0])} to ${formatValue(checked[end])}` : "";
  return (
    <figure className="chart" role="img" aria-label={said + checkSaid}>
      <figcaption>
        <strong>{name}</strong>
        {checked && (
          <span className="lines">
            <span>
              <i className="key" /> Training
            </span>
            <span>
              <i className="key second" /> Check
            </span>
          </span>
        )}
      </figcaption>
      <span className="chart-top">{formatValue(top)}</span>
      <div className="plot" onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setNear(null)}>
        {checked && line(checked, "second")}
        {line(learned, "")}
        {near !== null && near <= end && (
          <div className="chart-tip" style={x(near) < 50 ? { left: `${x(near)}%` } : { right: `${100 - x(near)}%` }}>
            <strong>Epoch {at[near]}</strong>
            <span>
              Training <b>{formatValue(learned[near])}</b>
            </span>
            {checked && (
              <span>
                Check <b>{formatValue(checked[near])}</b>
              </span>
            )}
          </div>
        )}
      </div>
      <div className="chart-times">
        <span>Epoch 1</span>
        <span>{last.toLocaleString("en")}</span>
      </div>
    </figure>
  );
}
