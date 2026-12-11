"""Acquisition, analysis and playback run outside the GUI thread."""

import logging
import math
from collections import deque
from contextlib import closing
from dataclasses import dataclass, replace
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic

import numpy as np

from .analysis import live_delta, load_trace
from .demo import RATE, TRACK, Demo
from .engineer import Engineer
from .network import Diagnostics, Receiver
from .recording import Recorder
from .storage import Archive

log = logging.getLogger(__name__)


@dataclass
class View:
    mode: str = "idle"
    status: str = "Консоль отключена"
    track: str = ""
    sid: int | None = None
    frame: object = None
    elapsed: float | None = None
    delta: float | None = None
    distance: float = 0
    dropped: int = 0
    revision: int = 0
    duration: float = 0
    playhead: float = 0
    paused: bool = False
    demo: bool = False
    error: str = ""


class Runtime:
    def __init__(self, folder):
        self.folder = folder
        self.lock = Lock()
        self.view = View()
        self.diag = Diagnostics()
        self.events = Queue()
        self.stop_event = Event()
        self.worker = None
        self.replay = None
        self.trail = deque(maxlen=3500)
        self.trail_lap = None
        self.series = deque(maxlen=250)
        self.last_chart = -1

    def state(self):
        with self.lock:
            return replace(self.view), replace(self.diag)

    def charts(self):
        with self.lock:
            return list(self.trail), list(self.series)

    def update(self, **changes):
        with self.lock:
            self.view = replace(self.view, **changes)

    def stop(self):
        self.stop_event.set()
        if self.replay:
            self.replay.wake.set()
        if self.worker:
            self.worker.join()
        self.worker = self.replay = None

    def _new(self, mode, status, track, demo=False, sid=None):
        self.stop()
        self.stop_event.clear()
        with self.lock:
            self.view = View(
                mode=mode,
                status=status,
                track=track,
                demo=demo,
                sid=sid,
                revision=self.view.revision + 1,
            )
            self.diag = Diagnostics()
            self._clear_charts()
        while not self.events.empty():
            self.events.get_nowait()

    def _clear_charts(self):
        self.trail.clear()
        self.series.clear()
        self.trail_lap = None
        self.last_chart = -1

    def show_frame(self, f, **values):
        with self.lock:
            if self.trail_lap != f.lap:
                self.trail.clear()
                self.trail_lap = f.lap
            if not self.trail or math.hypot(self.trail[-1][0] - f.x, self.trail[-1][1] - f.z) >= 3:
                self.trail.append((f.x, f.z, f.kmh, f.brake))
            if f.t - self.last_chart >= 0.05 or not self.series:
                self.series.append((f.t, f.kmh, f.throttle, f.brake))
                self.last_chart = f.t
            self.view = replace(self.view, frame=f, **values)

    def changed(self):
        with self.lock:
            self.view.revision += 1

    def _error(self, exc):
        log.exception("Фоновая операция завершилась ошибкой")
        msg = str(exc)
        self.update(error=msg, status="Ошибка")
        self.events.put(("error", msg))
        self.stop_event.set()

    def start(self, mode, settings):
        if mode not in ("demo", "live"):
            raise ValueError("Неизвестный режим")
        options = dict(settings)
        track = TRACK if mode == "demo" else options["track"]
        self._new(
            mode,
            "Запуск демонстрации" if mode == "demo" else "Ожидание ответа PS5",
            track,
            mode == "demo",
        )
        self.worker = Thread(target=self._capture, args=(mode, track, options), name="gt7-recorder")
        self.worker.start()

    def _capture(self, mode, track, opt):
        queue = Queue(maxsize=4096)
        done = Event()

        def receive():
            try:
                if mode == "live":
                    self._live(queue, opt)
                else:
                    self._demo(queue, opt["demo_rate"])
            except Exception as exc:
                self._error(exc)
            finally:
                done.set()

        source = None
        try:
            with closing(Archive(self.folder)) as db:
                coach = Engineer(db, lambda category, msg: self.events.put((category, msg)))
                coach.threshold = opt["tyre_limit"]

                def on_lap(sid, lid, f):
                    coach.complete_lap(sid, lid, f)
                    self.changed()

                def on_end(sid):
                    coach.finish(sid)
                    self.changed()

                rec = Recorder(db, mode, track, on_lap, on_end)
                source = Thread(target=receive, name="gt7-source")
                source.start()
                last_view = 0.0
                last_drop = 0
                try:
                    while not done.is_set() or not queue.empty():
                        try:
                            item = queue.get(timeout=0.08)
                        except Empty:
                            continue
                        if isinstance(item, str):
                            rec.finish(item)
                            with self.lock:
                                self._clear_charts()
                            self.update(frame=None, elapsed=None, delta=None, distance=0)
                            continue
                        previous_sid = rec.sid
                        if rec.sid is None and item.total_laps > 0 and item.lap > item.total_laps:
                            continue
                        f = rec.feed(item)
                        if self.view.dropped != last_drop:
                            rec.clean = False
                            last_drop = self.view.dropped
                        if rec.sid is not None:
                            coach.observe(rec.sid, f)
                        if previous_sid != rec.sid:
                            self.changed()
                            with self.lock:
                                self._clear_charts()
                            last_view = 0
                        if rec.sid and f.total_laps > 0 and f.lap > f.total_laps:
                            rec.finish("Финиш гонки")
                        now = monotonic()
                        if now - last_view >= 1 / 30 or done.is_set():
                            last_view = now
                            delta = (
                                live_delta(coach.ref, f, rec.distance, rec.elapsed)
                                if rec.lid and rec.clean
                                else None
                            )
                            self.show_frame(
                                f,
                                sid=rec.sid or rec.last_sid,
                                elapsed=rec.elapsed,
                                delta=delta,
                                distance=rec.distance,
                            )
                finally:
                    rec.finish("Демонстрация завершена" if mode == "demo" else "Запись остановлена")
                    if rec.last_sid:
                        self.update(sid=rec.last_sid)
        except Exception as exc:
            self._error(exc)
        finally:
            self.stop_event.set()
            if source:
                source.join()
            self.update(mode="idle", status="Ошибка" if self.view.error else "Запись завершена")
            self.changed()

    def _demo(self, queue, rate):
        demo = Demo()
        last_tick = math.ceil(demo.duration * RATE)
        origin = monotonic()
        rate = max(1, min(16, rate))
        self.update(status=f"Демонстрация · ×{rate}")
        for tick in range(last_tick + 1):
            if self.stop_event.is_set():
                break
            if tick % 4 == 0:
                delay = origin + tick / (RATE * rate) - monotonic()
                if delay > 0 and self.stop_event.wait(delay):
                    break
            frame = demo.frame(tick)
            while not self.stop_event.is_set():
                try:
                    queue.put(frame, timeout=0.1)
                    break
                except Full:
                    continue
            if tick % RATE == 0:
                with self.lock:
                    self.diag = Diagnostics(status="Симулятор", received=tick + 1, hz=RATE, fmt="C")

    def _live(self, queue, opt):
        with closing(Receiver(opt["host"], opt["fmt"])) as receiver:
            generation = 0
            while not self.stop_event.is_set():
                frame = receiver.poll()
                diag = replace(receiver.diag)
                with self.lock:
                    self.diag = diag
                    self.view.status = diag.status
                if generation != diag.reset:
                    generation = diag.reset
                    while not self.stop_event.is_set():
                        try:
                            queue.put("Потеря связи", timeout=0.1)
                            break
                        except Full:
                            continue
                if frame is not None:
                    try:
                        queue.put_nowait(frame)
                    except Full:
                        with self.lock:
                            self.view.dropped += 1

    def start_replay(self, session, speed=1):
        if not session["closed"]:
            raise ValueError("Завершите запись перед повтором")
        self._new(
            "replay", "Воспроизведение", session["track"], session["mode"] == "demo", session["id"]
        )
        self.replay = Player(self, session, speed)
        self.worker = Thread(target=self.replay.run, name="gt7-replay")
        self.worker.start()


