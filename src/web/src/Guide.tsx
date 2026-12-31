import { msg } from "./i18n";
import { Fragment, useEffect } from "react";
import { EXAMPLES } from "./examples";
import { FlowPicture } from "./FlowPicture";
import { Shell } from "./Shell";
import { Icon, type IconName } from "./icons";
import "./guide.css";

const TEXT = {
  get title() { return msg.guide.howAiNoWorks; },
  get lead() { return msg.guide.aiNoBuildsRuns; },
  get back() { return msg.guide.allProjects; },
  get examples() { return msg.guide.theExamplesUnderExamples; },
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
          <FlowPicture />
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
