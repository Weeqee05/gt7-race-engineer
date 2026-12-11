import math
import tempfile
import unittest
from dataclasses import replace

import numpy as np

from gt7.analysis import align, compare, live_delta, load_trace
from gt7.demo import RATE, Demo
from gt7.engineer import Engineer
from gt7.recording import Recorder
from gt7.storage import Archive
from gt7.strategy import forecast


class AnalysisTest(unittest.TestCase):
    def test_spatial_alignment_report_and_potential(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Archive(folder)
            try:
                events = []
                coach = Engineer(db, lambda cat, msg: events.append((cat, msg)))
                rec = Recorder(db, "demo", on_lap=coach.complete_lap, on_end=coach.finish)
                demo = Demo(3)
                for tick in range(0, math.ceil(demo.duration * RATE) + 6, 6):
                    rec.feed(demo.frame(tick))
                rec.finish()
                s = db.session(rec.last_sid)
                laps = [load_trace(db, s, l) for l in db.laps(s["id"]) if l["full"]]
                comp = compare(laps)
                self.assertEqual(comp.splits.shape, (3, 6))
                self.assertLessEqual(comp.potential, comp.ref.seconds + 1e-7)
                self.assertTrue(
                    np.allclose(comp.splits.sum(axis=1), [l.seconds for l in comp.laps])
                )
                self.assertGreater(len(comp.regions), 6)
                for index, corner in enumerate(comp.regions[6:], 6):
                    self.assertLess(corner.start, corner.apex)
                    self.assertGreater(corner.end, corner.apex)
                    metrics = comp.sector_metrics(1, index)
                    self.assertGreater(metrics["exit_time"], 0)
                    self.assertLess(metrics["exit_time"], metrics["time"])
                self.assertAlmostEqual(
                    comp.aligned[1]["delta"][-1], comp.laps[1].seconds - comp.ref.seconds
                )
                # Comparison uses real archive times even for the second lap.
                for lap, aligned in zip(comp.laps, comp.aligned):
                    frames = [f.t for f in db.frames(lid=lap.lid) if f.active]
                    timeline = aligned["replay_t"]
                    self.assertTrue(np.all(np.diff(timeline) >= 0))
                    self.assertTrue(np.isin(timeline, frames).all())
                    self.assertAlmostEqual(timeline[0], frames[0])
                self.assertIn("Стабильность", s["report"])
                self.assertIn("траектори", " ".join(comp.advice(1)) + s["report"])
                self.assertTrue(any(cat == "fuel" for cat, msg in events))
                with self.assertRaises(ValueError):
                    align(comp.ref, replace(comp.ref, xyz=comp.ref.xyz + 500))
                with self.assertRaises(ValueError):
                    align(comp.ref, replace(comp.ref, mode="live"))
                f = demo.frame(0)
                self.assertLess(abs(live_delta(laps[0], f, 0, 0)), 0.1)
            finally:
                db.close()

    def test_strategy_and_uncertainty(self):
        args = dict(
            laps=8,
            current_lap=4,
            fuel=12,
            tank=50,
            burns=[2, 2.4],
            paces=[80, 84],
            stops=1,
            pit_seconds=25,
        )
        plan = forecast(**args)
        self.assertAlmostEqual(plan.burn, 2.2)
        self.assertEqual(plan.pit_lap, 8)
        self.assertEqual(plan.seconds, 681)
        self.assertLess(plan.range_seconds[0], plan.seconds)
        self.assertTrue(plan.feasible)
        self.assertFalse(forecast(**{**args, "stops": 0}).feasible)
        with self.assertRaises(ValueError):
            forecast(**{**args, "burns": []})
        partial = forecast(**{**args, "laps": 0.5, "fuel": 2})
        self.assertIsNone(partial.pit_lap)
        # Three stints with fuel for 1.8 laps each cannot cover five whole laps.
        discrete = forecast(
            **{**args, "laps": 5, "fuel": 1.9, "tank": 1.9, "burns": [1], "stops": 2}
        )
        self.assertFalse(discrete.feasible)
