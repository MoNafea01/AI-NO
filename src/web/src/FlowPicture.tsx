import { portLabel } from "./graph";
import { msg } from "./i18n";
import "./flow-picture.css";

const WIDTH = 148;
const HEAD = 34;
const ROW = 26;

type Kind = "data" | "model";
type Port = [name: string, kind: Kind];
interface Card { x: number; y: number; name: string; kind: Kind; ins: Port[]; outs: Port[]; reading: string; score?: boolean }

/** The Iris example, short: what is loaded, split, learned from and measured, from left to right. */
const CARDS = (): Card[] => [
  { x: 20, y: 34, name: msg.guide.dataLoader, kind: "data", ins: [], outs: [["X", "data"], ["y", "data"]], reading: "150 × 4" },
  { x: 20, y: 212, name: "SVC", kind: "model", ins: [], outs: [["Model", "model"]], reading: "SVC" },
  { x: 216, y: 34, name: msg.guide.trainTestSplit, kind: "data", ins: [["X", "data"], ["y", "data"]], outs: [["train", "data"], ["test", "data"]], reading: "105 + 45" },
  { x: 412, y: 162, name: msg.guide.modelFitter, kind: "model", ins: [["Data", "data"], ["Model", "model"]], outs: [["Model", "model"]], reading: "SVC" },
  { x: 608, y: 60, name: msg.guide.modelEvaluator, kind: "data", ins: [["Data", "data"], ["Model", "model"]], outs: [], reading: "0.98", score: true },
];
/** From an output to an input: [card, port, card, port]. */
const CABLES: [number, number, number, number][] = [[0, 0, 2, 0], [0, 1, 2, 1], [2, 0, 3, 0], [1, 0, 3, 1], [2, 1, 4, 0], [3, 0, 4, 1]];

const portY = (card: Card, i: number) => card.y + HEAD + 18 + i * ROW;
const heightOf = (card: Card) => HEAD + 10 + Math.max(card.ins.length, card.outs.length) * ROW + 30;

const Dot = ({ x, y, kind }: { x: number; y: number; kind: Kind }) => kind === "model"
  ? <rect className="dot model" x={x - 5} y={y - 5} width="10" height="10" transform={`rotate(45 ${x} ${y})`} />
  : <circle className="dot data" cx={x} cy={y} r="5.5" />;

/** A small workflow that looks like the canvas: the same blocks, ports and cables, in the theme's own colours. */
export function FlowPicture() {
  const cards = CARDS();
  return (
    <svg className="flow-picture" viewBox="0 0 776 330" role="img" aria-label={msg.guide.aWorkflowAData} direction="ltr">
      <defs>
        <pattern id="flow-grid" width="20" height="20" patternUnits="userSpaceOnUse"><circle cx="10" cy="10" r="1.2" /></pattern>
      </defs>
      <rect className="flow-sheet" width="776" height="330" />
      <rect fill="url(#flow-grid)" width="776" height="330" />
      {CABLES.map(([from, out, to, into], i) => {
        const [a, b] = [cards[from]!, cards[to]!];
        const [x1, y1, x2, y2] = [a.x + WIDTH, portY(a, out), b.x, portY(b, into)];
        const bend = Math.max(24, (x2 - x1) / 2);
        const d = `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
        return (
          <g key={i} className={a.outs[out]![1]}>
            <path className="cable" d={d} />
            <path className="pulse" d={d} pathLength="100" style={{ animationDelay: `${(a.x / 196) * 0.55}s` }} />
          </g>
        );
      })}
      {cards.map((card, n) => {
        const height = heightOf(card);
        return (
          <g key={n} className={card.kind}>
            <rect className="box" x={card.x} y={card.y} width={WIDTH} height={height} rx="11" />
            <path className="head" d={`M${card.x + 1} ${card.y + HEAD}v-23a10 10 0 0 1 10-10h${WIDTH - 22}a10 10 0 0 1 10 10v23z`} />
            <text className="name" x={card.x + WIDTH / 2} y={card.y + 22} textAnchor="middle">{card.name}</text>
            {card.ins.map(([name, kind], i) => (
              <g key={name} className={kind}>
                <text className="port" x={card.x + 13} y={portY(card, i) + 4}>{portLabel(name)}</text>
                <Dot x={card.x} y={portY(card, i)} kind={kind} />
              </g>
            ))}
            {card.outs.map(([name, kind], i) => (
              <g key={name} className={kind}>
                <text className="port" x={card.x + WIDTH - 13} y={portY(card, i) + 4} textAnchor="end">{portLabel(name)}</text>
                <Dot x={card.x + WIDTH} y={portY(card, i)} kind={kind} />
              </g>
            ))}
            <path className="rule" d={`M${card.x} ${card.y + height - 28}h${WIDTH}`} />
            {card.score && <text className="note" x={card.x + 13} y={card.y + height - 10}>{msg.training.accuracy}</text>}
            <text className={card.score ? "reading score" : "reading"} x={card.x + WIDTH - 13} y={card.y + height - 10} textAnchor="end">{card.reading}</text>
          </g>
        );
      })}
    </svg>
  );
}
