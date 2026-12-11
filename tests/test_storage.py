import json
import math
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from gt7.demo import RATE, Demo
from gt7.recording import Recorder
from gt7.references import reference_comparison
from gt7.storage import SCHEMA, Archive


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Archive(self.tmp.name)
        self.addCleanup(self.db.close)
        self.source = Demo(2)

    def record(self, start=0, gap=None, mode="demo"):
        rec = Recorder(self.db, mode, "Север")
        for tick in range(start, math.ceil(self.source.duration * RATE) + 6, 6):
            if gap and gap[0] < tick < gap[1]:
                continue
            rec.feed(self.source.frame(tick))
        rec.finish()
        return rec.last_sid

    def test_laps_seek_export_backup_cascade(self):
        sid = self.record()
        summary = self.db.session(sid)
        self.assertEqual(summary["laps"], 2)
        self.assertAlmostEqual(summary["burn"], 2.65, delta=0.02)
        rows = list(self.db.frames(sid=sid, after=2.05, until=2.25))
        self.assertEqual([f.t for f in rows], [2.1, 2.2])
        self.assertEqual(rows[0].raw, self.source.frame(126).raw)
        out = Path(self.tmp.name) / "session.json"
        self.db.export(sid, out)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["session"]["mode"], "demo")
        self.assertEqual(data["frames"][21]["seq"], 126)
        backup = Path(self.tmp.name) / "backup.sqlite"
        self.db.backup(backup)
        self.db.delete(sid)
        self.assertEqual(self.db.db.execute("SELECT count(*) FROM blocks").fetchone()[0], 0)
        with closing(sqlite3.connect(backup)) as copy:
            self.assertEqual(copy.execute("SELECT count(*) FROM sessions").fetchone()[0], 1)

    def test_partial_and_gap_do_not_count(self):
        sid = self.record(start=60)
        self.assertEqual(self.db.session(sid)["laps"], 1)
        self.assertIn("после старта", self.db.laps(sid)[0]["note"])
        sid = self.record(gap=(600, 720))
        self.assertEqual(self.db.session(sid)["laps"], 1)
        self.assertIn("Разрыв телеметрии", self.db.laps(sid)[0]["note"])

    def test_pinned_lap_survives_reopen_and_deletes_with_session(self):
        own_sid = self.record(mode="live")
        ref_sid = self.record(mode="reference")
        reference = max(
            (lap for lap in self.db.laps(ref_sid) if lap["full"]), key=lambda r: r["ms"]
        )
        car = self.db.session(ref_sid)["car"]
        self.db.pin_lap(ref_sid, reference["id"])
        with closing(Archive(self.tmp.name)) as other:
            pinned = other.pinned_lap(car, "  СЕВЕР ")
            comp = reference_comparison(other, other.session(own_sid), pinned)
            self.assertEqual(comp.ref.lid, reference["id"])
            self.assertGreater(comp.ref.seconds, comp.laps[1].seconds)
            self.assertIsNone(other.pinned_lap(car, "Юг"))
            self.assertIsNone(other.pinned_lap(car + 1, "Север"))
        self.db.rename_track(ref_sid, "СЕВЕР")
        self.assertIsNotNone(self.db.pinned_lap(car, "север"))
        self.db.rename_track(ref_sid, "Юг")
        self.assertIsNone(self.db.pinned_lap(car, "север"))
        self.db.pin_lap(ref_sid, reference["id"])
        self.db.delete(ref_sid)
        self.assertIsNone(self.db.pinned_lap(car, "юг"))

    def test_archive_migrates_existing_recording_in_place(self):
        with tempfile.TemporaryDirectory() as old:
            with closing(sqlite3.connect(Path(old) / "telemetry.sqlite3")) as db:
                db.executescript(SCHEMA)
                with db:
                    db.execute(
                        "INSERT INTO sessions(started,mode,track,car) VALUES(1,'live','Север',24)"
                    )
            with closing(Archive(old)) as updated:
                self.assertEqual(updated.session(1)["track"], "Север")
                self.assertIsNone(updated.pinned_lap(24, "Север"))

    def test_disconnect_and_overflow_have_distinct_reasons(self):
        recorder = Recorder(self.db, "live", "Север")
        recorder.feed(self.source.frame(0))
        recorder.feed(self.source.frame(6), dropped=True)
        recorder.finish("Потеря связи")
        note = self.db.laps(recorder.last_sid)[0]["note"]
        self.assertIn("Связь с PS5 пропала", note)
        self.assertIn("очереди записи", note)

    def test_finish_on_flags_and_recover(self):
        rec = Recorder(self.db, "live")
        frame = self.source.frame(0)
        rec.feed(frame)
        rec.feed(replace(frame, flags=2 | 1, t=0.2))
        self.assertIsNotNone(rec.sid)
        rec.feed(replace(frame, flags=0, t=0.3))
        self.assertIsNone(rec.sid)
        self.assertEqual(self.db.session(rec.last_sid)["reason"], "Выход с трассы")
        rec.feed(frame)
        rec.feed(self.source.frame(60))
        rec.flush()
        self.db.recover()
        row = self.db.session(rec.sid)
        self.assertEqual((row["closed"], row["duration"], row["laps"]), (1, 1.0, 0))
