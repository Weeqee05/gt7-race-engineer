import math
import unittest
from contextlib import closing
from dataclasses import replace
from struct import pack_into
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gt7.demo import RATE, Demo
from gt7.protocol import parse
from gt7.qualification import QualificationCandidate, race_detected, weekly_result
from gt7.runtime import Runtime
from gt7.settings import DEFAULT
from gt7.storage import Archive
from tests.test_runtime import wait_for


def frames(source, car):
    for tick in range(0, math.ceil(source.duration * RATE) + 6, 6):
        sample = source.frame(tick)
        raw = bytearray(sample.raw)
        pack_into("<i", raw, 0x124, car)
        yield parse(bytes(raw), sample.t)


class QualificationTest(unittest.TestCase):
    def test_weekly_result_ignores_slower_or_unconfirmed_laps_and_other_events(self):
        with TemporaryDirectory() as folder, closing(Archive(folder)) as db:
            event = db.open_qualifying_event("2026-12-07", "B", "Север")
            race_a = db.open_qualifying_event("2026-12-07", "A", "Север")
            later = db.open_qualifying_event("2026-12-14", "B", "Север")
            with self.assertRaisesRegex(ValueError, "закреплена"):
                db.open_qualifying_event("2026-12-07", "B", "Юг")

            def lap(e, car, ms, confirmed=True):
                sid = db.begin("qualifying", e["track"], car, 1, event_id=e["id"])
                lid = db.start_lap(sid, 1, 0)
                db.end_lap(lid, 90, ms, True, None, "Полный круг")
                db.end(sid, 90, "Запись остановлена")
                if confirmed:
                    db.confirm_qualifying_lap(sid, lid)

            lap(event, 24, 90000)
            lap(event, 25, 89500)
            lap(event, 24, 91500)
            lap(event, 24, 88000, confirmed=False)
            lap(race_a, 24, 85000)
            self.assertEqual(db.best_qualifying_lap(event["id"], 24)["ms"], 90000)
            self.assertEqual(weekly_result(db, event).ms, 89500)
            self.assertEqual(weekly_result(db, later).ms, None)
            self.assertEqual(weekly_result(db, race_a).ms, 85000)
            db.set_qualifying_time(event["id"], 88000)
            updated = db.qualifying_event(event["week"], event["slot"])
            self.assertFalse(weekly_result(db, updated).recorded)
            self.assertEqual(weekly_result(db, updated).ms, 88000)
            db.set_qualifying_time(event["id"], None)
            self.assertEqual(
                weekly_result(db, db.qualifying_event(event["week"], event["slot"])).ms, 89500
            )

    def test_accepts_delayed_best_confirmation_only_for_same_lap(self):
        initial = next(frames(Demo(1), 24))
        crossed = replace(initial, lap=2, last_ms=91500, best_ms=92000)
        candidate = QualificationCandidate()
        candidate.completed(3, 7, crossed)
        self.assertIsNone(candidate.acknowledge(3, crossed))
        self.assertIsNone(candidate.acknowledge(3, replace(crossed, last_ms=90000, best_ms=90000)))
        self.assertEqual(candidate.acknowledge(3, replace(crossed, best_ms=91500)), 7)
        candidate.completed(3, 7, crossed)
        self.assertIsNone(candidate.acknowledge(3, replace(crossed, best_ms=91500, t=2.1)))
        self.assertIsNone(candidate.acknowledge(3, replace(crossed, best_ms=91500)))
        self.assertTrue(
            race_detected(replace(initial, total_laps=7, race_position=1, race_size=16))
        )
        self.assertFalse(race_detected(initial))

    def test_runtime_saves_qualification_separately_and_suppresses_consumables(self):
        with TemporaryDirectory() as folder, closing(Archive(folder)) as db:
            event = db.open_qualifying_event("2026-12-07", "C", "Север")
            source = Demo(2)
            runtime = Runtime(folder)
            first = next(frames(source, 24))
            raw = bytearray(first.raw)
            pack_into("<h", raw, 0x76, 7)
            pack_into("<hh", raw, 0x84, 1, 16)
            racing = parse(bytes(raw), first.t)
            self.assertTrue(race_detected(racing))

            def send(queue, options):
                queue.put(racing)
                for f in frames(Demo(1), 24):
                    queue.put(replace(f, total_laps=7))
                queue.put(replace(racing, flags=0, lap=0))
                for f in frames(source, 24):
                    queue.put(f)

            try:
                with patch.object(runtime, "_live", send):
                    runtime.start("qualifying", {**DEFAULT, "tyre_limit": 1}, event=event)
                    wait_for(lambda: runtime.state()[0].mode == "idle", timeout=10)
                (session,) = db.sessions()
                self.assertEqual(session["mode"], "qualifying")
                self.assertEqual(db.qualifying_event_for_session(session["id"])["id"], event["id"])
                self.assertEqual(session["laps"], 2)
                self.assertIsNone(session["burn"])
                notes = {n["category"] for n in db.notes(session["id"])}
                self.assertIn("pace", notes)
                self.assertFalse({"fuel", "pit", "tyres"} & notes)
                self.assertEqual(weekly_result(db, event).ms, session["best"])
                self.assertEqual(runtime.state()[0].qualifying_ms, session["best"])
            finally:
                runtime.stop()
