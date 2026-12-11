"""SQLite archive. Each writer/reader owns its connection on its own thread."""

import base64
import csv
import json
import math
import os
import sqlite3
import struct
import tempfile
import zlib
from contextlib import closing, nullcontext
from dataclasses import fields
from datetime import date
from pathlib import Path

import numpy as np

from .protocol import Frame, parse
from .references import track_key

SCHEMA = """
CREATE TABLE sessions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, started REAL NOT NULL, mode TEXT NOT NULL,
 track TEXT NOT NULL, car INTEGER NOT NULL, duration REAL DEFAULT 0,
 closed INTEGER DEFAULT 0, reason TEXT DEFAULT '', report TEXT DEFAULT ''
);
CREATE TABLE laps (
 id INTEGER PRIMARY KEY, sid INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
 number INTEGER NOT NULL, t0 REAL NOT NULL, t1 REAL NOT NULL, ms INTEGER,
 full INTEGER DEFAULT 0, fuel REAL, note TEXT DEFAULT 'Идёт запись'
);
CREATE INDEX session_laps ON laps(sid, number);
CREATE TABLE blocks (
 id INTEGER PRIMARY KEY, sid INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
 lid INTEGER NOT NULL REFERENCES laps ON DELETE CASCADE,
 first REAL NOT NULL, last REAL NOT NULL, count INTEGER NOT NULL,
 width INTEGER NOT NULL, data BLOB NOT NULL
);
CREATE INDEX timeline ON blocks(sid, last);
CREATE INDEX lap_blocks ON blocks(lid);
CREATE TABLE notes (
 id INTEGER PRIMARY KEY, sid INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE,
 t REAL NOT NULL, category TEXT NOT NULL, text TEXT NOT NULL
);
PRAGMA user_version=1;
"""

PIN_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS pinned_laps (
    car INTEGER NOT NULL,
    track TEXT NOT NULL,
    lid INTEGER NOT NULL UNIQUE REFERENCES laps(id) ON DELETE CASCADE,
    PRIMARY KEY (car, track)
);
PRAGMA user_version=2;
COMMIT;
"""


QUALIFYING_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS qualifying_events (
    id INTEGER PRIMARY KEY,
    week TEXT NOT NULL,
    slot TEXT NOT NULL CHECK(slot IN ('A','B','C')),
    track TEXT NOT NULL,
    manual_ms INTEGER,
    UNIQUE(week, slot)
);
CREATE TABLE IF NOT EXISTS qualifying_sessions (
    sid INTEGER PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES qualifying_events(id)
);
CREATE INDEX IF NOT EXISTS qualifying_by_event ON qualifying_sessions(event_id);
CREATE TABLE IF NOT EXISTS qualifying_laps (
    lid INTEGER PRIMARY KEY REFERENCES laps(id) ON DELETE CASCADE
);
PRAGMA user_version=3;
COMMIT;
"""


QUALIFYING_RECORD_SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS qualifying_records (
    event_id INTEGER PRIMARY KEY REFERENCES qualifying_events(id) ON DELETE CASCADE,
    ms INTEGER NOT NULL CHECK(ms > 0)
);
INSERT OR IGNORE INTO qualifying_records(event_id,ms)
SELECT qs.event_id, MIN(l.ms)
FROM qualifying_laps q JOIN laps l ON l.id=q.lid
JOIN qualifying_sessions qs ON l.sid=qs.sid
WHERE l.full=1 AND l.ms>0
GROUP BY qs.event_id;
PRAGMA user_version=4;
COMMIT;
"""


SUMMARY = """
 SELECT s.*, COUNT(CASE WHEN l.full=1 THEN 1 END) AS laps,
 MIN(CASE WHEN l.full=1 THEN l.ms END) AS best,
 AVG(CASE WHEN l.full=1 THEN l.ms END) AS average,
 AVG(CASE WHEN l.full=1 THEN l.fuel END) AS burn
 FROM sessions s LEFT JOIN laps l ON l.sid=s.id
