"""Personal records and comparisons to the currently pinned lap."""

from dataclasses import dataclass

from .analysis import align, load_trace
from .references import track_key


@dataclass(frozen=True)
class Training:
    number: int
    sid: int
    started: float
    best_ms: int
    record_ms: int
    delta_ms: int | None = None
    reason: str = ""


@dataclass(frozen=True)
class Progress:
    trainings: tuple[Training, ...]
    reference_ms: int | None
    reference_caption: str
    error: str = ""


def group_key(session):
    name = track_key(session["track"])
    return session["car"], name or "", None if name else session["id"]


def load_progress(db, session_ids, pinned, cancelled):
    sessions = [db.session(sid) for sid in session_ids]
    sessions = [s for s in sessions if s and s["mode"] == "live" and s["closed"] and s["best"]]
    sessions.sort(key=lambda s: (s["started"], s["id"]))
    reference = None
    caption = ""
    error = ""
    if pinned:
        source = db.session(pinned["sid"])
        if source:
            caption = f"Заезд №{source['id']} · круг {pinned['number']}"
            try:
                reference = load_trace(db, source, pinned)
            except ValueError as exc:
                error = str(exc)
        else:
            error = "Закреплённая запись больше недоступна."

    trainings = []
    record = None
    for number, session in enumerate(sessions, 1):
        if cancelled.is_set():
            break
        best_ms = session["best"]
        record = best_ms if record is None else min(best_ms, record)
        delta_ms, reason = None, ""
        if reference is not None:
            fastest = min(
                (lap for lap in db.laps(session["id"]) if lap["full"]),
                key=lambda lap: (lap["ms"], lap["id"]),
                default=None,
            )
            if fastest:
                try:
                    if fastest["id"] != reference.lid:
                        align(reference, load_trace(db, session, fastest))
                    delta_ms = fastest["ms"] - pinned["ms"]
                except ValueError as exc:
                    reason = str(exc)
        trainings.append(
            Training(number, session["id"], session["started"], best_ms, record, delta_ms, reason)
        )
    return Progress(tuple(trainings), pinned["ms"] if pinned else None, caption, error)
