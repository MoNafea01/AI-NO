"""How the endpoints do: how many requests, how fast, what went wrong and what was answered.

Requests are counted in memory and added to one row for each hour and version (``EndpointHour``)
every few seconds, so an answer never waits for the database. What was sent is not kept.
"""

import logging
import math
import threading
from collections import Counter
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone

from app.db.sql.models.endpoint_hour import EndpointHour
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.project import Project
from app.engine.repositories.db import get_sync_session

logger = logging.getLogger(__name__)

KEPT = timedelta(days=90)
_EVERY = 5.0  # seconds
# Times are counted in steps of 10 %, which is enough to tell the usual and the slowest.
_STEP = math.log(1.1)
_MOST_CLASSES = 100
OTHERS = "Other answers"


@dataclass
class Counts:
    """What can be added up, of any number of requests."""

    requests: int = 0
    rows: int = 0
    errors: Counter = field(default_factory=Counter)  # kind -> requests
    times: Counter = field(default_factory=Counter)  # step -> requests that were answered
    classes: Counter = field(default_factory=Counter)  # as the user calls them -> rows
    sure: list = field(default_factory=lambda: [0, 0.0])  # rows with a probability, their sum
    numbers: list = field(default_factory=lambda: [0, 0.0, None, None])  # rows, sum, least, most

    def add(self, other: "Counts") -> None:
        self.requests += other.requests
        self.rows += other.rows
        self.errors += other.errors
        self.times += other.times
        for name, count in other.classes.items():
            full = len(self.classes) >= _MOST_CLASSES and name not in self.classes
            self.classes[OTHERS if full else name] += count
        self.sure = [a + b for a, b in zip(self.sure, other.sure, strict=True)]
        count, total, least, most = other.numbers
        if count:
            mine = self.numbers
            self.numbers = [
                mine[0] + count,
                mine[1] + total,
                least if mine[2] is None else min(mine[2], least),
                most if mine[3] is None else max(mine[3], most),
            ]

    def time_of(self, part: float) -> float | None:
        """The milliseconds in which this part of the requests was answered."""
        wanted, seen = part * self.times.total(), 0
        for step, count in sorted(self.times.items(), key=lambda t: int(t[0])):
            seen += count
            if seen >= wanted:
                return math.exp((int(step) + 0.5) * _STEP)
        return None

    def as_json(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def of(cls, kept: dict) -> "Counts":
        counters = {k: Counter(kept.get(k) or {}) for k in ("errors", "times", "classes")}
        return cls(**{**kept, **counters})

    def shown(self) -> dict:
        count, total, least, most = self.numbers
        return {
            "requests": self.requests,
            "rows": self.rows,
            "errors": dict(self.errors),
            "failed": self.errors.total(),
            "usual_ms": self.time_of(0.5),
            "slow_ms": self.time_of(0.95),
            "classes": dict(self.classes),
            "sure": self.sure[1] / self.sure[0] if self.sure[0] else None,
            "mean": total / count if count else None,
            "least": least,
            "most": most,
        }


def _answered(predictions: list[dict], seconds: float) -> Counts:
    classes, numbers, sure = Counter(), [], []
    for p in predictions:
        value = p.get("value")
        # A class is text or a whole number, also if it was kept as 1.0 (``answer._plain``).
        if isinstance(value, str | int):
            classes[str(p.get("name") or value)[:100]] += 1
        elif isinstance(value, float):
            numbers.append(value)
        if known := [c for c in (p.get("probabilities") or {}).values() if c is not None]:
            sure.append(max(known))
    made = Counts(requests=1, rows=len(predictions), sure=[len(sure), sum(sure)])
    made.times[str(math.floor(math.log(max(seconds * 1000, 0.1)) / _STEP))] = 1
    if numbers:
        made.numbers = [len(numbers), sum(numbers), min(numbers), max(numbers)]
    made.add(Counts(classes=classes))
    return made


def _this_hour() -> datetime:
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


class Monitor:
    def __init__(self):
        self._lock = threading.Lock()
        self._writing = threading.Lock()  # one at a time, as each reads and then writes
        self._new: dict[tuple[str, datetime, int], Counts] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tidied: datetime | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="aino-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(10)
            self._thread = None
        self._try_write()

    def answered(self, flow_id: str, answer: dict, seconds: float) -> None:
        self._count(flow_id, answer["version"], _answered(answer["predictions"], seconds))

    def failed(self, flow_id: str, kind: str) -> None:
        self._count(flow_id, 0, Counts(requests=1, errors=Counter({kind: 1})))

    def _count(self, flow_id: str, version: int, counts: Counts) -> None:
        with self._lock:
            self._new.setdefault((flow_id, _this_hour(), version), Counts()).add(counts)

    def _run(self) -> None:
        while not self._stop.wait(_EVERY):
            self._try_write()

    def _try_write(self) -> None:
        try:
            self.write()
        except Exception:  # tried again with the next ones
            logger.warning("Could not keep the numbers of the endpoints", exc_info=True)

    def write(self) -> None:
        with self._writing:
            with self._lock:
                new, self._new = self._new, {}
            try:
                self._write(new)
            except BaseException:
                with self._lock:
                    for key, counts in new.items():
                        self._new.setdefault(key, Counts()).add(counts)
                raise

    def _write(self, new: dict) -> None:
        hour = _this_hour()
        if not new and self._tidied == hour:
            return
        with get_sync_session() as session:
            flows = {flow_id for flow_id, _, _ in new}
            there = {i for (i,) in session.query(Project.id).filter(Project.id.in_(flows))}
            for (flow_id, at, version), counts in new.items():
                if flow_id not in there:  # deleted since
                    continue
                row = (
                    session.query(EndpointHour)
                    .filter_by(project_id=flow_id, hour=at, version=version)
                    .first()
                )
                if row is None:
                    row = EndpointHour(project_id=flow_id, hour=at, version=version)
                    session.add(row)
                    total = counts
                else:
                    total = Counts.of(row.counts)
                    total.add(counts)
                row.counts = total.as_json()
            if self._tidied != hour:
                session.query(EndpointHour).filter(EndpointHour.hour < hour - KEPT).delete()
            session.commit()
        self._tidied = hour


monitor = Monitor()

# The period in hours -> the hours that one bar stands for.
PERIODS = {24: 1, 7 * 24: 6, 30 * 24: 24}


def _bar_of(hour: datetime, step: int) -> datetime:
    """When its bar starts, by the clock of this computer: a day is the user's day."""
    here = hour.astimezone()
    return here.replace(hour=here.hour // step * step, minute=0)


def _trained(session, flow_id: str, versions: dict[int, Counts]) -> dict | None:
    """What the answers would be if they were like those in the training, to compare them with.

    Each version counts as much as it answered. None if the training of one of them is not known.
    """
    from .versions import answers_learned  # it loads scikit-learn, which starting does not wait for

    classes, mean = Counter(), 0.0
    with_classes = sum(c.classes.total() for c in versions.values())
    with_numbers = sum(c.numbers[0] for c in versions.values())
    if not with_classes and not with_numbers:
        return None
    query = session.query(InferenceVersion.number, InferenceVersion.nodes)
    nodes = dict(query.filter_by(project_id=flow_id).all())
    for number, counts in versions.items():
        known = answers_learned(nodes[number]) if number in nodes else None
        if rows := counts.classes.total():
            if not known or not known["classes"]:
                return None
            learned = sum(known["classes"].values())
            for name, n in known["classes"].items():
                classes[name] += n / learned * rows / with_classes
        if rows := counts.numbers[0]:
            if not known or known["mean"] is None:
                return None
            mean += known["mean"] * rows / with_numbers
    return {"classes": dict(classes), "mean": mean if with_numbers else None}


def shown(flow_id: str, period: int) -> dict:
    """The numbers of the last ``period`` hours: all, for each version, and over time."""
    monitor.write()
    step, now = PERIODS[period], _this_hour()
    first = now - timedelta(hours=period - 1)
    # From the start of a bar, or the first one would look like a quiet one.
    while _bar_of(first - timedelta(hours=1), step) == _bar_of(first, step):
        first -= timedelta(hours=1)
    bars: dict[datetime, tuple[Counts, set[int]]] = {}
    at = first
    while at <= now:
        bars.setdefault(_bar_of(at, step), (Counts(), set()))
        at += timedelta(hours=1)
    total, versions = Counts(), {}
    with get_sync_session() as session:
        rows = session.query(EndpointHour).filter(
            EndpointHour.project_id == flow_id, EndpointHour.hour >= first
        )
        for row in rows.order_by(EndpointHour.hour):
            counts = Counts.of(row.counts)
            total.add(counts)
            bar = bars.get(_bar_of(row.hour, step))
            if bar:
                bar[0].add(counts)
            if row.version:
                versions.setdefault(row.version, Counts()).add(counts)
                if bar:
                    bar[1].add(row.version)
        trained = _trained(session, flow_id, versions)
    return {
        "step": step,
        "total": total.shown(),
        "trained": trained,
        "versions": [{"number": n, **versions[n].shown()} for n in sorted(versions, reverse=True)],
        "bars": [
            {"start": start, "versions": sorted(used), **counts.shown()}
            for start, (counts, used) in bars.items()
        ],
    }
