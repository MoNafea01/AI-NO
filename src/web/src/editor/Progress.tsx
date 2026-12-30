import { msg } from "../i18n";
import { useEffect, useState } from "react";
import type { Run, RunStep, StepProgress } from "../api";
import { doing, formatValue, leftText, timeText } from "../graph";
import { TrainingChart } from "./TrainingChart";

/** How long something has been running, counted on while it does. */
export function Elapsed({ since, ahead = 0 }: { since: string | null | undefined; ahead?: number }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  if (!since) return null;
  // Not announced each second by a screen reader.
  return (
    <span className="elapsed" aria-hidden="true">
      {timeText(Math.max(0, Math.floor((Date.now() + ahead - new Date(since).getTime()) / 1000)))}
    </span>
  );
}

/** Without numbers, as for a scikit-learn model, it only shows that something is being done. */
export function Bar({ progress }: { progress: StepProgress | null | undefined }) {
  return <progress className="run-progress" max={progress?.total} value={progress?.done} aria-label={msg.progress.progress} />;
}

/** All that is known of the node that is running. */
export function StepState({ step, run }: { step: RunStep; run: Run }) {
  const progress = step.progress;
  const scores = Object.entries(progress?.scores ?? {});
  return (
    <section className="step-state">
      <p>
        <strong>{doing(progress) || msg.progress.running}</strong>
        <Elapsed since={step.started_at} ahead={run.ahead} />
      </p>
      <Bar progress={progress} />
      {progress?.left != null && <p className="hint">{msg.progress.left(leftText(progress.left))}</p>}
      {progress?.history && <TrainingChart training={progress.history} total={progress.epochs} />}
      {scores.length > 0 && (
        <p className="hint">
          {msg.progress.afterEpoch(progress!.epoch! - 1, scores.map(([name, value]) => `${name.replace("val_", "validation ").replaceAll("_", " ")} ${formatValue(value)}`).join(", "))}
        </p>
      )}
    </section>
  );
}
