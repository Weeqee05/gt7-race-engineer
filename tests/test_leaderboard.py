import math
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from struct import pack_into

from gt7.analysis import load_trace
from gt7.demo import RATE, Demo
from gt7.leaderboard import FlyingLap, parse_result
from gt7.protocol import parse
from gt7.storage import Archive


def replay_packets():
    demo = Demo(1)
    finish = math.ceil(demo.duration * RATE)
    for tick in range(0, finish, 2):
        sample = demo.frame(tick)
        data = bytearray(sample.raw)
        pack_into("<i", data, 0x124, 24)
        pack_into("<H", data, 0x8E, 0)  # GT7 can clear the on-track flag in replay.
        pack_into("<h", data, 0x74, 0)  # This counter never increments at the finish.
        yield parse(bytes(data), sample.t)


class LeaderboardTest(unittest.TestCase):
    def test_complete_replay_without_active_flag_or_lap_increment(self):
        frames = list(replay_packets())
        result = round(Demo(1).duration * 1000)
        lap = FlyingLap(result)
        for f in frames:
            lap.feed(f)
        self.assertTrue(lap.ready)
        with tempfile.TemporaryDirectory() as folder, closing(Archive(folder)) as db:
            sid = lap.save(db, "Север", "Гонщик")
            session = db.session(sid)
            self.assertEqual(
                (session["mode"], session["laps"], session["best"]), ("reference", 1, result)
            )
            saved_lap = db.laps(sid)[0]
            self.assertEqual(saved_lap["number"], 0)
            self.assertEqual(next(db.frames(sid=sid)).raw, frames[0].raw)
            self.assertAlmostEqual(load_trace(db, session, saved_lap).seconds, result / 1000)
            exported = Path(folder) / "export.json"
            db.export(sid, exported)
            imported = db.import_reference(exported, "Гонщик")
            self.assertEqual(db.session(imported)["best"], result)

    def test_partial_or_discontinuous_replay_is_not_an_etalon(self):
        frames = list(replay_packets())
        result = round(Demo(1).duration * 1000)
        for attempt in (frames[100:], frames[:-100], frames[:500] + frames[540:]):
            lap = FlyingLap(result)
            for f in attempt:
                lap.feed(f)
            self.assertFalse(lap.ready)
        self.assertEqual(parse_result("1:32,456"), 92456)
        with self.assertRaises(ValueError):
            parse_result("1:99.456")
