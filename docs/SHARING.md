# Open packages

An *open package* holds recordings so that anyone can read them, with or
without MYCELIA. Whoever receives one needs neither the instrument that made
the recordings nor the input structure that read them: the signals are in
microvolts, the times in UTC, every table is plain CSV, and every file is
described in words (`README.md`) and for machines (`croissant.json`).

MYCELIA writes a package with **Share…** in the Data section, a guided
window that asks one thing per step (what to share, the organisms, the
authors and licence, the place, the names and notes, the files) and shows
everything that will leave before writing it; or from the command line:

```
mycelia organism list --project PROJECT          # what is still to describe
mycelia share texts --project PROJECT --template texts.json
mycelia share create --project PROJECT --out PACKAGE --title "…" --author "Name"
mycelia share verify PACKAGE
```

and reads one back with **Import a package…** (its `.zip`, or
`mycelia-package.json` in its folder), **Import session…** (its folder), or
`mycelia import PACKAGE --project PROJECT` (either). A `.zip` is unpacked
into the project's `received/` folder first.

## What the person sharing decides

* **The licence**: CC BY 4.0 (anyone may use the data, crediting the
  authors; the default) or CC0 1.0 (anyone may use them, with no condition).
* **The place**: not shared (the default), in words only (a region or a
  country), to about 10 km (coordinates to 0.1°), to about 1 km (0.01°), or
  exactly.
* **Every name and note**: `mycelia share texts` lists each one with its key:
  session names, organism names, electrode positions, the organisms'
  descriptions, the review sheets' notes and reasons, the reasons of excluded
  windows. A file `{key: text}` given to `create --texts` changes them; an
  empty text removes a note and gives a neutral name (`session 1`,
  `organism 1`) to a name.
* **The original files**: only with `--with-originals`, and then *as they
  are*: the names and notes in them are not changed. With them come the
  input structure MYCELIA read them with, so that the conversion can be
  checked.
* **The format of the signals**: CSV (opens anywhere, the default), Parquet
  (compact, typed), or both.

## What must be described

For every campaign whose recordings leave (`mycelia organism`, or *Describe
the organism…* in a campaign of the Data section):

* what it is: a fungus, a plant, a lichen, a protist, a bacterium, an animal,
  another organism, or *none* for a control;
* for an organism, its scientific name, or *not identified yet* with a
  description;
* what the electrodes are made of, and where and how they touch it (for a
  control: what the input is).

Its common name, substrate, origin, conditions and notes are welcome and
never required.

## The files

| File | What it holds |
|---|---|
| `README.md` | Everything below, in words, with how to cite the data. |
| `LICENSE.txt` | The licence and what it allows. |
| `croissant.json` | The description for machines: [Croissant 1.1](https://docs.mlcommons.org/croissant/docs/croissant-spec-1.1.html), JSON-LD on Schema.org, with the SHA-256 of every file and the type and meaning of every column. |
| `SHA256SUMS` | The SHA-256 of every other file, as `sha256sum` writes it: `sha256sum -c SHA256SUMS` (Linux) or `shasum -a 256 -c SHA256SUMS` (macOS) checks them. |
| `mycelia-package.json` | Lets MYCELIA open the package (`"format": "mycelia-package"`, revision 1.0). Nobody else needs it. |
| `signals/<session>/node_NN.csv` | One recording: `t_unix` (seconds since 1970-01-01 UTC), `time_utc` (the same, ISO 8601), `value_uv` (microvolts), `segment` (the continuous stretch, from 1), and `t_clock` (seconds on the instrument's own clock) when the instrument counted time itself. `.parquet` the same, `time_utc` as a timestamp. |
| `environment/<session>/node_NN.csv` | Environmental readings: `t_unix`, `time_utc`, `temperature_c`, `humidity_pct`, `pressure_hpa`, `light_lux` (empty where a sensor is missing). |
| `sessions.csv` | Each session: span, recordings, environmental nodes, the original format in words. |
| `recordings.csv` | Each recording (`<session>/node_NN`): session, node, organism, position, span, samples, segments, rate, unit, clock, files, and what the instrument says of how it recorded (`instrument`, JSON). Device addresses are left out. |
| `segments.csv` | Each continuous stretch: start and end (UTC and `t_unix`), rows, rate, and why it begins (`after`: `start`, `reboot`, `gap`…). |
| `organisms.csv` | Each organism's description, as above. |
| `annotations.csv` | Judgements, not measurements: each recording's `role`, `transient_s` (seconds of settling to leave out at the start) and `note`, each with who decided it (`checks` or `person`), the checks' evidence, the person's reason, when, the review sheet's version, and when it was confirmed. |
| `excluded_windows.csv` | The windows to leave out, with their reason and who decided them. |
| `environment.csv` | The environmental nodes of each session. |
| `provenance/<session>/` | Only if asked: the original files (`files/`) and `input_structure.json`. |

## Reading a package back

MYCELIA first checks every file against `SHA256SUMS`: a package that changed
since it was written is refused, naming the files. Each session is then
imported under its name in the package (a session of the same name from
elsewhere is refused: rename one). The signals, segments and the
instrument's notes are read as they are. The judgements of `annotations.csv`
and `excluded_windows.csv` are *proposed* in the new review sheets, each
saying who decided it and when (*as in the shared package, decided by a
person on …*): confirm them, or decide otherwise. The organisms' descriptions
fill those the project does not have yet; a description already written is
kept.
