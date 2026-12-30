import { msg } from "../i18n";
import { useState, type KeyboardEvent, type PointerEvent } from "react";
import { formatValue } from "../graph";
import { epochsAt, type Epochs, type Score, trainingScores } from "../training";
import "./data-preview.css";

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
  /** The arrow keys go along the epochs, as a finger or the pointer does. */
  const step = (e: KeyboardEvent) => {
    const now = near ?? at.length - 1;
    const to = { ArrowLeft: now - 1, ArrowDown: now - 1, ArrowRight: now + 1, ArrowUp: now + 1, Home: 0, End: at.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    setNear(Math.min(at.length - 1, Math.max(0, to)));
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
  const said = msg.trainingChart.fromEpochToTo(name, at[0], at[end], formatValue(learned[0]), formatValue(learned[end]));
  const checkSaid = checked ? msg.trainingChart.validationTo(formatValue(checked[0]), formatValue(checked[end])) : "";
  const i = near ?? end;
  const here = msg.trainingChart.epochTraining(at[i], formatValue(learned[i]), checked ? msg.trainingChart.validation(formatValue(checked[i])) : "");
  return (
    <figure className="chart" aria-label={said + checkSaid}>
      <figcaption>
        <strong>{name}</strong>
        <span className="lines">
          <span>
            <i className="key" /> {checked ? msg.trainingChart.training : msg.trainingChart.last} <b>{formatValue(learned[end])}</b>
          </span>
          {checked && (
            <span>
              <i className="key second" /> {msg.trainingChart.validation2} <b>{formatValue(checked[end])}</b>
            </span>
          )}
        </span>
      </figcaption>
      <div className="chart-frame">
        <div className="chart-scale" aria-hidden="true">
          <span>{formatValue(top)}</span>
          <span>{formatValue(top / 2)}</span>
          <span>0</span>
        </div>
        <div className="plot" tabIndex={0} role="slider" aria-label={msg.trainingChart.byEpoch(name)} aria-valuemin={at[0]}
          aria-valuemax={at[end]} aria-valuenow={at[i]} aria-valuetext={here}
          onKeyDown={step} onFocus={() => setNear((was) => was ?? end)} onBlur={() => setNear(null)}
          onPointerMove={pick} onPointerDown={pick}
          // A finger leaves as soon as it is lifted: what it picked stays until something else is.
          onPointerLeave={(e) => { if (e.pointerType === "mouse") setNear(null); }}>
          {checked && line(checked, "second")}
          {line(learned, "")}
          {near !== null && near <= end && (
            <div className="chart-tip" style={x(near) < 50 ? { left: `${x(near)}%` } : { right: `${100 - x(near)}%` }}>
              <strong>{msg.trainingChart.epoch(at[near])}</strong>
              <span>
                {msg.trainingChart.training} <b>{formatValue(learned[near])}</b>
              </span>
              {checked && (
                <span>
                  {msg.trainingChart.validation2} <b>{formatValue(checked[near])}</b>
                </span>
              )}
            </div>
          )}
        </div>
        <div className="chart-times">
          <span>{msg.trainingChart.epoch1}</span>
          <span>{last.toLocaleString("en")}</span>
        </div>
      </div>
    </figure>
  );
}
