"""Load a compact summary of the last personal session and its comparison."""

from dataclasses import dataclass
from functools import cached_property

import numpy as np

from .analysis import Comparison, compare, load_trace
from .references import track_key


@dataclass
class Overview:
    path: object = None
    comparison: Comparison | None = None
    section: int | None = None
    loss: float = 0.0
    advice: str = ""
    has_pin: bool = False
    baseline_error: str = ""

    @cached_property
    def highlight(self):
        if self.section is None:
            return None
        ref = self.comparison.ref
        section = self.comparison.regions[self.section]
        distances = np.r_[
            section.start,
            ref.distance[(ref.distance > section.start) & (ref.distance < section.end)],
            section.end,
        ]
        return np.column_stack(
            [np.interp(distances, ref.distance, ref.xyz[:, axis]) for axis in (0, 2)]
        )


def compatible_reference(session, other):
    if session["car"] != other["car"] or not other["closed"] or not other["best"]:
        return False
    track = track_key(session["track"])
    ref_track = track_key(other["track"])
    return not track or not ref_track or track == ref_track


def load_overview(db, sid, references):
    session = db.session(sid)
    if not session:
        return Overview()
    laps = db.laps(sid)
    full = sorted((lap for lap in laps if lap["full"]), key=lambda lap: lap["ms"])
    if not full:
        return Overview(outline(db, laps))
    try:
        best = load_trace(db, session, full[0])
    except ValueError:
        return Overview(outline(db, full[:1]))
    comparison = None
    pinned = db.pinned_lap(session["car"], session["track"])
    if pinned:
        path = best.xyz[:, [0, 2]]
        if pinned["id"] == best.lid:
            return Overview(path, has_pin=True)
        try:
            baseline = load_trace(db, db.session(pinned["sid"]), pinned)
            comparison = compare([baseline, best], reference=baseline.lid)
        except ValueError as exc:
            return Overview(path, has_pin=True, baseline_error=f"Эталон недоступен. {exc}")
    # Without a pin, find the fastest compatible imported reference.
    for ref_id in () if pinned else references:
        reference = db.session(ref_id)
        if not reference or not compatible_reference(session, reference):
            continue
        candidates = sorted(
            (lap for lap in db.laps(ref_id) if lap["full"]), key=lambda lap: lap["ms"]
        )
        # Try the fastest valid lap of a session before comparing it with other sessions.
        for lap in candidates:
            try:
                trial = compare([best, load_trace(db, reference, lap)])
            except ValueError:
                continue
            if comparison is None or trial.ref.seconds < comparison.ref.seconds:
                comparison = trial
            break
    if comparison is None:
        for lap in reversed(laps):
            if lap["full"] and lap["id"] != best.lid:
                try:
                    comparison = compare([best, load_trace(db, session, lap)])
                    break
                except ValueError:
                    continue
    if comparison is None:
        return Overview(best.xyz[:, [0, 2]])

    ref = comparison.ref
    overview = Overview(ref.xyz[:, [0, 2]], comparison, has_pin=pinned is not None)
    delta = comparison.aligned[1]["delta"]
    losses = [
        float(np.diff(np.interp([zone.start, zone.end], ref.distance, delta))[0])
        for zone in comparison.regions
    ]
    worst = max(range(len(losses)), key=losses.__getitem__)
    if losses[worst] >= 0.05:
        overview.section = worst
        overview.loss = losses[worst]
        overview.advice = recommendation(comparison, worst)
    return overview


def outline(db, laps):
    if not laps:
        return []
    lap = max(laps, key=lambda row: row["t1"] - row["t0"])
    return [(f.x, f.z) for i, f in enumerate(db.frames(lid=lap["id"])) if i % 10 == 0 and f.active]


def recommendation(comparison, section):
    own = comparison.sector_metrics(1, section)
    ref = comparison.sector_metrics(0, section)
    for channel, title, action in (
        ("brake", "Торможение началось", "Сравните точку начала торможения."),
        ("gas", "Газ был открыт", "Сравните момент открытия газа."),
    ):
        a, b = own[channel], ref[channel]
        if a is not None and b is not None and 3 <= abs(a - b) <= 100:
            direction = "раньше" if a < b else "позже"
            return f"{title} на {abs(a - b):.0f} м {direction}. {action}"
    if ref["minimum"] - own["minimum"] >= 2:
        return (
            f"Минимальная скорость ниже на {ref['minimum'] - own['minimum']:.0f} км/ч. "
            "Сравните скорость и торможение на этом участке."
        )
    return "Сопоставьте графики скорости и педалей на этом участке."
