"""Look up the pinned lap and build an exact two-lap comparison."""


def track_key(track):
    return " ".join(track.split()).casefold()


def reference_comparison(db, session, pinned):
    from .analysis import compare, load_trace

    reference = db.session(pinned["sid"])
    if reference is None:
        raise ValueError("Закреплённая запись больше недоступна.")
    baseline = load_trace(db, reference, pinned)
    laps = [lap for lap in db.laps(session["id"]) if lap["full"] and lap["id"] != baseline.lid]
    if not laps:
        raise ValueError("Для сравнения нужен другой полностью записанный круг.")
    best = min(laps, key=lambda lap: lap["ms"])
    return compare([baseline, load_trace(db, session, best)], reference=baseline.lid)
