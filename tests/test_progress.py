import math
import unittest
from contextlib import closing
from pathlib import Path
from struct import pack_into
from tempfile import TemporaryDirectory
from threading import Event

from gt7.demo import RATE, Demo
from gt7.progress import group_key, load_progress
from gt7.protocol import parse
from gt7.recording import Recorder
from gt7.storage import Archive


def training(db, source, laps, *, mode="live", shift=0, close=True):
    recorder = Recorder(db, mode, "Север")
    finish = math.ceil(source.starts[laps] * RATE)
    for tick in range(0, finish + 6, 6):
        frame = source.frame(tick)
        packet = bytearray(frame.raw)
        pack_into("<f", packet, 4, frame.x + shift)
        pack_into("<i", packet, 0x124, 24)
        recorder.feed(parse(bytes(packet), frame.t))
    if close:
        recorder.finish()
        return recorder.last_sid
    return recorder.sid


class ProgressTest(unittest.TestCase):
    def test_history_keeps_record_and_checks_pin_geometry(self):
        source = Demo(2)
        with TemporaryDirectory() as folder, closing(Archive(Path(folder))) as db:
            slow = training(db, source, 1)
            fast = training(db, source, 2)
            incompatible = training(db, source, 1, shift=500)
            waiting = training(db, source, 1, close=False)
            reference = training(db, source, 1, mode="reference")
            lap = next(lap for lap in db.laps(reference) if lap["full"])
            db.pin_lap(reference, lap["id"])
            # Imported history can arrive out of date order.
            ids = [reference, waiting, fast, incompatible, slow]
            pinned = db.pinned_lap(24, "север")
            progress = load_progress(db, ids, pinned, Event())
            self.assertEqual([r.sid for r in progress.trainings], [slow, fast, incompatible])
            first, second, third = progress.trainings
            self.assertEqual(first.delta_ms, 0)
            self.assertLess(second.delta_ms, 0)
            self.assertGreater(third.best_ms, second.best_ms)
            self.assertEqual(third.record_ms, second.best_ms)
            self.assertIsNone(third.delta_ms)
            self.assertIn("Геометрия", third.reason)
            solo = load_progress(db, ids, None, Event())
            self.assertIsNone(solo.reference_ms)
            self.assertIsNone(solo.trainings[0].delta_ms)

    def test_track_pair_ignores_case_but_does_not_combine_unnamed_circuits(self):
        first = {"id": 1, "car": 24, "track": "  Кольцо СЕВЕР  "}
        second = {"id": 2, "car": 24, "track": "кольцо   север"}
        self.assertEqual(group_key(first), group_key(second))
        self.assertNotEqual(group_key(first), group_key({**second, "car": 25}))
        self.assertNotEqual(group_key({**first, "track": ""}), group_key({**second, "track": " "}))
