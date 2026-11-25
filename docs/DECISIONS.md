# Decisions

A record of the decisions that shape MYCELIA, newest first. The full reasoning
lives in the design document (*MYCELIA — documento di progetto*); this file
keeps the outcome next to the code it governs.

| Date | Decision | Consequence in the code |
| --- | --- | --- |
| 2026-11-25 | Stage 4b.4 is split in two: 4b.4a the five figure nodes and their style, 4b.4b sections, Report, key numbers and the October patch rebuilt. The provisional October nodes are removed in stage 4c, when the CSV importer reads the October folders. | Until then the October analysis runs in the program through the provisional nodes, and on library nodes in the tests. |
| 2026-11-25 | Every analysis node will get an optional `section` output (4b.4b); the Report node writes British English by default, Italian on request, through the translation system. | Decided with the user before 4b.4. |
| 2026-11-25 | Figures are drawn with matplotlib's object interface in the worker and saved as PNG (300 dpi by default) plus SVG, with no software version, date or random identifier in the files. | `Figure.alternates` carries the SVG; the same data give the same bytes in the same environment, and a test checks it. |
| 2026-11-25 | What the October figures hard-coded (names of the recordings, organism and place in the footer, the instrument's specifications, the amplitudes of panel C) comes from the data or from parameters. | Labels and provenance from the meta; references and the instrument's lines as `label = value` parameters. The rebuilt October patch (4b.4b) sets them to the October values. |
| 2026-11-25 | Sentences in figures follow the data and say what a comparison excludes ("does not come from the electronics", "not the same population"), never an origin. | Consistent with `origin.exclusion`. |
| 2026-11-25 | Tables carry a meta (`label`, `role`, and what a later node needs, such as the expected scatter of the hourly slopes or the spectrogram's window). | `Table.meta`, stored in the descriptor; old descriptors read with an empty meta. |
| 2026-11-25 | `decimation.envelope` is checked on what is drawn: a reduced trace must keep the minimum and the maximum of the data, or the node stops. | `figures/_style.check_envelope`, used by every trace. |
| 2026-11-25 | Figure nodes compare what each panel is drawn from with the October scripts, not the images. | Pixels change with fonts, library versions and the new labels; the data behind them do not. |
| 2026-11-25 | The instrument's configuration from the USNEA manifest (gain, rate, filter, chopper) is not yet in a recording's meta. | To be added with the importers (4c); panel D of the noise figure then fills itself. |
| 2026-11-25 | The methods for events, pulses and their tests live in `mycelia_sdk.events`; the checks every comparison makes (hours, discarded hours, control role, power) in `mycelia_sdk.comparison`. | Event, statistics and origin nodes share them across packages, which may not import one another. |
| 2026-11-25 | Event measures are kept at full precision; October rounded them before taking medians. | Medians move by less than the rounding step; every rounded field is checked against the script. |
| 2026-11-25 | The scan's suggested window is chosen on sigma rounded to the nanovolt, as October chose it. | Ties are broken as the reference broke them. |
| 2026-11-25 | Raw counts are compared only at the same threshold (*Rate comparison* stops otherwise); counts at different thresholds go through *Counts at a common amplitude*. | `threshold.common` applied as a block, overridable with a reason. |
| 2026-11-25 | Origin nodes need a control as reference (shorted input, inert substrate, killed specimen, environment) and their verdicts state what they exclude, never that a signal is biological. | `origin.exclusion` applied as a block in the polarity and duration comparisons. |
| 2026-11-25 | The drift test's power check uses pulses confined to the most restless quarter of a drifting recording; with October's weaker link (pulses only more frequent where the drift is faster) it gave p = 0.05 even at their true places. On pulses found with a local threshold a negative is *inconclusive*. | A negative excludes a strong link only; a test checks that the October finding still holds. |
| 2026-11-25 | *Level changes* places an event where the change between windows peaks, about one window before the jump, as October did; short windows measure best. | Documented on the node page; its power check runs at 5 s. |
| 2026-11-25 | *Short pulses* gains a fixed threshold in microvolts (October imposed one only to clean). | Counts at the same amplitude become possible for any pair of recordings. |
| 2026-11-25 | The `segments.declared` guardrail is not yet applied by the analysis nodes; October recordings have one segment each. | To be applied together with running a node segment by segment, before stage 5. |
| 2026-11-25 | The October numerical methods live in `mycelia_sdk.methods`, ported operation for operation. | Library nodes run without MYCELIA; bit-for-bit identity with the scripts is tested. |
| 2026-11-25 | The October "Allan" curve is kept as it was (robust adjacent-window medians, drift removed) and documented as an Allan-type deviation, not the textbook one. | The reference numbers depend on it; the node page says what it computes. |
| 2026-11-25 | Discarding hours from a shorted input is not required to match the specimen: the `transient.same` warning applies only between recordings that both have electrodes. | A shorted input has nothing to settle (the October scripts' own reasoning). |
| 2026-11-25 | Nodes with a verdict run their power check with the test (switchable); a negative verdict without it is *inconclusive*. | The regression switches it off for speed and checks the *inconclusive* outcome. |
| 2026-11-25 | The format inspection of `ispeziona.py` (unit recognised from the typical value) belongs to the CSV importer of stage 4c; its row counts are already checked by the test reader. | A `Recording` is in µV by contract: there is nothing left to inspect. |
| 2026-11-25 | A spectrogram travels as a long table (time, frequency, density, rows averaged). | Exact in Arrow, drawable later in Results, no new pin type. |
| 2026-11-24 | Stage 4b in four deliveries: 4b.1 types, guardrails, inputs; 4b.2 quality and noise; 4b.3 events, pulses, statistics; 4b.4 figures, report, October patch on library nodes. | One patch each, each tested. |
| 2026-11-24 | Analysis nodes produce data (curves, spectra, events, tables); figures are separate nodes. | Results can draw them interactively; raster images stay files on disk (Enrico's request). |
| 2026-11-24 | Importers (USNEA and a CSV described by a mapping, per project or default) come right after 4b, as stage 4c. | Until then the October recordings are read only in tests, and the provisional October nodes stay in the program. |
| 2026-11-24 | A recording's time is `t` on a named clock (`unix` or `node`), never shifted onto another clock. | Shifting 1.79e9-second times rounds every difference; October numbers must stay identical. |
| 2026-11-24 | Guardrail overrides live in the patch's existing `overrides` list (no format change) and enter the fingerprint only when present. | Existing fingerprints and caches stay valid. |
| 2026-11-24 | Sessions reach nodes prepared by the engine in the kit's format, keyed by a token of file fingerprints and sheet versions. | Nodes run in environments without MYCELIA; a moved project keeps its cache. |
| 2026-11-24 | Stage 4 is split: 4a the editor and the Library on the provisional nodes, 4b the library nodes and the guardrails. | Patches 0008 and 0009; each testable on its own. |
| 2026-11-24 | The node editor is MYCELIA's own, on Qt's graphics view, with no third-party node library. | Our palette, accessibility and patch format; `gui/patch/`. |
| 2026-11-24 | Every edit is a pure function on the immutable patch; the canvas only draws the patch and turns gestures into edits. | `engine/editing.py` is tested without a window; undo keeps whole patches. |
| 2026-11-24 | A link into an input that takes one link replaces the old one; picking up an input's link moves it. | As in other node editors; the plan still refuses two links. |
| 2026-11-24 | Comment frames are stored in the patch's `view`, never in what it computes. | No change to `mycelia-patch` 1.0; fingerprints unaffected. |
| 2026-11-24 | Exit criterion of 4a checked by building `analisi_completa` in the editor and comparing every fingerprint with the bundled patch's. | Same fingerprints mean the same computation; the bundled patch's numbers are already checked against October. |
| 2026-11-24 | Autosave every 30 s and before each run, in `patches/.recovery/`, never over the patch's own file. | Recovery offered when the project opens. |
| 2026-11-24 | MYCELIA's own palette: warm paper and ink in light, humus in dark, the violet of *Laccaria amethystina* as the only accent; status colours always come with a shape and a word. | `gui/theme.py`, `gui/icons.py`; the October chart colours stay for data series. |
| 2026-11-24 | Inter is bundled with the program: four static weights, 1.7 MB (not the 300 kB first estimated). | `gui/resources/fonts/`, licence alongside. |
| 2026-11-24 | The interface runs no analysis until the Patch section (stage 4); until then `mycelia run` does. | Results only reads `results/`. |
| 2026-11-24 | The outcome of an import is kept as `reviews/<session>/import.json` (`mycelia-import` 1.0). | Checks and notices show without re-reading the session; added to `revisions.KNOWN`. |
| 2026-11-24 | A linked session is reopened from the Parquet cache plus its small files; a session whose files changed is not shown until it is imported again. | `reopen_session`, `Project.open_session`, `Project.verify_session`. |
| 2026-11-24 | General settings live in one JSON file outside projects, shared by the interface and the command line; `MYCELIA_SETTINGS` overrides its place. | `mycelia.core.settings`; tests never touch the user's file. |
| 2026-11-24 | The interface is written in British English, with every text translatable. | `QCoreApplication.translate` throughout; `gui/translations/`. |
| 2026-11-23 | Stage 2 proves the engine with provisional nodes that run the October scripts unchanged (path A); stage 4 replaces them with library nodes held to the same numbers. | `mycelia.library.october`, scripts verbatim in `_scripts/`; `tests/test_october.py`. |
| 2026-11-23 | "Identical numbers" means the key-number table equal character by character and every JSON value equal except its time stamp, floats to a relative 1e-12. | The same script under another SciPy release changed one p-value in its sixteenth digit. |
| 2026-11-23 | The October recordings travel as a 4 MB archive in a separate commit; without it the regression test is skipped. | `tests/regression/october/recordings.tar.xz`. |
| 2026-11-23 | The old-format folder is only *named* by a provisional node (`recording_folder`); the October scripts read it themselves. No reader of the old format enters the program. | Consistent with decision 5 of the design document. |
| 2026-11-23 | Declarations are read with `ast`, never by importing; `NODE` must be a literal. | The engine lists and fingerprints nodes whose packages it does not have. |
| 2026-11-23 | A node in a folder with `__init__.py` is fingerprinted with its whole package, and may import its helpers relatively. | `plan.code_fingerprint`, `mycelia_sdk.loader`. |
| 2026-11-23 | `source` parameters: the content of the file or folder enters the fingerprint. | Changed data make every result downstream stale. |
| 2026-11-23 | Optional NODE key `example`: a function returning inputs and parameters, run by `mycelia node check`. | Added to the kit; the design document's table of keys gains it. |
| 2026-11-23 | Workers talk to the engine over TCP on the loopback interface with a per-run token, not a Unix socket. | Works on macOS, Linux (and Windows later) with no path-length limits. |
| 2026-11-23 | A patch node saved with one version runs with the newest available of the same major, and the run says so. | `Registry.resolve`. |
| 2026-11-23 | Stage 1 tests use only the session written by USNEA 1.5 (format 1.2) as a real fixture; every other case of the format is a synthetic session built by `tests/support/usnea.py`. | `tests/test_format_coverage.py` lists the cases of the format and fails if one has no test. |
| 2026-11-23 | For revisions 1.0 and 1.1, counts, boots, configurations and gaps may include the monitoring before the recording (format, section 2); the allowance is applied to both, because USNEA fixed it only in 1.5. A tolerated departure is still a notice, at information level. | `mycelia.core.usnea.policy.Policy`. `righe` is never tolerated: the files decide it. |
| 2026-11-23 | The reader never stops at a finding it can report: only another format, an unknown major revision or an unparseable manifest refuse a session. | `SessionReadError` for those three; everything else is a notice. |
| 2026-11-23 | The initial transient is proposed only for recordings of at least 6 hours, by a robust-slope heuristic; it is always for a person to confirm. | `checks.estimate_transient`; shorter recordings propose 0 h with no confidence. |
| 2026-11-23 | Resumption artefacts are found as abrupt steps within segments near gaps and reboots, tested against a uniform spread (binomial, p < 0.01). | `checks.check_gap_edges`; later event nodes may replace the detector. |
| 2026-11-23 | `sessions.json` gets its own format name, `mycelia-sessions` 1.0. | Added to `revisions.KNOWN`. |
| 2026-11-23 | A session whose files changed after review gets a new proposed sheet; the old sheet is set aside next to it, never deleted. | `Project.import_session`, `SheetState.REPROPOSED`. |
| 2026-11-19 | The interface is an optional extra (`mycelia[gui]`). | The engine and the command line install and run without Qt, on servers and in CI; a dedicated CI job proves it. `mycelia-gui` needs the extra. |
| 2026-11-19 | One repository, two distributions: `mycelia` and `mycelia-sdk`, managed as a uv workspace with one lock file. | `uv.lock` pins both platforms; the SDK can be installed alone into a user's environment. |
| 2026-11-19 | British English for identifiers, comments and documentation. | `docs/CONVENTIONS.md`; USNEA's Italian format names are read as they are. |
| 2026-11-19 | Minimum Python version: 3.12. | `requires-python = ">=3.12"`; CI on 3.12 and 3.13. |
| 2026-11-19 | Single sessions and long campaigns are both first-class. | A campaign type in the data model (stage 1). |
| 2026-11-19 | Spectral sensors (AS7265, AS7343) are set aside; environment data is limited to `ambiente.csv`. | No spectral importer in the first library. |
| 2026-11-19 | Motif research resumes; the Motifs category is part of the standard library. | Motif nodes in stage 6. |
| 2026-11-18 | USNEA acquires; MYCELIA analyses. The USNEA session format (revision 1.0 then, 1.2 now) is the contract between them. | MYCELIA never writes into a session. |
| 2026-11-02 | Python only, with PySide6; Rust only for a specific slow node, if ever. | One toolchain. |
