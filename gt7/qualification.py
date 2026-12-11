"""The weekly result is one time per event, even when the driver changes cars."""

from dataclasses import dataclass
from datetime import date, timedelta


def current_week():
    today = date.today()
    return today - timedelta(days=today.weekday())


def race_detected(frame):
    # A positive race distance by itself is not enough; require a field and position.
    return (
        frame.active and frame.total_laps > 0 and frame.race_position > 0 and frame.race_size >= 2
    )


@dataclass(frozen=True)
class WeeklyResult:
    ms: int | None
    recorded: bool


def weekly_result(db, event):
    if event is None:
        return WeeklyResult(None, False)
    recorded = db.qualifying_record(event["id"])
    manual = event["manual_ms"]
    if recorded is not None and (manual is None or recorded <= manual):
        return WeeklyResult(recorded, True)
    return WeeklyResult(manual, False)


class QualificationCandidate:
    """GT7's best time must acknowledge the completed lap in its own finish window."""

    def __init__(self):
        self.pending = None

    def completed(self, sid, lid, frame):
        self.pending = (sid, lid, frame.lap, frame.last_ms, frame.t)

    def acknowledge(self, sid, frame):
        if self.pending is None:
            return None
        source, lid, next_lap, ms, t = self.pending
        if sid != source or frame.lap != next_lap or frame.t - t > 2:
            self.pending = None
        elif frame.active and frame.best_ms == frame.last_ms == ms > 0:
            self.pending = None
            return lid
        return None
