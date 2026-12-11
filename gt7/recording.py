"""A lap counts only when its start and finish were observed."""

from dataclasses import replace
from time import time

from .protocol import Frame


class Recorder:
    def __init__(self, archive, mode, track="", on_lap=None, on_end=None):
        self.db = archive
        self.mode = mode
        self.track = track.strip()
        self.on_lap = on_lap
        self.on_end = on_end
        self.sid = None
        self.last_sid = None
        self.prev = None
        self.buffer = []
        self.lid = None
        self.elapsed = None
        self.distance = 0.0

    def flush(self):
        if self.buffer:
            self.db.append(self.sid, self.lid, self.buffer)
            self.buffer.clear()

    def _lap(self, f, saw_start):
        self.lid = self.db.start_lap(self.sid, f.lap, f.t)
        self.start_t = f.t
        self.running_time = 0.0
        self.elapsed = f.clock_ms / 1000 if f.clock_ms is not None else (0.0 if saw_start else None)
        self.distance = 0.0
        self.clean = saw_start
        self.start_fuel = f.fuel
        self.refuel = False
        self.lap_number = f.lap

    def feed(self, sample: Frame):
        if self.sid is not None and (
            not sample.flags & 1 or sample.flags & 4 or (sample.lap <= 0 and not sample.flags & 2)
        ):
            self.finish("Выход с трассы")
        if self.sid is not None and sample.active:
            if sample.car != self.prev.car or sample.lap < self.lap_number:
                self.finish("Смена машины или перезапуск заезда")
            elif (
                sample.lap == self.lap_number
                and sample.clock_ms is not None
                and self.prev.clock_ms is not None
                and sample.clock_ms + 1200 < self.prev.clock_ms
            ):
                self.finish("Перезапуск круга")
        if self.sid is None:
            if not sample.active:
                return sample
            self.origin = sample.t
            self.sid = self.db.begin(self.mode, self.track, sample.car, time())
            self.prev = None
        f = replace(sample, t=max(0.0, sample.t - self.origin))
        if self.prev is None:
            saw_line = f.clock_ms is not None and f.clock_ms <= 120
            self._lap(f, saw_line)
        else:
            dt = f.t - self.prev.t
            if dt < 0 or (dt > 0.65 and self.prev.active and f.active):
                self.clean = False
            step = (
                (f.x - self.prev.x) ** 2 + (f.y - self.prev.y) ** 2 + (f.z - self.prev.z) ** 2
            ) ** 0.5
            if self.prev.active and f.active:
                self.running_time += max(0, dt)
                plausible = 12 + max(abs(f.kmh), abs(self.prev.kmh)) / 3.6 * max(0, dt) * 1.8
                if step > plausible:
                    self.clean = False
            if f.active and f.lap != self.lap_number:
                sequential = f.lap == self.lap_number + 1
                duration = f.last_ms / 1000
                full = (
                    self.clean
                    and sequential
                    and duration > 0
                    and abs(self.running_time - duration) < max(1.0, 0.04 * duration)
                )
                burn = self.start_fuel - f.fuel
                fuel = burn if full and not self.refuel and f.tank > 0 and burn > 0.005 else None
                old_lid = self.lid
                self.flush()
                observed_ms = f.last_ms if sequential and f.last_ms > 0 else None
                self.db.end_lap(
                    old_lid,
                    f.t,
                    observed_ms,
                    full,
                    fuel,
                    "Полный круг" if full else "Неполная запись",
                )
                self._lap(f, sequential and dt <= 0.65)
                if full and self.on_lap:
                    self.on_lap(self.sid, old_lid, f)
            elif f.active and self.prev.active:
                self.distance += step
                if f.clock_ms is not None:
                    self.elapsed = f.clock_ms / 1000
                elif self.elapsed is not None:
                    self.elapsed += max(0.0, dt)
            if f.fuel > self.prev.fuel + 0.05:
                self.refuel = True
        if self.buffer and len(self.buffer[-1].raw) != len(f.raw):
            self.flush()
        self.buffer.append(f)
        self.prev = f
        if len(self.buffer) >= 90 or f.t - self.buffer[0].t >= 1.0:
            self.flush()
        return f

    def finish(self, reason="Запись остановлена"):
        if self.sid is None:
            return
        self.flush()
        sid = self.sid
        self.db.end_lap(self.lid, self.prev.t, None, False, None, "Незавершённый круг")
        self.db.end(sid, self.prev.t, reason)
        self.sid = None
        self.lid = None
        self.prev = None
        self.last_sid = sid
        self.elapsed = None
        self.distance = 0.0
        if self.on_end:
            self.on_end(sid)
