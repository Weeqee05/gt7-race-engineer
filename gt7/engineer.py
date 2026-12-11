import statistics
from collections import Counter

from .analysis import compare, laptime, load_trace


class Engineer:
    """Analyse the newest lap against the previous fastest, keeping one reference in memory."""

    def __init__(self, db, emit, *, manage_consumables=True):
        self.db = db
        self.emit = emit
        self.manage_consumables = manage_consumables
        self.ref = None
        self.last_advice = []
        self.comparisons = 0
        self.losses = Counter()
        self.threshold = 0
        self.last_heat = -1000
        self.burn = None
        self.pace = None
        self.pit_warning_lap = None

    def say(self, sid, t, category, msg):
        self.db.note(sid, t, category, msg)
        self.emit(category, msg)

    def observe(self, sid, f):
        if not self.manage_consumables:
            return
        if (
            self.threshold
            and f.active
            and max(f.tyres) >= self.threshold
            and f.t - self.last_heat >= 60
        ):
            self.last_heat = f.t
            self.say(
                sid,
                f.t,
                "tyres",
                f"Температура шины {max(f.tyres):.0f} градусов. Ваш порог {self.threshold:.0f}.",
            )
        if self.burn and f.active and f.tank > 0 and self.pit_warning_lap != f.lap:
            reach = f.fuel / self.burn
            progress = min(1.0, (f.clock_ms or 0) / 1000 / self.pace) if self.pace else 0
            remaining = f.total_laps - f.lap + 1 - progress if f.total_laps > 0 else float("inf")
            if reach < min(1.35, remaining):
                self.pit_warning_lap = f.lap
                self.say(
                    sid,
                    f.t,
                    "pit",
                    f"До финиша топлива может не хватить. Запас {reach:.1f} круга. Планируйте пит-стоп.",
                )

    def complete_lap(self, sid, lid, f):
        session = self.db.session(sid)
        rows = self.db.laps(sid)
        lap = next(r for r in reversed(rows) if r["id"] == lid)
        rows = [r for r in rows if r["full"]]
        ms = lap["ms"]
        result = f"Круг {lap['number']}. Время {laptime(ms)}."
        previous = [r["ms"] for r in rows if r["id"] != lid]
        if previous:
            change = (ms - min(previous)) / 1000
            result += (
                f" Новый лучший. Улучшение на {-change:.2f} с."
                if change < 0
                else f" Разница с лучшим {change:+.2f} с."
            )
        self.say(sid, f.t, "pace", result)
        burns = [r["fuel"] for r in rows if r["fuel"]]
        if self.manage_consumables and burns and f.tank > 0:
            self.burn = statistics.mean(burns)
            self.pace = statistics.mean(r["ms"] / 1000 for r in rows)
            left = f.fuel / self.burn
            text = f"В баке {f.fuel:.1f} л. При таком расходе осталось примерно {left:.1f} круга."
            self.say(sid, f.t, "fuel", text)
        if len(rows) >= 3:
            recent = [r["ms"] / 1000 for r in rows[-3:]]
            if max(recent) - min(recent) > 0.02 * statistics.mean(recent):
                self.say(
                    sid,
                    f.t,
                    "consistency",
                    f"Разброс трёх последних кругов {max(recent) - min(recent):.2f} с.",
                )
        try:
            lap_trace = load_trace(self.db, session, lap)
            if self.ref:
                comp = compare([self.ref, lap_trace])
                self.comparisons += 1
                gains = comp.splits[1] - comp.splits[0]
                self.losses.update({i: float(g) for i, g in enumerate(gains)})
                advice = comp.advice(1)
                subject = comp.laps[1].number
                self.last_advice = [f"Круг {subject}. {s}" for s in advice]
                for msg in self.last_advice:
                    self.db.note(sid, f.t, "corners", msg)
                actionable = next(
                    (msg for msg in advice if msg.startswith(("Торможение", "Открытие газа"))), None
                )
                location = next((msg for msg in advice if msg.startswith("Поворот")), advice[0])
                self.emit("corners", f"Круг {subject}. {location} {actionable or ''}".strip())
            if not self.ref or lap_trace.seconds < self.ref.seconds:
                self.ref = lap_trace
        except ValueError as exc:
            self.say(sid, f.t, "quality", str(exc))

    def finish(self, sid):
        laps = [r for r in self.db.laps(sid) if r["full"]]
        lines = []
        if not laps:
            lines.append(
                "Нет полностью записанных кругов для оценки. Начните запись до пересечения линии старта."
            )
        else:
            times = [l["ms"] / 1000 for l in laps]
            fastest = min(laps, key=lambda l: l["ms"])
            lines += [
                f"Полных кругов {len(laps)}. Лучший — круг {fastest['number']}, {laptime(fastest['ms'])}.",
                f"Средний темп {laptime(statistics.mean(times) * 1000)}.",
            ]
            if len(times) > 1:
                sd = statistics.pstdev(times)
                lines.append(
                    f"Стабильность темпа. Отклонение σ {sd:.2f} с ({100 * sd / statistics.mean(times):.2f} %), разброс {max(times) - min(times):.2f} с."
                )
            if self.comparisons:
                hi = max(self.losses, key=self.losses.get)
                lo = min(self.losses, key=self.losses.get)
                lines.append(
                    f"По сравнениям соседних попыток с лучшим на тот момент кругом наибольшая средняя потеря на участке {hi + 1} ({self.losses[hi] / self.comparisons:+.2f} с), наименьшая на участке {lo + 1} ({self.losses[lo] / self.comparisons:+.2f} с)."
                )
                lines.extend(self.last_advice)
            elif len(times) == 1:
                lines.append(
                    "Для оценки торможения, разгона и траектории нужен второй сопоставимый круг."
                )
            else:
                lines.append("Геометрия записей не позволила сопоставить участки.")
        self.db.set_report(sid, "\n\n".join(lines))
        self.ref = None
        self.last_advice = []
        self.comparisons = 0
        self.losses.clear()
        self.last_heat = -1000
        self.burn = self.pace = self.pit_warning_lap = None
