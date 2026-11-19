# Decisions

A record of the decisions that shape MYCELIA, newest first. The full reasoning
lives in the design document (*MYCELIA — documento di progetto*); this file
keeps the outcome next to the code it governs.

| Date | Decision | Consequence in the code |
| --- | --- | --- |
| 2026-11-19 | The interface is an optional extra (`mycelia[gui]`). | The engine and the command line install and run without Qt, on servers and in CI; a dedicated CI job proves it. `mycelia-gui` needs the extra. |
| 2026-11-19 | One repository, two distributions: `mycelia` and `mycelia-sdk`, managed as a uv workspace with one lock file. | `uv.lock` pins both platforms; the SDK can be installed alone into a user's environment. |
| 2026-11-19 | British English for identifiers, comments and documentation. | `docs/CONVENTIONS.md`; USNEA's Italian format names are read as they are. |
| 2026-11-19 | Minimum Python version: 3.12. | `requires-python = ">=3.12"`; CI on 3.12 and 3.13. |
| 2026-11-19 | Single sessions and long campaigns are both first-class. | A campaign type in the data model (stage 1). |
| 2026-11-19 | Spectral sensors (AS7265, AS7343) are set aside; environment data is limited to `ambiente.csv`. | No spectral importer in the first library. |
| 2026-11-19 | Motif research resumes; the Motifs category is part of the standard library. | Motif nodes in stage 6. |
| 2026-11-18 | USNEA acquires; MYCELIA analyses. The USNEA session format, revision 1.0, is the contract between them. | MYCELIA never writes into a session. |
| 2026-11-02 | Python only, with PySide6; Rust only for a specific slow node, if ever. | One toolchain. |