"""


class Archive:
    def __init__(self, folder):
        self._batch = False
        self.path = Path(folder) / "telemetry.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self.db.executescript(SCHEMA)
            version = 1
        if version == 1:
            self.db.executescript(PIN_SCHEMA)
            version = 2
        if version == 2:
            self.db.executescript(QUALIFYING_SCHEMA)
            version = 3
        if version == 3:
            self.db.executescript(QUALIFYING_RECORD_SCHEMA)
        elif version != 4:
            self.db.close()
            raise ValueError("Эта база создана другой версией приложения")

    def close(self):
        self.db.close()

    def recover(self):
        with self.db:
            self.db.execute("""UPDATE laps SET note='Запись прервана', t1=COALESCE(
                (SELECT MAX(last) FROM blocks WHERE lid=laps.id),t0)
                WHERE note='Идёт запись' AND sid IN (SELECT id FROM sessions WHERE closed=0)""")
            self.db.execute("""UPDATE sessions SET closed=1, reason='Восстановлено после прерывания',
                duration=COALESCE((SELECT MAX(last) FROM blocks WHERE sid=sessions.id),0)
                WHERE closed=0""")

    def begin(self, mode, track, car, wall, *, event_id=None):
        with nullcontext() if self._batch else self.db:
            sid = self.db.execute(
                "INSERT INTO sessions(started,mode,track,car) VALUES(?,?,?,?)",
                (wall, mode, track, car),
            ).lastrowid
            if event_id is not None:
                self.db.execute(
                    "INSERT INTO qualifying_sessions(sid,event_id) VALUES (?,?)", (sid, event_id)
                )
            return sid

    def qualifying_event(self, week, slot):
        return self.db.execute(
            "SELECT * FROM qualifying_events WHERE week=? AND slot=?", (week, slot)
        ).fetchone()

    def open_qualifying_event(self, week, slot, track):
        date.fromisoformat(week)
        if slot not in ("A", "B", "C") or not track.strip():
            raise ValueError("Выберите гонку A, B или C и укажите трассу.")
        track = track.strip()[:100]
        with self.db:
            self.db.execute(
                """INSERT INTO qualifying_events(week,slot,track) VALUES(?,?,?)
                   ON CONFLICT(week,slot) DO NOTHING""",
                (week, slot, track),
            )
            event = self.qualifying_event(week, slot)
            if track_key(event["track"]) != track_key(track):
                raise ValueError(
                    f"На эту неделю за гонкой {slot} закреплена трасса «{event['track']}». "
                    "Проверьте дату начала или букву гонки."
                )
        return event

    def qualifying_event_for_session(self, sid):
        return self.db.execute(
            """SELECT e.* FROM qualifying_events e JOIN qualifying_sessions qs ON qs.event_id=e.id
               WHERE qs.sid=?""",
            (sid,),
        ).fetchone()

    def rename_qualifying_track(self, event_id, track):
        track = track.strip()[:100]
        if not track:
            raise ValueError("Укажите трассу и её конфигурацию.")
        with self.db:
            updated = self.db.execute(
                """UPDATE qualifying_events SET track=? WHERE id=? AND NOT EXISTS (
                       SELECT 1 FROM qualifying_sessions qs JOIN sessions s ON s.id=qs.sid
                       WHERE qs.event_id=? AND s.closed=0)""",
                (track, event_id, event_id),
            )
            if not updated.rowcount:
                raise ValueError("Остановите запись квалификации перед изменением трассы.")
            self.db.execute(
                """DELETE FROM pinned_laps WHERE track<>? AND lid IN (
                       SELECT l.id FROM laps l JOIN qualifying_sessions qs ON l.sid=qs.sid
                       WHERE qs.event_id=?)""",
                (track_key(track), event_id),
            )
            self.db.execute(
                "UPDATE sessions SET track=? WHERE id IN "
                "(SELECT sid FROM qualifying_sessions WHERE event_id=?)",
                (track, event_id),
            )

    def set_qualifying_time(self, event_id, ms):
        if ms is not None and not 10000 <= ms <= 30 * 60 * 1000:
            raise ValueError("Время должно быть от 0:10.000 до 30:00.000.")
        with self.db:
            self.db.execute("UPDATE qualifying_events SET manual_ms=? WHERE id=?", (ms, event_id))

    def confirm_qualifying_lap(self, sid, lid):
        with self.db:
            self.db.execute(
                """INSERT OR IGNORE INTO qualifying_laps(lid)
                   SELECT l.id FROM laps l JOIN qualifying_sessions qs ON l.sid=qs.sid
                   WHERE l.id=? AND l.sid=? AND l.full=1 AND l.ms>0""",
                (lid, sid),
            )
            self.db.execute(
                """INSERT INTO qualifying_records(event_id,ms)
                   SELECT qs.event_id, l.ms FROM qualifying_laps q JOIN laps l ON q.lid=l.id
                   JOIN qualifying_sessions qs ON l.sid=qs.sid WHERE l.id=? AND l.sid=?
                   ON CONFLICT(event_id) DO UPDATE SET ms=MIN(qualifying_records.ms,excluded.ms)""",
                (lid, sid),
            )

    def qualifying_record(self, event_id):
        result = self.db.execute(
            "SELECT ms FROM qualifying_records WHERE event_id=?", (event_id,)
        ).fetchone()
        return result["ms"] if result else None

    def best_qualifying_lap(self, event_id, car=None):
        return self.db.execute(
            """SELECT l.*, s.car FROM qualifying_laps q JOIN laps l ON l.id=q.lid
               JOIN sessions s ON s.id=l.sid JOIN qualifying_sessions qs ON qs.sid=l.sid
               WHERE qs.event_id=? AND (? IS NULL OR s.car=?)
               ORDER BY l.ms, l.id LIMIT 1""",
            (event_id, car, car),
        ).fetchone()

    def qualifying_runs(self, event_id):
        return self.db.execute(
            """SELECT s.id, s.started, s.car, COUNT(CASE WHEN l.full=1 THEN 1 END) AS laps,
                      MIN(CASE WHEN q.lid IS NOT NULL THEN l.ms END) AS best
               FROM qualifying_sessions qs JOIN sessions s ON s.id=qs.sid
               LEFT JOIN laps l ON l.sid=s.id LEFT JOIN qualifying_laps q ON q.lid=l.id
               WHERE qs.event_id=? GROUP BY s.id ORDER BY s.id DESC""",
            (event_id,),
        ).fetchall()

    def start_lap(self, sid, number, t):
        with nullcontext() if self._batch else self.db:
            return self.db.execute(
                "INSERT INTO laps(sid,number,t0,t1) VALUES(?,?,?,?)", (sid, number, t, t)
            ).lastrowid

    def append(self, sid, lid, frames):
        if not frames:
            return
        width = 8 + len(frames[0].raw)
        raw = b"".join(struct.pack("<d", f.t) + f.raw for f in frames)
        # Byte shuffle puts neighbouring samples of each channel together for deflate.
        packed = zlib.compress(
            np.frombuffer(raw, np.uint8).reshape(len(frames), width).T.tobytes(), 3
        )
        with nullcontext() if self._batch else self.db:
            self.db.execute(
                "INSERT INTO blocks(sid,lid,first,last,count,width,data) VALUES(?,?,?,?,?,?,?)",
                (sid, lid, frames[0].t, frames[-1].t, len(frames), width, packed),
            )
            self.db.execute("UPDATE sessions SET duration=? WHERE id=?", (frames[-1].t, sid))

    def end_lap(self, lid, t, ms, full, fuel, note):
        with nullcontext() if self._batch else self.db:
            self.db.execute(
                "UPDATE laps SET t1=?,ms=?,full=?,fuel=?,note=? WHERE id=?",
                (t, ms, int(full), fuel, note, lid),
            )

    def end(self, sid, duration, reason):
        with nullcontext() if self._batch else self.db:
            self.db.execute(
                "UPDATE sessions SET closed=1,duration=?,reason=? WHERE id=?",
                (duration, reason, sid),
            )

    def set_report(self, sid, report):
        with self.db:
            self.db.execute("UPDATE sessions SET report=? WHERE id=?", (report, sid))

    def note(self, sid, t, category, msg):
        with self.db:
            self.db.execute(
                "INSERT INTO notes(sid,t,category,text) VALUES(?,?,?,?)", (sid, t, category, msg)
            )

    def notes(self, sid, limit=150):
        return self.db.execute(
            "SELECT * FROM notes WHERE sid=? ORDER BY id DESC LIMIT ?", (sid, limit)
        ).fetchall()

    def sessions(self):
        return self.db.execute(SUMMARY + " GROUP BY s.id ORDER BY s.id DESC").fetchall()

    def session(self, sid):
        return self.db.execute(SUMMARY + " WHERE s.id=? GROUP BY s.id", (sid,)).fetchone()

    def laps(self, sid):
        return self.db.execute("SELECT * FROM laps WHERE sid=? ORDER BY id", (sid,)).fetchall()

    def pinned_lap(self, car, track):
        return self.db.execute(
            """SELECT laps.* FROM pinned_laps
               JOIN laps ON pinned_laps.lid=laps.id
               WHERE pinned_laps.car=? AND pinned_laps.track=?""",
            (car, track_key(track)),
        ).fetchone()

    def pin_lap(self, sid, lid):
        from .analysis import load_trace

        session = self.session(sid)
        lap = next((row for row in self.laps(sid) if row["id"] == lid and row["full"]), None)
        if (
            not session
            or not session["closed"]
            or session["mode"] not in ("live", "qualifying", "reference")
            or lap is None
        ):
            raise ValueError("Закрепить можно только полный круг завершённого заезда.")
        track = track_key(session["track"])
        if not track:
            raise ValueError("Сначала укажите название трассы у заезда.")
        load_trace(self, session, lap)
        with self.db:
            saved = self.db.execute(
                """INSERT INTO pinned_laps (car, track, lid)
                   SELECT s.car, ?, l.id FROM sessions s JOIN laps l ON s.id=l.sid
                   WHERE s.id=? AND s.closed=1 AND s.track=? AND l.id=? AND l.full=1
                   ON CONFLICT(car, track) DO UPDATE SET lid=excluded.lid""",
                (track, sid, session["track"], lid),
            ).rowcount
            if not saved:
                raise ValueError("Заезд изменился во время закрепления. Выберите круг снова.")

    def unpin_lap(self, sid):
        with self.db:
            return (
                self.db.execute(
                    "DELETE FROM pinned_laps WHERE lid IN (SELECT id FROM laps WHERE sid=?)", (sid,)
                ).rowcount
                > 0
            )

    def frames(self, *, sid=None, lid=None, after=0.0, until=None):
        if (lid is None) == (sid is None):
            raise ValueError("Укажите одну сессию или один круг")
        key, value = ("lid", lid) if lid is not None else ("sid", sid)
        query = f"SELECT * FROM blocks WHERE {key}=? AND last>=?"
        args = [value, after]
        if until is not None:
            query += " AND first<=?"
            args.append(until)
        with closing(self.db.execute(query + " ORDER BY id", args)) as rows:
            for row in rows:
                block = np.frombuffer(zlib.decompress(row["data"]), np.uint8)
                block = block.reshape(row["width"], row["count"]).T.copy()
                for record in block:
                    raw = record.tobytes()
                    (t,) = struct.unpack_from("<d", raw)
                    if t >= after and (until is None or t <= until):
                        yield parse(raw[8:], t)

    def delete(self, sid):
        with self.db:
            cur = self.db.execute("DELETE FROM sessions WHERE closed=1 AND id=?", (sid,))
            if cur.rowcount != 1:
                raise ValueError("Сначала завершите запись сессии")

    def rename_track(self, sid, name):
        if self.qualifying_event_for_session(sid):
            raise ValueError(
                "Трасса квалификации задана событием. Измените выбор недели или гонки."
            )
        with self.db:
            self.db.execute(
                "DELETE FROM pinned_laps WHERE track<>? AND lid IN (SELECT id FROM laps WHERE sid=?)",
                (track_key(name), sid),
            )
            self.db.execute("UPDATE sessions SET track=? WHERE id=?", (name.strip(), sid))

    def backup(self, dest):
        path = Path(dest)
        if path.resolve() == self.path.resolve():
            raise ValueError("Выберите другой файл для копии")
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            name = tmp.name
        try:
            with closing(sqlite3.connect(name)) as out:
                self.db.backup(out, pages=256)
                if out.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Проверка резервной копии не пройдена")
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    def export(self, sid, path):
        session = self.session(sid)
        if not session:
            raise ValueError("Сессия не найдена")
        event = self.qualifying_event_for_session(sid)
        names = [f.name for f in fields(Frame) if f.name != "raw"]
        path = Path(path)
        if path.resolve() == self.path.resolve():
            raise ValueError("Выберите отдельный файл для экспорта")
        output = tempfile.NamedTemporaryFile(
            "w",
            dir=path.parent,
            delete=False,
            newline="",
            encoding="utf-8-sig" if path.suffix.lower() == ".csv" else "utf-8",
        )
        try:
            with output:
                if path.suffix.lower() == ".csv":
                    writer = csv.writer(output)
                    corners = ("fl", "fr", "rl", "rr")
                    scales = {"tyres": "temp_c", "wheels": "omega_rad_s", "suspension": "susp_mm"}
                    headers = []
                    for name in names:
                        headers.extend(
                            [f"{scales[name]}_{corner}" for corner in corners]
                            if name in scales
                            else [name]
                        )
                    header = ["session", "mode", "track"]
                    prefix = [sid, session["mode"], session["track"]]
                    if event:
                        header.extend(("qualifying_week", "qualifying_slot"))
                        prefix.extend((event["week"], event["slot"]))
                    writer.writerow([*header, *headers, "format"])
                    for f in self.frames(sid=sid):
                        row = prefix.copy()
                        for name in names:
                            value = getattr(f, name)
                            row.extend(value if name in scales else [value])
                        writer.writerow([*row, f.fmt])
                else:
                    meta = {
                        "version": 1,
                        "session": dict(session),
                        "laps": [dict(l) for l in self.laps(sid)],
                        "notes": [dict(n) for n in self.notes(sid, -1)],
                    }
                    if event:
                        meta["qualification"] = {"week": event["week"], "slot": event["slot"]}
                    output.write(json.dumps(meta, ensure_ascii=False)[:-1] + ', "frames":[')
                    for i, f in enumerate(self.frames(sid=sid)):
                        record = {k: getattr(f, k) for k in names}
                        record["packet_base64"] = base64.b64encode(f.raw).decode("ascii")
                        output.write(("," if i else "") + json.dumps(record, ensure_ascii=False))
                    output.write("]}")
            os.replace(output.name, path)
        finally:
            Path(output.name).unlink(missing_ok=True)

    def import_reference(self, path, driver=""):
        """Reconstruct a single recorded session from a GT7 Race Engineer JSON export."""
        from .analysis import load_trace
        from .leaderboard import REPLAY_LAP_NOTE, FlyingLap
        from .recording import Recorder

        with Path(path).open("rb") as file:
            content = file.read(128 * 1024**2 + 1)
        if len(content) > 128 * 1024**2:
            raise ValueError("JSON больше 128 МБ. Экспортируйте более короткий заезд.")
        try:
            data = json.loads(content)
            session, frames = data["session"], data["frames"]
            if data["version"] != 1 or session["mode"] not in ("live", "qualifying", "reference"):
                raise ValueError
            track, started = session["track"], session["started"]
            if (
                not isinstance(track, str)
                or type(started) not in (float, int)
                or not 0 <= started < 4102444800
                or not isinstance(frames, list)
                or not frames
            ):
                raise ValueError
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ValueError("Нужен JSON с реальной телеметрией из GT7 Race Engineer.") from None
        exported_laps = data.get("laps")
        replay_result = None
        if (
            session["mode"] == "reference"
            and isinstance(exported_laps, list)
            and len(exported_laps) == 1
        ):
            lap = exported_laps[0]
            if isinstance(lap, dict) and lap.get("note") == REPLAY_LAP_NOTE:
                replay_result = lap.get("ms")
                if type(replay_result) is not int or not 10000 <= replay_result <= 30 * 60 * 1000:
                    raise ValueError("Некорректное время круга из повтора.")
        del content

        def decoded_frames():
            previous = -1.0
            for index, record in enumerate(frames, 1):
                try:
                    t = record["t"]
                    packet = record["packet_base64"]
                    if (
                        type(t) not in (float, int)
                        or not math.isfinite(t)
                        or not 0 <= t <= 604800
                        or t < previous
                        or not isinstance(packet, str)
                        or len(packet) > 492
                    ):
                        raise ValueError
                    f = parse(base64.b64decode(packet, validate=True), float(t))
                    if f.car <= 0:
                        raise ValueError
                except (ValueError, KeyError, TypeError, OverflowError):
                    raise ValueError(f"Некорректный кадр телеметрии №{index}.") from None
                previous = t
                yield f

        if replay_result is not None:
            replay = FlyingLap(replay_result)
            for f in decoded_frames():
                replay.feed(f)
            return replay.save(self, track[:100], driver, started=started)

        reason = "Импортированный эталон"
        if driver.strip():
            reason += " · " + driver.strip()[:80]
        recorder = Recorder(self, "reference", track[:100])
        self._batch = True
        try:
            with self.db:
                for f in decoded_frames():
                    recorder.feed(f)
                    if recorder.last_sid is not None:
                        raise ValueError("Файл должен содержать один непрерывный заезд.")
                recorder.finish(reason)
                sid = recorder.last_sid
                laps = [lap for lap in self.laps(sid) if lap["full"]]
                if not laps:
                    raise ValueError("В записи нет полного круга от старта до финиша.")
                self.db.execute("UPDATE sessions SET started=? WHERE id=?", (started, sid))
                load_trace(self, self.session(sid), min(laps, key=lambda lap: lap["ms"]))
            return sid
        finally:
            self._batch = False

    def save_leaderboard_lap(self, track, driver, result_ms, frames, *, started=None):
        from time import time

        from .analysis import load_trace
        from .leaderboard import REPLAY_LAP_NOTE

        reason = "Повтор из рейтинга GT7"
        if driver.strip():
            reason += " · " + driver.strip()[:80]
        self._batch = True
        try:
            with self.db:
                first, last = frames[0], frames[-1]
                sid = self.begin(
                    "reference", track, first.car, time() if started is None else started
                )
                lid = self.start_lap(sid, first.lap, first.t)
                for offset in range(0, len(frames), 90):
                    self.append(sid, lid, frames[offset : offset + 90])
                self.end_lap(lid, last.t, result_ms, True, None, REPLAY_LAP_NOTE)
                self.end(sid, last.t, reason)
                load_trace(self, self.session(sid), self.laps(sid)[0])
            return sid
        finally:
            self._batch = False
