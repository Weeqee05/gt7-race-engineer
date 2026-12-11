"""Capture one flying lap from GT7's full replay and preserve its original packets."""

import math
import re
from dataclasses import replace

REPLAY_LAP_NOTE = "Круг из повтора GT7"
START_TOLERANCE_MS = 120
END_TOLERANCE_MS = 300


def parse_result(text):
    match = re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])[.,]([0-9]{3})", text.strip())
    if not match:
        raise ValueError("Введите время из рейтинга в формате 1:32.456.")
    minutes, seconds, millis = map(int, match.groups())
    result = (minutes * 60 + seconds) * 1000 + millis
    if not 10000 <= result <= 30 * 60 * 1000:
        raise ValueError("Допустимое время круга от 0:10.000 до 30:00.000.")
    return result


class FlyingLap:
    def __init__(self, result_ms):
        self.result_ms = result_ms
        self.frames = []
        self.ready = False

    def reset(self):
        self.frames.clear()
        self.ready = False

    def feed(self, frame):
        if self.ready or frame.flags & 6 or frame.car <= 0 or frame.lap < 0:
            return
        clock = frame.clock_ms
        if clock is None:
            return
        if self.frames:
            previous = self.frames[-1]
            dt = frame.t - previous.t
            step = math.dist((frame.x, frame.y, frame.z), (previous.x, previous.y, previous.z))
            if (
                frame.car != previous.car
                or frame.lap != previous.lap
                or dt < 0
                or dt > 0.65
                or clock < previous.clock_ms
                or clock - previous.clock_ms > 650
                or step > 12 + max(abs(frame.kmh), abs(previous.kmh)) / 3.6 * dt * 1.8
            ):
                self.reset()
            elif clock == previous.clock_ms:
                if len(self.frames) == 1 and clock == 0:
                    self.frames[0] = frame
                return
        if not self.frames and (clock > START_TOLERANCE_MS or frame.kmh < 3.6):
            return
        if clock > self.result_ms + END_TOLERANCE_MS:
            self.reset()
            return
        self.frames.append(frame)
        first = self.frames[0]
        if len(self.frames) >= 60 and clock >= self.result_ms - END_TOLERANCE_MS:
            remaining = self.result_ms - clock
            span = clock - first.clock_ms
            near_line = math.dist((frame.x, frame.y, frame.z), (first.x, first.y, first.z)) <= 55
            # A matching timing-line position prevents saving a cut-short or
            # unrelated lap just because a menu still shows the requested time.
            if near_line and span >= self.result_ms - START_TOLERANCE_MS - END_TOLERANCE_MS:
                reported = self.result_ms in (frame.last_ms, frame.best_ms)
                self.ready = reported or remaining <= 50

    def save(self, db, track, driver="", *, started=None):
        if not self.ready:
            raise ValueError("Нет полного повтора с указанным временем. Запустите повтор с начала.")
        t0 = self.frames[0].t
        frames = [replace(frame, t=frame.t - t0) for frame in self.frames]
        return db.save_leaderboard_lap(track, driver, self.result_ms, frames, started=started)
