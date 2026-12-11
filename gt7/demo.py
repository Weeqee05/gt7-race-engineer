"""A deterministic fictional test circuit. All channels are generated locally."""

import math
import struct
from functools import lru_cache

import numpy as np

from .protocol import parse

TRACK = "Кольцо «Север»"
DEMO_CAR = -7
DEMO_NAME = "Прототип GT · Демо"
RATE = 60


@lru_cache(1)
def circuit():
    # Periodic Catmull–Rom spline through a fictional circuit's centre line.
    points = np.array(
        [
            (-480, -175),
            (-145, -219),
            (250, -230),
            (430, -195),
            (480, -115),
            (390, -64),
            (280, -94),
            (210, -36),
            (300, 25),
            (379, 85),
            (335, 170),
            (212, 192),
            (105, 114),
            (40, 128),
            (-42, 214),
            (-151, 196),
            (-192, 102),
            (-147, 25),
            (-222, -8),
            (-310, 55),
            (-447, 85),
            (-521, 9),
            (-494, -65),
            (-551, -121),
        ],
        dtype=float,
    )
    u = np.linspace(0, 1, 70, endpoint=False)[:, None]
    parts = []
    for i in range(len(points)):
        a, b, c, d = (points[j % len(points)] for j in range(i - 1, i + 3))
        parts.append(
            0.5
            * (
                2 * b
                + (-a + c) * u
                + (2 * a - 5 * b + 4 * c - d) * u**2
                + (-a + 3 * b - 3 * c + d) * u**3
            )
        )
    path = np.vstack([*parts, parts[0][0]])
    distance = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    meters = np.linspace(0, distance[-1], 1601)
    xy = np.column_stack([np.interp(meters, distance, col) for col in path.T])
    return meters, xy


class Demo:
    def __init__(self, laps=5):
        self.meters, self.xy = circuit()
        self.laps = laps
        dx, dz = np.gradient(self.xy, axis=0).T
        self.heading = np.unwrap(np.arctan2(dz, dx))
        ds = self.meters[1]
        self.curvature = np.gradient(self.heading, ds)
        self.profiles = []
        self.starts = [0.0]
        for lap in range(laps):
            # Corner grip and braking points vary slightly between laps.
            phase = self.meters / self.meters[-1] * 2 * math.pi
            grip = 13.0 + 1.1 * np.cos(3 * phase + lap) - 0.4 * np.cos(lap)
            target = np.minimum(72.0, np.sqrt(grip / np.maximum(0.001, abs(self.curvature))))
            v = np.tile(target[:-1], 3)
            for j in range(len(v) - 2, -1, -1):
                v[j] = min(v[j], math.sqrt(v[j + 1] ** 2 + 2 * ds * (12.0 + 0.6 * math.sin(lap))))
            for j in range(1, len(v)):
                v[j] = min(v[j], math.sqrt(v[j - 1] ** 2 + 2 * ds * 5.8))
            n = len(target) - 1
            speed = v[n : 2 * n + 1]
            seconds = np.r_[0, np.cumsum(2 * ds / (speed[:-1] + speed[1:]))]
            accel = np.gradient(speed, seconds)
            self.profiles.append((seconds, speed, accel))
            self.starts.append(self.starts[-1] + seconds[-1])
        self.duration = self.starts[-1]

    def frame(self, tick):
        t = tick / RATE
        finished = t >= self.duration
        i = min(self.laps - 1, int(np.searchsorted(self.starts, t, side="right") - 1))
        elapsed = t - self.starts[i]
        seconds, speeds, accels = self.profiles[i]
        s = float(np.interp(elapsed, seconds, self.meters))
        v = float(np.interp(s, self.meters, speeds))
        a = float(np.interp(s, self.meters, accels))
        angle = float(np.interp(s, self.meters, self.heading))
        curvature = float(np.interp(s, self.meters, self.curvature))
        lateral = 1.9 * math.sin(s / 67 + i) + 0.8 * math.cos(s / 33)
        x = float(np.interp(s, self.meters, self.xy[:, 0])) - lateral * math.sin(angle)
        z = float(np.interp(s, self.meters, self.xy[:, 1])) + lateral * math.cos(angle)
        gear = min(6, max(1, int(v / 10.5) + 1))
        rpm = min(8500, 3000 + 110 * v / (0.28 + gear * 0.115))
        throttle = min(1, max(0, 0.36 + a / 8)) if a > -1 else 0
        brake = min(1, max(0, (-a - 0.8) / 12))
        raw = bytearray(368)
        raw[:4] = b"0S7G"
        struct.pack_into("<3f", raw, 4, x, 3 * math.sin(s / 100), z)
        struct.pack_into("<3f", raw, 16, v * math.cos(angle), 0, v * math.sin(angle))
        struct.pack_into("<f", raw, 0x3C, rpm)
        fuel = 23.0 - i * 2.65 - (s / self.meters[-1]) * 2.65
        struct.pack_into("<3f", raw, 0x44, max(0, fuel), 65, v)
        temp = 78 + min(12, t * 0.07) + 2.5 * math.sin(s / 150)
        struct.pack_into("<4f", raw, 0x60, temp + 1.1, temp - 0.9, temp + 2.6, temp + 1.4)
        times = [round(float(p[0][-1]) * 1000) for p in self.profiles[: i + int(finished)]]
        struct.pack_into(
            "<Ihhii",
            raw,
            0x70,
            tick & 0xFFFFFFFF,
            self.laps + 1 if finished else i + 1,
            self.laps,
            min(times, default=-1),
            times[-1] if times else -1,
        )
        struct.pack_into("<HH", raw, 0x88, 7900, 8550)
        struct.pack_into(
            "<HBBB", raw, 0x8E, 1, gear | 0xF0, round(throttle * 255), round(brake * 255)
        )
        struct.pack_into("<4f", raw, 0xA4, *(v / r for r in (0.32, 0.32, 0.33, 0.33)))
        struct.pack_into("<4f", raw, 0xC4, *(0.075 + 0.009 * math.sin(s / 8 + k) for k in range(4)))
        struct.pack_into("<if", raw, 0x124, DEMO_CAR, max(-math.pi, min(math.pi, curvature * 35)))
        struct.pack_into("<i", raw, 0x15C, 0 if finished else round(elapsed * 1000))
        return parse(bytes(raw), t)
