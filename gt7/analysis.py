"""Spatial alignment of complete laps. Distances in metres, times in seconds."""

import math
from dataclasses import dataclass

import numpy as np

from .references import track_key

CHANNELS = {
    "speed": ("Скорость", "км/ч"),
    "brake": ("Тормоз", "%"),
    "gas": ("Газ", "%"),
    "accel": ("Продольное ускорение", "м/с²"),
    "gear": ("Передача", ""),
    "rpm": ("Обороты", "об/мин"),
    "delta": ("Разница времени", "с"),
    "line": ("Расхождение траекторий", "м"),
}
SECTORS = 6


def laptime(ms):
    if ms is None or ms < 0 or not math.isfinite(ms):
        return "—"
    minutes, rest = divmod(round(ms), 60000)
    return f"{minutes}:{rest // 1000:02}.{rest % 1000:03}"


def nearest_index(axis, values):
    right = np.clip(np.searchsorted(axis, values), 0, len(axis) - 1)
    left = np.maximum(0, right - 1)
    return np.where(abs(values - axis[left]) <= abs(axis[right] - values), left, right)


@dataclass(slots=True)
class Trace:
    session: int
    lid: int
    number: int
    mode: str
    car: int
    track: str
    distance: np.ndarray
    xyz: np.ndarray
    values: dict
    replay_times: np.ndarray

    @property
    def seconds(self):
        return self.values["time"][-1]

    @property
    def label(self):
        mode = {"reference": "Эталон", "qualifying": "Квалификация"}.get(self.mode, "PS5")
        return f"{mode} · заезд {self.session} · круг {self.number}"


def load_trace(db, session, lap):
    if not lap["full"]:
        raise ValueError("Для сравнения нужен полностью записанный круг")
    rows = []
    prev = None
    elapsed = 0.0
    for f in db.frames(lid=lap["id"]):
        if f.active or (
            session["mode"] == "reference" and f.clock_ms is not None and not f.flags & 6
        ):
            if prev is not None and prev.active:
                elapsed += max(0, f.t - prev.t)
            clock = f.clock_ms / 1000 if f.clock_ms is not None else elapsed
            rows.append((clock, f.x, f.y, f.z, f.kmh, f.brake, f.throttle, f.gear, f.rpm, f.t))
        prev = f
    if len(rows) < 12:
        raise ValueError("Недостаточно точек на круге")
    data = np.array(rows)
    xyz = data[:, 1:4]
    step = np.linalg.norm(np.diff(xyz, axis=0), axis=1)
    if np.max(step) > 100 or np.linalg.norm(xyz[0] - xyz[-1]) > 100:
        raise ValueError("Разрыв траектории у линии старта или внутри круга")
    # Complete the short unsampled interval across the timing line.
    duration = lap["ms"] / 1000
    times = np.maximum.accumulate(data[:, 0] - data[0, 0])
    if times[-1] <= 0 or abs(times[-1] - duration) > max(1, 0.04 * duration):
        raise ValueError("Время записи расходится с таймером игры")
    data[:, 0] = np.minimum(times, duration)
    end = data[0].copy()
    end[0] = duration
    end[-1] = data[-1, -1]
    data = np.vstack((data, end))
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(data[:, 1:4], axis=0), axis=1))]
    if s[-1] < 100:
        raise ValueError("Слишком короткая траектория")
    # Keep the time of departure at a repeated position, so stops cost time.
    moving = np.r_[np.diff(s) > 1e-5, True]
    grid = np.linspace(0, s[-1], min(1801, max(101, math.ceil(s[-1] / 2))))
    cols = np.column_stack([np.interp(grid, s[moving], col[moving]) for col in data[:, :-1].T])
    replay_times = data[moving, -1][nearest_index(s[moving], grid)]
    replay_times[0] = data[0, -1]
    cols[0, 0] = 0
    cols[-1, 0] = duration
    # Smooth the finite difference over ~12 m; distance-domain derivative v*dv/ds.
    v = cols[:, 4] / 3.6
    half = max(1, round(6 / grid[1]))
    smoothed = np.convolve(
        np.pad(v, half, mode="edge"), np.ones(2 * half + 1) / (2 * half + 1), mode="valid"
    )
    values = dict(
        time=cols[:, 0],
        speed=cols[:, 4],
        brake=cols[:, 5],
        gas=cols[:, 6],
        gear=np.rint(cols[:, 7]),
        rpm=cols[:, 8],
        accel=smoothed * np.gradient(smoothed, grid),
    )
    return Trace(
        session["id"],
        lap["id"],
        lap["number"],
        session["mode"],
        session["car"],
        session["track"],
        grid,
        cols[:, 1:4],
        values,
        replay_times,
    )


