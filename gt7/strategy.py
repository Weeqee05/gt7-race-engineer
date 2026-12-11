"""Fuel and finish-time scenarios. Ranges express input variability, not confidence intervals."""

import math
import statistics
from dataclasses import dataclass


def spread(samples, manual, margin):
    clean = [float(x) for x in samples if x is not None and x > 0]
    center = manual if manual is not None else statistics.mean(clean) if clean else None
    if center is None or center <= 0:
        return None
    if manual is not None or len(clean) < 2:
        return center, center * (1 - margin), center * (1 + margin)
    return center, min(min(clean), center * (1 - margin)), max(max(clean), center * (1 + margin))


@dataclass(frozen=True)
class Plan:
    burn: float
    burn_range: tuple
    laps_left: float
    range_laps: tuple
    required: float
    range_required: tuple
    save_pct: float
    pit_lap: int | None
    seconds: float | None
    range_seconds: tuple | None
    feasible: bool
    extra: float
    pit_reachable: bool


def forecast(
    *,
    laps,
    current_lap,
    fuel,
    tank,
    burns,
    paces,
    stops,
    pit_seconds,
    manual_burn=None,
    manual_pace=None,
    margin=0.05,
):
    if (
        laps <= 0
        or current_lap < 1
        or fuel < 0
        or tank <= 0
        or fuel > tank
        or stops < 0
        or pit_seconds < 0
    ):
        raise ValueError("Проверьте число кругов, остаток и ёмкость бака")
    if not 0 < margin < 1:
        raise ValueError("Задайте погрешность от 1 до 99 %")
    b = spread(burns, manual_burn, margin)
    pace = spread(paces, manual_pace, margin)
    if b is None:
        raise ValueError("Для прогноза нужен расход полного круга или ручной ввод")
    rate, low, high = b
    need = rate * laps
    reserve = max(0, need - fuel)
    # laps is the remaining distance in lap equivalents, possibly fractional.
    fraction = laps - math.floor(laps)
    to_line = fraction if fraction > 1e-6 else 1
    safe_distance = fuel / high
    pit = None
    if safe_distance < laps:
        completed = max(0, math.floor(safe_distance - to_line + 1e-8))
        pit = current_lap + completed
    # The first stint can end only at a line crossing. Subsequent stints
    # between stops must cover whole laps. Fractional tank ranges do not add up.
    available_pits = max(0, math.ceil(laps - 1e-8) - 1)
    if stops == 0:
        possible = safe_distance + 1e-8 >= laps
    elif safe_distance + 1e-8 < to_line or stops > available_pits:
        possible = False
    else:
        first_stint = to_line + math.floor(max(0, safe_distance - to_line) + 1e-8)
        whole_tank = math.floor(tank / high + 1e-8)
        possible = whole_tank >= 1 and first_stint + stops * whole_tank + 1e-8 >= laps
    sec = pace[0] * laps + stops * pit_seconds if pace else None
    bounds = (
        (pace[1] * laps + stops * pit_seconds, pace[2] * laps + stops * pit_seconds)
        if pace
        else None
    )
    return Plan(
        rate,
        (low, high),
        fuel / rate,
        (fuel / high, fuel / low),
        need,
        (low * laps, high * laps),
        max(0, 100 * (1 - fuel / need)),
        pit,
        sec,
        bounds,
        possible,
        reserve,
        safe_distance + 1e-8 >= to_line,
    )
