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
from gt7.storage import Archive


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Archive(self.tmp.name)
        self.addCleanup(self.db.close)
        self.source = Demo(2)

    def record(self, start=0, gap=None):
        rec = Recorder(self.db, "demo", "Север")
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
        sid = self.record(gap=(600, 720))
        self.assertEqual(self.db.session(sid)["laps"], 1)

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
