import { msg } from "./i18n";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { api } from "./api";
import { useAccount } from "./App";
import { setAppearance, THEMES, tokensOf, useAppearance } from "./appearance";
import { createExample, EXAMPLES, type ExampleName } from "./examples";
import { Diagram } from "./Guide";
import { Icon, type IconName } from "./icons";
import { hideIntro, useIntroHidden } from "./intro";
import { ChooseExample, NewProject, ProjectActions, StatusChip } from "./Projects";
import { Shell } from "./Shell";
import { errorText, timeAgo, useToast } from "./ui";
import "./home.css";

const TEXT = {
  get eyebrow() { return msg.homePage.machineLearningByConnecting; },
  get title() { return msg.homePage.buildTrainAndUse; },
  get lead() { return msg.homePage.eachBlockDoesOne; },
  get iris() { return msg.homePage.openTheIrisExample; },
  get blank() { return msg.homePage.blankProject; },
  get read() { return msg.homePage.readTheGuide; },
  get hide() { return msg.homePage.hideThisIntroduction; },
  get banner() { return msg.homePage.newHere; },
  get openGuide() { return msg.homePage.openTheGuide; },
  get continue() { return msg.homePage.continueWhereYouLeft; },
  get all() { return msg.homePage.allProjects; },
  get how() { return msg.homePage.howItWorks; },
  get howNote() { return msg.homePage.fourStepsOneAfter; },
  get nodes() { return msg.homePage.nodes; },
  get uses() { return msg.homePage.whatPeopleUseIt; },
  get kinds() { return msg.homePage.theThreeKindsOf; },
  get examples() { return msg.homePage.startFromAnExample; },
  get examplesNote() { return msg.homePage.finishedWorkflowsOpenOne; },
  get yours() { return msg.homePage.makeItYours; },
  get yoursNote() { return msg.homePage.themeLightOrDark; },
};
const FACTS = (): [IconName, string][] => [
  ["shield", msg.homePage.yourDataStaysHere],
  ["account", msg.homePage.noAccountNeeded],
  ["computer", msg.homePage.cpuOrNvidiaGpu],
];
type Row = { icon: IconName; title: string; text: string };
const STEPS: (Row & { nodes: string })[] = [
  { icon: "data", get title() { return msg.homePage.loadData; }, get text() { return msg.homePage.aTableCsvOr; }, get nodes() { return msg.homePage.dataLoader; } },
  { icon: "prepare", get title() { return msg.homePage.prepareIt; }, get text() { return msg.homePage.splitIntoTrainingAnd; }, get nodes() { return msg.homePage.trainTestSplitStandard; } },
  { icon: "target", get title() { return msg.homePage.trainAndMeasure; }, get text() { return msg.homePage.pickAModelOr; }, get nodes() { return msg.homePage.modelFitterModelEvaluator; } },
  { icon: "publish", get title() { return msg.homePage.useIt; }, get text() { return msg.homePage.publishAnInferenceFlow; }, get nodes() { return msg.homePage.requestResponse; } },
];
const USES: Row[] = [
  { icon: "grid", get title() { return msg.homePage.classifyRowsOfA; }, get text() { return msg.homePage.flowersCustomersSensorReadings; } },
  { icon: "blocks", get title() { return msg.homePage.recogniseImages; }, get text() { return msg.homePage.photosInOneFolder; } },
  { icon: "chart", get title() { return msg.homePage.compareModelsSideBy; }, get text() { return msg.homePage.trainTwoOrThree; } },
  { icon: "publish", get title() { return msg.homePage.giveAModelTo; }, get text() { return msg.homePage.publishItThenCall; } },
];
const KINDS: (Row & { to: string })[] = [
  { to: "/projects", icon: "projects", get title() { return msg.homePage.projects; }, get text() { return msg.homePage.yourWorkflowsAProject; } },
  { to: "/subflows", icon: "subflows", get title() { return msg.homePage.subflows; }, get text() { return msg.homePage.aGroupOfNodes; } },
  { to: "/inference", icon: "inference", get title() { return msg.homePage.inferenceFlows; }, get text() { return msg.homePage.answerOtherProgramsWith; } },
];
const CHIPS = (): Record<ExampleName, [IconName, string][]> => ({
  iris: [["grid", msg.homePage.table], ["history", msg.homePage.seconds]],
  fashion: [["data", msg.homePage.photos], ["layers", msg.homePage.network]],
  garbage: [["upload", msg.homePage.needsAZip], ["chart", msg.homePage.n3Models]],
});

/** An old link to the list, which was at "/", with its filters. */
export function oldListLink(search: string) {
  const asked = new URLSearchParams(search);
  return asked.has("models") || asked.has("datasets") ? `/projects${search}` : null;
}

/** Where the app opens: what it is, the latest work, and a way to start. */
export function HomePage() {
  const { search } = useLocation();
  const old = oldListLink(search);
  return old ? <Navigate to={old} replace /> : <Welcome />;
}

