# The monitoring station's reference day

`station_2025-12-01.tar.xz` holds the first two hours of 1 December 2025 as
the station before USNEA wrote them: `01_week/2025-12-01/` with
`data_00-00-00.csv` (logger's monotonic clock in nanoseconds, four
channels in volts), `ENV_2025-12-01.jsonl` (environmental readings with
their arrival on the same clock) and `misc_2025-12-01.jsonl`.

It is used by `tests/test_station.py` and `tests/test_library_station.py`
to read the station's files exactly as they are. The station's own numbers
are not compared: every script is reviewed and corrected as it becomes a
node (decision of 30 November 2026).
