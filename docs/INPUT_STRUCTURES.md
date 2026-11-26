# Input structures

MYCELIA reads two kinds of session:

- **USNEA sessions**, which describe themselves (`sessione.json`);
- **folders of CSV files** written by any other instrument, read with an
  *input structure*: a small JSON file that says what the files are.

After the import the two are the same thing: the same checks, review sheets,
campaigns, cache and nodes.

This page describes the format `mycelia-input-structure`, revision **1.0**.

## Where structures live

Structures are looked up by name, in this order:

1. the project's `structures/` folder (for that project only);
2. your own structures, in `structures/` next to the general settings
   (`~/Library/Application Support/MYCELIA/structures/` on macOS,
   `~/.config/mycelia/structures/` on Linux), for every project;
3. those that come with MYCELIA (`october_2026_recorder`).

The first structure of a given name wins. A file path ending in `.json` can
be given instead of a name.

When a session is imported, **the whole structure is copied into the
project** (`sessions.json`). Editing or deleting the structure later never
changes how that session reads; importing it again with a different
structure is a new import.

```
uv run mycelia structure list --project ~/MYCELIA/Garden
uv run mycelia structure check my_logger.json
uv run mycelia import ~/data/logger --structure my_logger
uv run mycelia import ~/data/logger --structure my_logger --project ~/MYCELIA/Garden --name garden_june
```

## An example

```json
{
  "format": "mycelia-input-structure",
  "revision": "1.0",
  "name": "garden_logger",
  "title": "Garden logger",
  "description": "One folder per plant; hourly files; two channels in mV.",
  "files": {"pattern": "*.csv", "recursive": true, "delimiter": ";", "decimal": ","},
  "recordings": {
    "split": "subfolder",
    "names": {"plant_a": "Monstera, leaf"},
    "roles": {"control": "inert substrate"}
  },
  "time": {"kind": "datetime", "column": "Date", "zone": "Europe/Rome"},
  "signal": {"columns": ["CH1", "CH2"], "unit": "mV", "combine": "difference"},
  "segments": {"pause_factor": 5},
  "environment": {
    "temperature_c": {"column": "Temp", "unit": "C"},
    "humidity_pct": {"column": "RH", "unit": "%"}
  },
  "instrument": {"name": "Garden logger 2", "gain": 8, "rate_sps": 10}
}
```

## The keys

Required: `format`, `revision`, `name`, `time`, `signal`. Everything else has
a default.

| Key | Meaning |
| --- | --- |
| `format` | Always `"mycelia-input-structure"`. |
| `revision` | `"1.0"`. A newer minor revision is read (what is not known is ignored); another major is refused. |
| `name` | Lower-case letters, digits, `_` and `-`; the file is usually `<name>.json`. |
| `title`, `description` | For people. The title is shown wherever the session's format is named. |

### `files`: which files, written how

| Key | Default | Meaning |
| --- | --- | --- |
| `pattern` | `"*.csv"` | Which files to read (shell-style pattern, case-sensitive). |
| `recursive` | `true` | Look in subfolders too. Hidden files and folders are never read. |
| `delimiter` | `","` | One character: `,` `;` a tab… |
| `decimal` | `"."` | `","` for numbers written `3,14`. |
| `encoding` | `"utf-8"` | Text encoding of the files. |
| `skip_rows` | `0` | Lines to skip before the header. |
| `comment` | none | A character that starts a comment line. |
| `header` | `true` | Without a header, columns are named `"1"`, `"2"`, … |

Files are read in name order and their rows put in time order, so hourly
files named by time need nothing more.

### `recordings`: how the files make recordings

| Key | Default | Meaning |
| --- | --- | --- |
| `split` | `"folder"` | `folder`: everything is one recording. `subfolder`: each first-level subfolder is one (files directly in the folder are left out, and said). `file`: each file is one. |
| `names` | `{}` | A name for a recording, by subfolder, by file (without suffix) or by signal column. Otherwise the subfolder, file or column name is used. |
| `roles` | `{}` | The role to *propose* for a recording, keyed the same way: `living specimen`, `shorted input`, `inert substrate`, `killed specimen`, `other`. Without one, *living specimen* is proposed. The review sheet always asks for confirmation. |
| `organism` | none | The organism's name, for the campaign proposal. |

