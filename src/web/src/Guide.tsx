import { Fragment, useEffect } from "react";
import { Link } from "react-router";
import { EXAMPLES } from "./examples";
import { HeaderEnd } from "./Header";
import { Icon, type IconName } from "./icons";
import { Mark } from "./ui";
import "./guide.css";

const TEXT = {
  title: "How AI-NO works",
  lead: "AI-NO builds, runs and compares machine learning pipelines: you connect blocks, called nodes, in a visual editor.",
  back: "All projects",
  examples: "The examples, under Examples on the projects page",
  diagram: "A workflow: a data loader and a train test split give data to a model fitter, which trains an SVC that an evaluator measures.",
};

interface Section {
  icon: IconName;
  title: string;
  text?: string;
  items?: [term: string, about: string][];
}

const SECTIONS: Section[] = [
  {
    icon: "account",
    title: "Who it is for",
    text: "For anyone who wants to try, compare and use machine learning without writing the pipeline code. The app you install needs no account, database server or Docker.",
  },
  {
    icon: "blocks",
    title: "What you can do",
    items: [
      ["Load data", "Built-in datasets or your own files."],
      ["Prepare data", "Scalers, encoders and imputers for missing values."],
      ["Train models", "Linear and logistic regression, support vector machines, trees, random forests, boosting, naive Bayes and nearest neighbours."],
      ["Build neural networks", "Put layers together, then compile and train the network."],
      ["Measure and compare", "Split the data into training and test parts, and score each model."],
      ["Split, join and save", "Route data between nodes and keep results for later."],
    ],
  },
];

const WORKFLOW: Section = {
  icon: "play",
  title: "How a workflow works",
  items: [
    ["Nodes", "Each node does one step. Add it from the list beside the canvas, and select it to change its settings."],
    ["Ports", "The inputs and outputs of a node. A circle carries data, a diamond a model, and a square only says a step is done."],
    ["Cables", "Drag from an output to an input. The colour shows what the cable carries."],
    ["Run", "Press Run, or Ctrl+Enter, to run everything that is new or has changed."],
    ["Results", "Select a node to see what it gave. History keeps saved versions and earlier runs."],
  ],
};

const MORE: Section[] = [
  {
    icon: "subflows",
    title: "Subflows",
    text: "A subflow is a group of nodes with its own inputs and outputs, such as cleaning a table and training a model on it. Build it once, try it, publish it as a version, then use it as one node in your workflows.",
  },
  {
    icon: "inference",
    title: "Inference flows",
    text: "An inference flow answers other programs with what you trained, and never trains anything itself. In the app on your computer it answers while AI-NO is open.",
    items: [
      ["Make one", "Select the node that trained the model or predicts, choose Create inference flow, try the sample, then Publish."],
      ["Endpoint", "Gives the address, the key and code to copy."],
      ["Examples", "Rows or images with known answers: publishing tells you if a new version does worse."],
      ["Monitoring", "How many requests came, how fast they were answered, what failed and what the model answered."],
    ],
  },
  {
    icon: "projects",
    title: "On your computer and on a server",
    items: [
      ["Your computer", "Projects, data and results stay with you, and workflows run here. No account is needed."],
      ["A server", "Sign in to sync the projects you choose. Results, models and data files are not sent. The hosted website edits workflows but does not run them."],
    ],
  },
  {
    icon: "palette",
    title: "Settings and themes",
    items: [
      ["Appearance", "The palette button at the top changes the theme, and light or dark. More colours lets you choose your own."],
      ["Settings", "In the menu with your name, at the top: your account, syncing, the CPU or GPU, and the version."],
    ],
  },
];

export function Guide() {
  useEffect(() => {
    document.title = `${TEXT.title} – AI-NO`;
    return () => {
      document.title = "AI-NO";
    };
  }, []);
  return (
    <div className="projects">
      <header>
        <Link to="/" className="brand" aria-label={TEXT.back} title={TEXT.back}>
          <Mark /> AI-NO
        </Link>
        <HeaderEnd />
      </header>
      <main className="guide">
        <Link to="/" className="button">
          <Icon name="projects" />
          {TEXT.back}
        </Link>
        <h1>{TEXT.title}</h1>
        <p>{TEXT.lead}</p>
        {SECTIONS.map((s) => (
          <Part key={s.title} {...s} />
        ))}
        <section>
          <h2>
            <Icon name="book" />
            {TEXT.examples}
          </h2>
          <dl>
            {EXAMPLES.map((e) => (
              <Fragment key={e.name}>
                <dt>{e.title}</dt>
                <dd>{e.about}</dd>
              </Fragment>
            ))}
          </dl>
        </section>
        <Part {...WORKFLOW}>
          <Diagram />
        </Part>
        {MORE.map((s) => (
          <Part key={s.title} {...s} />
        ))}
      </main>
    </div>
  );
}

function Part({ icon, title, text, items, children }: Section & { children?: React.ReactNode }) {
  return (
    <section>
      <h2>
        <Icon name={icon} />
        {title}
      </h2>
      {text && <p>{text}</p>}
      {children}
      {items && (
        <dl>
          {items.map(([term, about]) => (
            <Fragment key={term}>
              <dt>{term}</dt>
              <dd>{about}</dd>
            </Fragment>
          ))}
        </dl>
      )}
    </section>
  );
}

const BOXES = [
  { x: 4, y: 8, name: "Data Loader", carries: "data" },
  { x: 196, y: 8, name: "Train Test Split", carries: "data" },
  { x: 4, y: 88, name: "SVC", carries: "model" },
  { x: 196, y: 88, name: "Model Fitter", carries: "model" },
  { x: 196, y: 168, name: "Model Evaluator", carries: "data" },
];
const CABLES = [
  { d: "M144 30H196", carries: "data" },
  { d: "M266 52V88", carries: "data" },
  { d: "M144 110H196", carries: "model" },
  { d: "M266 132V168", carries: "model" },
];

/** A small workflow, drawn with the theme's own colours. */
function Diagram() {
  return (
    <svg className="guide-diagram" viewBox="0 0 340 216" role="img" aria-label={TEXT.diagram}>
      {CABLES.map((c) => (
        <path key={c.d} className={c.carries} d={c.d} />
      ))}
      {BOXES.map((b) => (
        <g key={b.name} className={b.carries}>
          <rect x={b.x} y={b.y} width="140" height="44" rx="10" />
          <text x={b.x + 70} y={b.y + 27} textAnchor="middle">
            {b.name}
          </text>
        </g>
      ))}
    </svg>
  );
}