def project(ref, xyz, guesses, window):
    """Project onto nearby 3D reference segments; the progress window disambiguates crossings."""
    indexes = np.clip(guesses[:, None] + np.arange(-window, window + 1), 0, len(ref.xyz) - 2)
    a = ref.xyz[indexes]
    segment = ref.xyz[indexes + 1] - a
    offset = xyz[:, None, :] - a
    u = np.clip(
        np.sum(offset * segment, axis=2) / np.maximum(1e-9, np.sum(segment**2, axis=2)), 0, 1
    )
    squared = np.sum((offset - u[:, :, None] * segment) ** 2, axis=2)
    best = np.argmin(squared, axis=1)
    k = np.arange(len(xyz))
    start = indexes[k, best]
    return (
        ref.distance[start] + u[k, best] * (ref.distance[start + 1] - ref.distance[start]),
        np.sqrt(squared[k, best]),
    )


def live_delta(ref, frame, distance, elapsed):
    if ref is None or elapsed is None or not frame.active:
        return None
    length = ref.distance[-1]
    guess = min(len(ref.xyz) - 1, round(distance / length * (len(ref.xyz) - 1)))
    along, separation = project(
        ref, np.array([[frame.x, frame.y, frame.z]]), np.array([guess]), max(8, len(ref.xyz) // 20)
    )
    if separation[0] > 18 or distance > length * 1.12:
        return None
    return elapsed - float(np.interp(along[0], ref.distance, ref.values["time"]))


def align(ref, lap):
    if (
        ref.car != lap.car
        or (
            ref.mode != lap.mode and not {ref.mode, lap.mode} <= {"live", "reference", "qualifying"}
        )
        or (ref.track and lap.track and track_key(ref.track) != track_key(lap.track))
    ):
        raise ValueError("Выберите один режим, автомобиль и трассу")
    if not 0.88 <= lap.distance[-1] / ref.distance[-1] <= 1.12:
        raise ValueError("Длины кругов несовместимы")
    guesses = np.rint(lap.distance / lap.distance[-1] * (len(ref.distance) - 1)).astype(int)
    positions, errors = project(ref, lap.xyz, guesses, max(12, len(ref.xyz) // 25))
    if (
        np.percentile(errors, 95) > 18
        or errors.max() > 45
        or positions[0] > 35
        or positions[-1] < ref.distance[-1] - 35
        or np.max(np.maximum.accumulate(positions) - positions) > 35
    ):
        raise ValueError("Геометрия или направление кругов различаются")
    positions = np.maximum.accumulate(positions)
    positions[0], positions[-1] = 0, ref.distance[-1]
    keep = np.r_[np.diff(positions) > 1e-6, True]

    def resample(values):
        return np.interp(ref.distance, positions[keep], values[keep])

    aligned = {name: resample(v) for name, v in lap.values.items()}
    aligned["gear"] = np.rint(aligned["gear"])
    aligned["time"][0], aligned["time"][-1] = 0, lap.seconds
    aligned["delta"] = aligned["time"] - ref.values["time"]
    aligned["line"] = resample(errors)
    aligned["xyz"] = np.column_stack([resample(axis) for axis in lap.xyz.T])
    aligned["replay_t"] = lap.replay_times[keep][nearest_index(positions[keep], ref.distance)]
    aligned["replay_t"][0] = lap.replay_times[0]
    return aligned


@dataclass(frozen=True)
class Section:
    title: str
    start: float
    end: float
    apex: float | None = None


def corners(ref):
    """Find sustained changes of heading on the reference line, including chicanes."""
    grid = ref.distance
    radius = max(2, round(14 / grid[1]))
    xy = ref.xyz[:, [0, 2]]
    padded = np.pad(xy, ((radius, radius), (0, 0)), mode="edge")
    entering = xy - padded[: -2 * radius]
    leaving = padded[2 * radius :] - xy
    cross = entering[:, 0] * leaving[:, 1] - entering[:, 1] * leaving[:, 0]
    bend = np.arctan2(cross, np.sum(entering * leaving, axis=1))
    direction = np.where(abs(bend) >= math.radians(8), np.sign(bend), 0)
    edges = np.r_[0, np.flatnonzero(np.diff(direction)) + 1, len(grid)]
    apices = []
    for a, b in zip(edges, edges[1:]):
        if direction[a] and grid[b - 1] - grid[a] >= 15:
            idx = int(a + np.argmin(ref.values["speed"][a:b]))
            apices.append(float(grid[idx]))
    result = []
    for i, apex in enumerate(apices):
        left = (apices[i - 1] + apex) / 2 if i else 0.0
        right = (apices[i + 1] + apex) / 2 if i + 1 < len(apices) else grid[-1]
        result.append(
            Section(
                f"Поворот {i + 1} · {apex:.0f} м",
                max(left, apex - 110),
                min(right, apex + 85),
                apex,
            )
        )
    return result


@dataclass
class Comparison:
    ref: Trace
    laps: list
    aligned: list
    bounds: np.ndarray
    splits: np.ndarray
    potential: float
    regions: list[Section]

    def sector_metrics(self, i, sector):
        section = self.regions[sector]
        lo, hi = section.start, section.end
        v = self.aligned[i]
        grid = self.ref.distance
        in_sector = (grid >= lo) & (grid <= hi)

        def onset(channel, threshold, entry):
            edges = np.flatnonzero((channel[1:] >= threshold) & (channel[:-1] < threshold)) + 1
            edges = edges[in_sector[edges]]
            if section.apex is not None:
                if entry:
                    edges = edges[grid[edges] <= section.apex][-1:]
                else:
                    edges = edges[grid[edges] >= section.apex - 12]
            return float(grid[edges[0]]) if len(edges) else None

        t0, t1 = np.interp([lo, hi], grid, v["time"])
        apex_t = np.interp(section.apex, grid, v["time"]) if section.apex is not None else None
        exit_speed = np.interp(hi, grid, v["speed"])
        return dict(
            time=t1 - t0,
            minimum=v["speed"][in_sector].min(),
            exit_speed=exit_speed,
            exit_time=t1 - apex_t if apex_t is not None else None,
            brake=onset(v["brake"], 12, True),
            gas=onset(v["gas"], 55, False),
            line=np.sqrt(np.mean(v["line"][in_sector] ** 2)),
        )

    def advice(self, i):
        diff = self.splits[i] - self.splits[0]
        worst = int(np.argmax(diff))
        if diff[worst] < 0.05:
            return ["На измеренных участках нет потерь от 0,05 с относительно эталона."]
        lo, hi = self.bounds[worst : worst + 2]
        notes = [
            f"Участок {worst + 1} ({lo:.0f}–{hi:.0f} м). Потеря {diff[worst]:.2f} с к эталону."
        ]
        delta = self.aligned[i]["delta"]
        ranked = []
        for j, section in enumerate(self.regions[SECTORS:], SECTORS):
            before, after = np.interp([section.start, section.end], self.ref.distance, delta)
            ranked.append((after - before, j))
        if ranked and max(ranked)[0] >= 0.05:
            loss, worst = max(ranked)
            notes.append(f"{self.regions[worst].title}. Потеря от входа до выхода {loss:.2f} с.")
        current = self.sector_metrics(i, worst)
        best = self.sector_metrics(0, worst)
        if current["exit_time"] is not None:
            exit_gap = current["exit_time"] - best["exit_time"]
            notes.append(
                f"От точки минимальной скорости эталона до выхода разница {exit_gap:+.2f} с. "
                f"Скорость на выходе {current['exit_speed']:.0f} против {best['exit_speed']:.0f} км/ч."
            )
        for key, action in (("brake", "Торможение"), ("gas", "Открытие газа")):
            x, y = current[key], best[key]
            if x is not None and y is not None and 3 <= abs(x - y) <= 100:
                where = "раньше" if x < y else "позже"
                notes.append(f"{action} на {abs(x - y):.0f} м {where}. Ориентир эталона {y:.0f} м.")
        gap = best["minimum"] - current["minimum"]
        notes.append(
            f"Минимальная скорость {current['minimum']:.0f} км/ч, на эталоне {best['minimum']:.0f} км/ч."
        )
        if gap > 2:
            notes.append("Сравните отпускание тормоза перед точкой минимальной скорости.")
        if current["line"] >= 0.7:
            notes.append(
                f"Среднеквадратичное отклонение траектории {current['line']:.1f} м. Сверьте линию на карте."
            )
        return notes


def compare(traces, *, reference=None):
    if not traces:
        raise ValueError("Выберите хотя бы один полный круг")
    laps = sorted(traces, key=lambda l: l.seconds)
    if reference is None:
        ref = next((lap for lap in laps if lap.mode == "reference"), laps[0])
    else:
        ref = next((lap for lap in laps if lap.lid == reference), None)
        if ref is None:
            raise ValueError("Закреплённого круга нет в сравнении.")
    laps = [ref, *(lap for lap in laps if lap is not ref)]
    aligned = [
        dict(
            ref.values,
            delta=np.zeros_like(ref.distance),
            line=np.zeros_like(ref.distance),
            xyz=ref.xyz,
            replay_t=ref.replay_times,
        )
    ]
    aligned.extend(align(ref, lap) for lap in laps[1:])
    bounds = np.linspace(0, ref.distance[-1], SECTORS + 1)
    splits = np.array([np.diff(np.interp(bounds, ref.distance, a["time"])) for a in aligned])
    regions = [
        Section(f"Участок {j + 1}", lo, hi) for j, (lo, hi) in enumerate(zip(bounds, bounds[1:]))
    ]
    return Comparison(
        ref,
        laps,
        aligned,
        bounds,
        splits,
        float(np.min(splits, axis=0).sum()),
        regions + corners(ref),
    )
