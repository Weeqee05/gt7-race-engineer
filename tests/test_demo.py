import math
import unittest

from gt7.demo import RATE, Demo, circuit


class DemoTest(unittest.TestCase):
    def test_laps_and_physics(self):
        run = Demo(3)
        self.assertGreater(run.duration, 150)
        mid = run.frame(1000)
        nxt = run.frame(1001)
        self.assertTrue(mid.active)
        speed = math.hypot(nxt.x - mid.x, nxt.z - mid.z) * RATE * 3.6
        self.assertAlmostEqual(speed, mid.kmh, delta=mid.kmh * 0.15)
        line = run.frame(math.ceil(run.starts[1] * RATE))
        self.assertEqual(line.lap, 2)
        self.assertLess(line.clock_ms, 17)
        self.assertEqual(line.last_ms, round(run.starts[1] * 1000))
        self.assertLess(line.fuel, mid.fuel)
        end = run.frame(math.ceil(run.duration * RATE))
        self.assertEqual(end.lap, 4)
        self.assertGreater(end.best_ms, 0)
        _, xy = circuit()
        self.assertAlmostEqual(math.dist(xy[0], xy[-1]), 0)
