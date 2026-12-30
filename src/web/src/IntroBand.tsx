import { Link } from "react-router";
import { Icon, type IconName } from "./icons";
import { hideIntro } from "./intro";

const TEXT = {
  title: "Build machine learning by connecting blocks",
  example: "Open an example",
  how: "How it works",
  hide: "Hide intro",
};
const STEPS: { icon: IconName; title: string; text: string }[] = [
  { icon: "data", title: "Load data", text: "Start with a built-in dataset or your own file." },
  { icon: "blocks", title: "Connect nodes", text: "Join their ports with cables to make the steps." },
  { icon: "play", title: "Run and compare", text: "See the scores of your models side by side." },
  { icon: "publish", title: "Publish an answer", text: "Let other programs ask your trained model." },
];

/** What AI-NO is, for whoever sees it for the first time. */
export function Intro({ onExample }: { onExample: () => void }) {
  return (
    <section className="intro" aria-label={TEXT.title}>
      <h1>{TEXT.title}</h1>
      <ol>
        {STEPS.map((step) => (
          <li key={step.title}>
            <Icon name={step.icon} />
            <strong>{step.title}</strong>
            <span>{step.text}</span>
          </li>
        ))}
      </ol>
      <div className="intro-actions">
        <button className="button primary" onClick={onExample}>
          <Icon name="book" />
          {TEXT.example}
        </button>
        <Link className="button" to="/guide">
          <Icon name="help" />
          {TEXT.how}
        </Link>
        <button className="button quiet intro-hide" onClick={hideIntro}>
          <Icon name="close" />
          {TEXT.hide}
        </button>
      </div>
    </section>
  );
}
