"""The monitoring station's files, for the tests: the reference day, or made up.

The reference day is two hours of 1 December 2025 as the station wrote them
(``tests/regression/station``). Made-up days follow the same layout, with
the clocks the tests need.
"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

import numpy as np

ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "regression"
    / "station"
    / "station_2025-12-01.tar.xz"
)

STEP_V = 2.5 / 2**31


def reference_week(target: Path) -> Path:
    """Unpack the reference day; the week folder that holds it."""
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(target, filter="data")
    return target / "01_week"


def write_day(
    week: Path,
    date: str,
    clock_start_s: float,
    offset_s: float | None,
    hours: float = 1.0,
    rate: float = 5.0,
    channels: int = 4,
    file_time: str = "00-00-00",
    seed: int = 0,
) -> Path:
    """A day folder: samples on the logger's clock, and the environment.

    ``offset_s`` is the wall clock minus the logger's clock; ``None`` writes
    no environmental line (the time must then come from the file name).
    """
    day = week / date
    day.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = int(hours * 3600 * rate)
    clock_ns = (clock_start_s * 1e9 + np.arange(n) * 1e9 / rate).astype(np.int64)
    values = np.round(rng.normal(0.01, 0.002, (n, channels)) / STEP_V) * STEP_V
    header = "timestamp_ns," + ",".join(f"channel_{c}" for c in range(channels))
    lines = [header] + [
        f"{t}," + ",".join(repr(float(v)) for v in row)
        for t, row in zip(clock_ns, values, strict=True)
    ]
    (day / f"data_{file_time}.csv").write_text("\n".join(lines) + "\n")
    if offset_s is not None:
        with (day / f"ENV_{date}.jsonl").open("w") as out:
            for k in range(int(hours * 60)):
                recv = clock_start_s + 30 + 60 * k
                out.write(
                    json.dumps(
                        {
                            "sensor": "ENV",
                            "epoch": int(recv + offset_s),
                            "data": {
                                "temperature_C": 5 + k / 60,
                                "pressure_hPa": 984.0,
                                "humidity_%": 60.0,
                                "lux": 0,
                            },
                            "_recv_ns": int(recv * 1e9),
                        }
                    )
                    + "\n"
                )
    return day


def days_with_environment(week: Path, days: int = 3, rate: float = 1.0) -> Path:
    """Whole days in a row, four channels and the environment every minute.

    Made up (noise, a temperature that climbs through each day): long enough
    for the environment nodes to test something, quick to write and import.
    """
    offset = 1_764_424_920.0
    for k in range(days):
        write_day(
            week,
            f"2025-12-{k + 2:02d}",
            1000.0 + k * 86400,
            offset,
            hours=24.0,
            rate=rate,
            seed=k,
        )
    return week
