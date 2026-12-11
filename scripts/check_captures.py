"""Compare a local checkout of the reference captures with their published golden data."""

import argparse
import json
import math
from pathlib import Path

from gt7.protocol import decode


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, help="protocol/testdata из gt7-telemetry-collector")
    root = parser.parse_args().directory
    files = sorted(root.glob("packet*.bin"))
    if len(files) != 16:
        raise SystemExit("Для этой версии ожидаются 16 контрольных пакетов A и C")
    for file in files:
        f = decode(file.read_bytes(), 0.0)
        ref = json.loads((root / "golden" / (file.name + ".json")).read_text(encoding="utf-8"))
        pairs = [
            (f.car, "CarID"),
            (f.seq, "PackageID"),
            (f.kmh, "CarSpeed"),
            (f.lap, "CurrentLap"),
            (f.throttle, "Throttle"),
            (f.x, "PositionX"),
            (f.tyres[0], "TyreTempFL"),
            (f.suspension[3] / 1000, "SuspensionRR"),
        ]
        if f.fmt == "C":
            pairs += [(f.clock_ms, "CurrentLapTimeMs"), (math.radians(f.steering), "WheelRotation")]
        for value, key in pairs:
            if not math.isclose(value, ref[key], rel_tol=1e-5, abs_tol=1e-5):
                raise ValueError(f"{file.name}: {key} = {value}, ожидалось {ref[key]}")
    print(f"Совпали значения для {len(files)} зашифрованных пакетов A и C")


if __name__ == "__main__":
    main()
