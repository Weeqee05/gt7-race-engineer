"""GT7 wire formats. Offsets and provenance: docs/protocol.md."""

import math
import struct
from dataclasses import dataclass

from Crypto.Cipher import Salsa20

FORMATS = {
    296: ("A", 0xDEADBEAF),
    316: ("B", 0xDEADBEEF),
    344: ("~", 0x55FABB4F),
    368: ("C", 0xDEADBEEF),
}
MAGIC = 0x47375330
KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
HEARTBEAT_PORT = 33739
TELEMETRY_PORT = 33740


class PacketError(ValueError):
    pass


@dataclass(slots=True, frozen=True)
class Frame:
    t: float  # seconds on the local monotonic session timeline
    raw: bytes  # complete decrypted packet, including unknown fields
    seq: int
    car: int
    lap: int
    total_laps: int
    best_ms: int
    last_ms: int
    clock_ms: int | None
    flags: int
    x: float
    y: float
    z: float
    kmh: float
    rpm: float
    shift: int
    limiter: int
    gear: int
    throttle: float
    brake: float
    fuel: float
    tank: float
    tyres: tuple
    wheels: tuple
    suspension: tuple
    steering: float | None
    race_position: int = -1
    race_size: int = -1

    @property
    def active(self):
        return bool(self.flags & 1) and not self.flags & 6 and self.lap > 0

    @property
    def fmt(self):
        return FORMATS[len(self.raw)][0]


def parse(raw: bytes, t: float) -> Frame:
    if len(raw) not in FORMATS or raw[:4] != b"0S7G":
        raise PacketError("Неизвестный формат или неверная сигнатура")
    x, y, z = struct.unpack_from("<3f", raw, 4)
    (rpm,) = struct.unpack_from("<f", raw, 0x3C)
    fuel, tank, speed = struct.unpack_from("<3f", raw, 0x44)
    tyres = struct.unpack_from("<4f", raw, 0x60)
    seq, lap, total, best, last = struct.unpack_from("<Ihhii", raw, 0x70)
    race_position, race_size = struct.unpack_from("<hh", raw, 0x84)
    shift, limit = struct.unpack_from("<HH", raw, 0x88)
    (flags,) = struct.unpack_from("<H", raw, 0x8E)
    gear, gas, brake = raw[0x90:0x93]
    wheels = struct.unpack_from("<4f", raw, 0xA4)
    springs = struct.unpack_from("<4f", raw, 0xC4)
    (car,) = struct.unpack_from("<i", raw, 0x124)
    steer = math.degrees(struct.unpack_from("<f", raw, 0x128)[0]) if len(raw) >= 316 else None
    clock = struct.unpack_from("<i", raw, 0x15C)[0] if len(raw) == 368 else -1
    if not all(
        map(
            math.isfinite,
            (t, x, y, z, rpm, fuel, tank, speed, *tyres, *wheels, *springs, steer or 0.0),
        )
    ):
        raise PacketError("Некорректные числовые данные")
    return Frame(
        t,
        raw,
        seq,
        car,
        lap,
        total,
        best,
        last,
        clock if clock >= 0 else None,
        flags,
        x,
        y,
        z,
        speed * 3.6,
        rpm,
        shift,
        limit,
        gear & 15,
        gas * 100 / 255,
        brake * 100 / 255,
        fuel,
        tank,
        tyres,
        wheels,
        tuple(v * 1000 for v in springs),
        steer,
        race_position,
        race_size,
    )


def decode(packet: bytes, t: float) -> Frame:
    if len(packet) not in FORMATS:
        raise PacketError("Неизвестная длина пакета")
    (seed,) = struct.unpack_from("<I", packet, 0x40)
    nonce = struct.pack("<II", seed ^ FORMATS[len(packet)][1], seed)
    return parse(Salsa20.new(key=KEY, nonce=nonce).decrypt(packet), t)


@dataclass(slots=True)
class Sequence:
    last: int | None = None
    missing: int = 0
    late: int = 0

    def accept(self, seq: int) -> bool:
        if self.last is not None:
            step = (seq - self.last) & 0xFFFFFFFF
            if step == 0 or step >= 0x80000000:
                self.late += 1
                return False
            self.missing += step - 1
        self.last = seq
        return True