function Welcome() {
  const { canServe, canUpload } = useAccount();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const hidden = useIntroHidden();
  const look = useAppearance();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [choosing, setChoosing] = useState<ExampleName | null>(null);
  const [opening, setOpening] = useState(false);
  const recent = [...(projects.data ?? [])].sort((a, b) => b.id.localeCompare(a.id)).slice(0, 3);
  const nodes = useQueries({
    queries: recent.map((p) => ({ queryKey: ["project-nodes", p.id], queryFn: () => api.projectNodes(p.id) })),
  });
  // Whoever has no project yet has nothing else to look at.
  const full = !hidden || projects.data?.length === 0;

  function made(id: string) {
    void queryClient.invalidateQueries({ queryKey: ["projects"] });
    navigate(`/projects/${id}`);
  }

  async function open(name: ExampleName) {
    if (name === "garbage") return setChoosing(name); // it asks for the images first
    setOpening(true);
    try {
      const components = await queryClient.fetchQuery({ queryKey: ["components"], queryFn: api.components, staleTime: Infinity });
      made(await createExample(name, components, null));
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    } finally {
      setOpening(false);
    }
  }

  return (
    <Shell actions={<ProjectActions />}>
      <main className="home">
        {full ? (
          <section className="hero">
            <div>
              <p className="eyebrow"><Icon name="blocks" />{TEXT.eyebrow}</p>
              <h1>{TEXT.title}</h1>
              <p className="lead">{TEXT.lead}</p>
              <div className="hero-actions">
                <button className="button primary" disabled={opening} onClick={() => void open("iris")}>
                  <Icon name="play" />{TEXT.iris}
                </button>
                <button className="button" onClick={() => setCreating(true)}>
                  <Icon name="plus" />{TEXT.blank}
                </button>
                <Link className="button quiet" to="/guide">
                  <Icon name="book" />{TEXT.read}
                </Link>
              </div>
              <ul className="facts">
                {FACTS().map(([icon, fact]) => <li key={fact}><Icon name={icon} />{fact}</li>)}
              </ul>
            </div>
            <Diagram />
            {!!projects.data?.length && (
              <button className="icon-button hero-close" aria-label={TEXT.hide} title={TEXT.hide} onClick={hideIntro}>
                <Icon name="close" />
              </button>
            )}
          </section>
        ) : (
          <p className="banner">
            <Icon name="book" />{TEXT.banner} <Link to="/guide">{TEXT.openGuide}</Link>
          </p>
        )}

        {!!recent.length && (
          <section>
            <div className="section-head">
              <h2>{TEXT.continue}</h2>
              <Link to="/projects">{TEXT.all}<Icon name="next" /></Link>
            </div>
            <ul className="panel recent">
              {recent.map((p, i) => {
                const own = nodes[i]?.data;
                const count = own?.filter((n) => !n.parent_id).length;
                return (
                  <li key={p.id}>
                    <Link className="row" to={`/projects/${p.id}`}>
                      <span className="tile"><Icon name="projects" /></span>
                      <span className="row-text">
                        <strong dir="auto">{p.name}</strong>
                        {p.description && <span dir="auto">{p.description}</span>}
                      </span>
                      {own && <StatusChip nodes={own} />}
                      <small>{count === undefined ? "" : `${msg.amount.node(count)}${msg.ui.comma}`}{msg.homePage.created(timeAgo(p.created_at))}</small>
                      <Icon name="next" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <section>
          <div className="section-head">
            <h2>{TEXT.how}</h2>
            <p>{TEXT.howNote}</p>
          </div>
          <ol className="steps">
            {STEPS.map((step, i) => (
              <li key={step.title} className="panel">
                <span className="tile"><Icon name={step.icon} /></span>
                <span className="step-number" aria-hidden="true">{`0${i + 1}`}</span>
                <strong>{step.title}</strong>
                <span>{step.text}</span>
                <small>{TEXT.nodes} <b>{step.nodes}</b></small>
              </li>
            ))}
          </ol>
        </section>

        <div className="two">
          <section className="panel">
            <h2>{TEXT.uses}</h2>
            {USES.map((use) => (
              <div key={use.title} className="row">
                <span className="tile"><Icon name={use.icon} /></span>
                <span className="row-text"><strong>{use.title}</strong><span>{use.text}</span></span>
              </div>
            ))}
          </section>
          <section className="panel">
            <h2>{TEXT.kinds}</h2>
            {KINDS.filter((kind) => canServe || kind.to !== "/inference").map((kind) => (
              <Link key={kind.to} className="row" to={kind.to}>
                <span className="tile"><Icon name={kind.icon} /></span>
                <span className="row-text"><strong>{kind.title}</strong><span>{kind.text}</span></span>
                <Icon name="next" />
              </Link>
            ))}
          </section>
        </div>

        <section>
          <div className="section-head">
            <h2>{TEXT.examples}</h2>
            <p>{TEXT.examplesNote}</p>
          </div>
          <ul className="example-cards">
            {EXAMPLES.map(({ name, title, about }) => (
              <li key={name}>
                <button className="panel" disabled={opening || (name === "garbage" && !canUpload)} onClick={() => void open(name)}>
                  <strong><Icon name="sparkle" />{title}</strong>
                  <span>{about}</span>
                  <span className="card-chips">
                    {CHIPS()[name].map(([icon, chip]) => <span key={chip} className="chip data"><Icon name={icon} />{chip}</span>)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>

        <section className="panel yours">
          <span className="tile"><Icon name="palette" /></span>
          <span className="row-text"><strong>{TEXT.yours}</strong><span>{TEXT.yoursNote}</span></span>
          <div className="swatches" role="radiogroup" aria-label={TEXT.yours}>
            {THEMES.map((t) => (
              <label key={t.id}>
                <input type="radio" name="home-theme" checked={look.theme === t.id} onChange={() => setAppearance({ theme: t.id })} />
                <span className="swatch-dots" data-theme={t.id} style={tokensOf(look, t.id)} aria-hidden="true"><i /><i /><i /></span>
                {t.label}
              </label>
            ))}
          </div>
        </section>
      </main>
      {creating && <NewProject onClose={() => setCreating(false)} />}
      {choosing && <ChooseExample first={choosing} onClose={() => setChoosing(null)} onMade={made} />}
    </Shell>
  );
}
