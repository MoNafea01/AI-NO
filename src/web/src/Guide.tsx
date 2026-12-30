import { msg } from "./i18n";
import { Fragment, useEffect } from "react";
import { EXAMPLES } from "./examples";
import { Shell } from "./Shell";
import { Icon, type IconName } from "./icons";
import "./guide.css";

const TEXT = {
  get title() { return msg.guide.howAiNoWorks; },
  get lead() { return msg.guide.aiNoBuildsRuns; },
  get back() { return msg.guide.allProjects; },
  get examples() { return msg.guide.theExamplesUnderExamples; },
  get diagram() { return msg.guide.aWorkflowAData; },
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
    get title() { return msg.guide.whoItIsFor; },
    get text() { return msg.guide.forAnyoneWhoWants; },
  },
  {
    icon: "blocks",
    get title() { return msg.guide.whatYouCanDo; },
    get items(): [string, string][] { return [
      [msg.guide.loadData, msg.guide.builtInDatasetsOr],
      [msg.guide.prepareData, msg.guide.scalersEncodersAndImputers],
      [msg.guide.trainModels, msg.guide.linearAndLogisticRegression],
      [msg.guide.buildNeuralNetworks, msg.guide.putLayersTogetherThen],
      [msg.guide.measureAndCompare, msg.guide.splitTheDataInto],
      [msg.guide.splitJoinAndSave, msg.guide.routeDataBetweenNodes],
    ]; },
  },
];

const WORKFLOW: Section = {
  icon: "play",
  get title() { return msg.guide.howAWorkflowWorks; },
  get items(): [string, string][] { return [
    [msg.guide.nodes, msg.guide.eachNodeDoesOne],
    [msg.guide.ports, msg.guide.theInputsAndOutputs],
    [msg.guide.cables, msg.guide.dragFromAnOutput],
    [msg.guide.run, msg.guide.pressRunOrCtrl],
    [msg.guide.results, msg.guide.selectANodeTo],
  ]; },
};

const MORE: Section[] = [
  {
    icon: "subflows",
    get title() { return msg.guide.subflows; },
    get text() { return msg.guide.aSubflowIsA; },
  },
  {
    icon: "inference",
    get title() { return msg.guide.inferenceFlows; },
    get text() { return msg.guide.anInferenceFlowAnswers; },
    get items(): [string, string][] { return [
      [msg.guide.makeOne, msg.guide.selectTheNodeThat],
      [msg.guide.endpoint, msg.guide.givesTheAddressThe],
      [msg.guide.examples, msg.guide.rowsOrImagesWith],
      [msg.guide.monitoring, msg.guide.howManyRequestsCame],
    ]; },
  },
  {
    icon: "projects",
    get title() { return msg.guide.onYourComputerAnd; },
    get items(): [string, string][] { return [
      [msg.guide.yourComputer, msg.guide.projectsDataAndResults],
      [msg.guide.aServer, msg.guide.signInToSync],
    ]; },
  },
  {
    icon: "palette",
    get title() { return msg.guide.settingsAndThemes; },
    get items(): [string, string][] { return [
      [msg.guide.appearance, msg.guide.thePaletteButtonAt],
      [msg.guide.settings, msg.guide.inTheSideMenu],
    ]; },
  },
];

export function Guide() {
  useEffect(() => {
    document.title = msg.guide.aiNo(TEXT.title);
    return () => {
      document.title = "AI-NO";
    };
  }, []);
  return (
    <Shell>
      <main className="guide">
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
    </Shell>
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
  { x: 4, y: 8, get name() { return msg.guide.dataLoader; }, carries: "data" },
  { x: 196, y: 8, get name() { return msg.guide.trainTestSplit; }, carries: "data" },
  { x: 4, y: 88, name: "SVC", carries: "model" },
  { x: 196, y: 88, get name() { return msg.guide.modelFitter; }, carries: "model" },
  { x: 196, y: 168, get name() { return msg.guide.modelEvaluator; }, carries: "data" },
];
const CABLES = [
  { d: "M144 30H196", carries: "data" },
  { d: "M266 52V88", carries: "data" },
  { d: "M144 110H196", carries: "model" },
  { d: "M266 132V168", carries: "model" },
];

/** A small workflow, drawn with the theme's own colours. */
export function Diagram() {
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