class Player:
    def __init__(self, runtime, session, speed):
        self.rt = runtime
        self.sid = session["id"]
        self.duration = session["duration"]
        self.speed = speed
        self.wake = Event()
        self.lock = Lock()
        self.pos = 0.0
        self.paused = False
        self.seek_id = 0
        self.anchor = monotonic()

    def _position(self):
        extra = 0 if self.paused else (monotonic() - self.anchor) * self.speed
        return min(self.duration, max(0.0, self.pos + extra))

    def control(self, *, position=None, paused=None, speed=None):
        with self.lock:
            self.pos = (
                self._position() if position is None else min(self.duration, max(0, position))
            )
            self.anchor = monotonic()
            if position is not None:
                self.seek_id += 1
            if paused is not None:
                self.paused = paused
            if speed is not None:
                self.speed = max(0.25, min(16, speed))
            self.wake.set()

    def run(self):
        stream = None
        try:
            with closing(Archive(self.rt.folder)) as db:
                laps = {r["number"]: r for r in db.laps(self.sid)}
                complete = sorted((r for r in laps.values() if r["full"]), key=lambda r: r["ms"])
                ref = None
                for r in complete:
                    try:
                        ref = load_trace(db, db.session(self.sid), r)
                        break
                    except ValueError:
                        continue
                indexed_lap = None
                ticks = None
                generation = -1
                pending = current = None
                try:
                    while not self.rt.stop_event.is_set():
                        with self.lock:
                            self.wake.clear()
                            t = self._position()
                            if t >= self.duration:
                                self.paused, self.pos = True, self.duration
                            seek_id, paused = self.seek_id, self.paused
                        if seek_id != generation:
                            if stream:
                                stream.close()
                            generation = seek_id
                            row = db.db.execute(
                                "SELECT first FROM blocks WHERE sid=? AND first<=? ORDER BY first DESC LIMIT 1",
                                (self.sid, t),
                            ).fetchone()
                            stream = db.frames(sid=self.sid, after=row[0] if row else 0)
                            pending = next(stream, None)
                            current = None
                            with self.rt.lock:
                                self.rt._clear_charts()
                        while pending is not None and pending.t <= t + 1e-7:
                            current, pending = pending, next(stream, None)
                        if current:
                            lap = laps.get(current.lap)
                            if lap and indexed_lap != lap["id"]:
                                indexed_lap = lap["id"]
                                ticks = self.lap_index(db, indexed_lap)
                            measured = distance = 0.0
                            if lap and ticks is not None and len(ticks):
                                measured = float(np.interp(current.t, ticks[:, 0], ticks[:, 1]))
                                distance = float(np.interp(current.t, ticks[:, 0], ticks[:, 2]))
                            elapsed = (
                                current.clock_ms / 1000
                                if current.clock_ms is not None
                                else (measured if lap and lap["full"] else None)
                            )
                            delta = (
                                live_delta(ref, current, distance, elapsed)
                                if lap and lap["full"]
                                else None
                            )
                            self.rt.show_frame(
                                current,
                                elapsed=elapsed,
                                delta=delta,
                                distance=distance,
                                playhead=t,
                                paused=paused,
                                duration=self.duration,
                                status="Пауза" if paused else "Воспроизведение",
                            )
                        self.wake.wait(0.10 if paused else 0.025)
                finally:
                    if stream:
                        stream.close()
        except Exception as exc:
            self.rt._error(exc)
        finally:
            self.rt.update(mode="idle", status="Повтор остановлен")

    @staticmethod
    def lap_index(db, lid):
        samples = []
        prev = None
        moving_time = distance = 0.0
        for f in db.frames(lid=lid):
            if prev is not None and prev.active and f.active:
                moving_time += max(0.0, f.t - prev.t)
                distance += math.dist((f.x, f.y, f.z), (prev.x, prev.y, prev.z))
            samples.append((f.t, moving_time, distance))
            prev = f
        return np.asarray(samples)
