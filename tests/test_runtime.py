import math
import tempfile
import unittest
from time import monotonic, sleep

from gt7.demo import RATE, Demo
from gt7.recording import Recorder
from gt7.runtime import Runtime
from gt7.settings import DEFAULT
from gt7.storage import Archive


def wait_for(check, timeout=4):
    end = monotonic() + timeout
    while monotonic() < end:
        if check():
            return
        sleep(0.01)
    raise AssertionError("Ожидаемое состояние не наступило")


class RuntimeTest(unittest.TestCase):
    def test_demo_stop_and_replay_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Archive(folder)
            rt = Runtime(folder)
            try:
                rt.start("demo", DEFAULT)
                wait_for(lambda: rt.state()[0].frame is not None)
                rt.stop()
                first = db.sessions()[0]
                self.assertTrue(first["closed"])
                self.assertEqual(first["mode"], "demo")
                source = Demo(1)
                rec = Recorder(db, "demo")
                for i in range(0, math.ceil(source.duration * RATE) + 6, 6):
                    rec.feed(source.frame(i))
                rec.finish()
                rt.start_replay(db.session(rec.last_sid))
                rt.replay.control(paused=True, position=12.04)
                wait_for(lambda: rt.state()[0].paused and rt.state()[0].playhead == 12.04)
                self.assertEqual(rt.state()[0].frame.seq, 12 * RATE)
                rt.replay.control(position=1.05, speed=4, paused=False)
                wait_for(lambda: 1 < rt.state()[0].playhead < 5)
                self.assertTrue(rt.state()[0].demo)
                rt.replay.control(position=source.duration + 5)
                wait_for(lambda: rt.state()[0].paused)
                self.assertEqual(len(db.sessions()), 2)
            finally:
                rt.stop()
                db.close()
