"""The monitoring station's files, for the tests: the reference day, or made up.

The reference day is two hours of 1 December 2025 as the station wrote them
(``tests/regression/station``). Made-up days follow the same layout, with
the clocks the tests need.
"""

from __future__ import annotations

import json
import tarfile
from collections.abc import Callable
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
    spread: Callable[[np.ndarray], np.ndarray] | None = None,
    weather: Callable[[float], dict[str, float]] | None = None,
) -> Path:
    """A day folder: samples on the logger's clock, and the environment.

    ``offset_s`` is the wall clock minus the logger's clock; ``None`` writes
    no environmental line (the time must then come from the file name).
    ``spread`` scales the noise at each wall-clock instant, ``weather`` gives
    the readings at one (both made up, for a rhythm to find).
    """
    day = week / date
    day.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = int(hours * 3600 * rate)
    clock_ns = (clock_start_s * 1e9 + np.arange(n) * 1e9 / rate).astype(np.int64)
    noise = rng.normal(0.0, 0.002, (n, channels))
    if spread is not None:
        wall = clock_ns / 1e9 + (offset_s or 0.0)
        noise *= spread(wall)[:, None]
    values = np.round((0.01 + noise) / STEP_V) * STEP_V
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
                            "data": (
                                weather(recv + offset_s)
                                if weather is not None
                                else {
                                    "temperature_C": 5 + k / 60,
                                    "pressure_hPa": 984.0,
                                    "humidity_%": 60.0,
                                    "lux": 0,
                                }
                            ),
                            "_recv_ns": int(recv * 1e9),
                        }
                    )
                    + "\n"
                )
    return day


DAY_S = 86400.0


def daily_spread(wall: np.ndarray) -> np.ndarray:
    """Noise that swells by day and calms by night: a rhythm of 24 h."""
    return 1.0 + 0.6 * np.sin(2 * np.pi * (wall - 6 * 3600) / DAY_S)


def daily_weather(wall: float) -> dict[str, float]:
    """Light from 7 to 19 h (UTC), warmth after noon, damp at night."""
    hour = (wall % DAY_S) / 3600
    angle = 2 * np.pi * (wall - 9 * 3600) / DAY_S
    return {
        "temperature_C": round(12 + 5 * float(np.sin(angle)), 2),
        "pressure_hPa": round(
            984 + 3 * float(np.sin(2 * np.pi * wall / 4.3 / DAY_S)), 2
        ),
        "humidity_%": round(70 - 15 * float(np.sin(angle)), 1),
        "lux": 400.0 if 7 <= hour < 19 else 0.0,
    }


def days_with_environment(week: Path, days: int = 3, rate: float = 1.0) -> Path:
    """Whole days in a row, four channels and the environment every minute.

    Made up: noise whose size follows the day, light, warmth and damp that
    follow it too. Long enough for the environment and rhythm nodes to test
    something, quick to write and import.
    """
    offset = 1_764_424_920.0
    for k in range(days):
        day = k + 2
        write_day(
            week,
            f"2025-12-{day:02d}" if day <= 31 else f"2026-01-{day - 31:02d}",
            1000.0 + k * DAY_S,
            offset,
            hours=24.0,
            rate=rate,
            seed=k,
            spread=daily_spread,
            weather=daily_weather,
        )
    return week