With `"combine": "separate"` and several signal columns, each column becomes
a recording of its own, within each subfolder or file.

### `time`: when each sample was taken

| `kind` | Meaning | Other keys |
| --- | --- | --- |
| `unix` | Seconds since 1970 (or `unit`). | `column`, `unit` (`s`, `ms`, `us`, `ns`) |
| `elapsed` | A count kept by the instrument from a moment of its own. | `column`, `unit`; the wall clock from `wall_clock` or `start` |
| `datetime` | A date and time written as text. | `column`, `format` (Python `strptime` codes; ISO 8601 if absent), `zone` |
| `rate` | No time column: samples evenly spaced. | `rate_sps`, `start` |

- `zone` is an IANA name such as `Europe/Rome`. Times written without an
  offset are read in that zone; without `zone` they are read as UTC, and the
  import says so.
- `start` is an ISO 8601 date and time of the first sample (read in `zone`
  if it has no offset).
- `wall_clock` (for `elapsed`) is another column giving the wall-clock time:
  `{"column": "t", "kind": "unix", "unit": "s"}`, or `"kind": "datetime"`
  with `format` and `zone`. Its value at the first sample anchors the
  recording on the calendar.
- Without a wall clock, an `elapsed` recording counts from its first sample
  and the import says that its dates are not known.

**Why `elapsed` keeps the instrument's clock.** Analyses use differences of
times. An instrument's own clock (`timestamp_ns`, `millis()`) is regular;
moving it onto the calendar (adding about 1.8·10⁹ s) would round every
difference. So the nodes receive the instrument's seconds as they are, with
`clock = "node"` and `t0_unix` in the recording's meta; the plots and the
review sheet use the wall clock. Windows drawn on the plot are handed to the
nodes on the instrument's clock.

### `signal`: what is measured

| Key | Default | Meaning |
| --- | --- | --- |
| `columns` | — | The signal columns, by name… |
| `pattern` | — | …or a pattern matching them (case-insensitive), such as `"channel*"`. One of the two. |
| `unit` | `"uV"` | `V`, `mV`, `uV` (or `µV`), `nV`. Values are turned into µV. |
| `scale` | `1` | Multiplies the values before the unit is applied (for example `0.01` behind an amplifier of gain 100). |
| `combine` | `"separate"` | `separate`: one recording per column. `mean`: their average. `difference`: the first minus the second (exactly two columns). |

### `segments`: where a recording is cut

`pause_factor` (default 5): a pause longer than this many typical steps (the
median step) starts a new continuous stretch. These gaps are *deduced*:
nothing in the files declares them, and the checks say so.

### `environment`: environmental columns

Any of `temperature_c` (unit `C`, `°C`, `F`, `°F`, `K`), `humidity_pct`
(`%`), `pressure_hpa` (`hPa`, `mbar`, `Pa`, `kPa`), `light_lux` (`lux`,
`lx`), each `{"column": ..., "unit": ...}`. They are converted to °C, %, hPa
and lux and shown under the signal, aligned on the wall clock.

### `instrument`: what the instrument is

Free keys, handed to the nodes in the recording's meta (`instrument`). Some
are read: `rate_sps` (the *Configurations* check compares the measured rate
with it, within 2%), and `name`, `gain`, `rate_sps`, `filter`, `chopper`
(written in panel D of the *Noise figure* when no lines are given there).

## What the import does, and says

For each recording:

1. reads its files in name order; a file that cannot be read, or lacks a
   column, is left out with an error;
2. puts the rows in time order (a stable sort) and keeps the first of rows
   with the same time;
3. leaves out rows whose time or signal is missing or not a number, and
   counts them;
4. combines the signal columns and turns them into µV;
5. cuts the recording at pauses (`pause_factor`).

The checks that concern USNEA's hardware (values recomputed from raw codes,
quality bits) say *not applicable*; the others run as for a USNEA session.

## Unknown keys

A key the format does not have is ignored with a warning (with a note, for a
structure of a newer minor revision): a slip such as `"delimeter"` is said,
not silently applied.
