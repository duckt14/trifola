# Changelog

All notable changes to TRIFOLA are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
semantic versioning.

## [Unreleased]

### Fixed — runs and the manual's window

- A run is under way, for the window, until its end has reached it: the
  run's thread could end while its last events still waited to be shown, and
  for that moment a new run, or the plan of an automatic run, could start
  over them. The test of a check made during a run caught it on a busy
  computer.
- The manual's window reads what TRIFOLA writes to it in a thread of its
  own: on macOS it did not see TRIFOLA quit, and on Windows a socket notifier
  cannot watch its input at all. Its test never leaves the window behind.

### Fixed — continuous integration

- The licence check runs `reuse` with `charset-normalizer`: the latest
  `reuse` needs a module to detect the encoding of files, and the macOS
  runners have none (`NoEncodingModuleError`).
- The test of a check made during a run no longer waits to see Running on
  the canvas, which a busy computer can deliver together with Done: the check
  now starts as the node reports that it runs.

### Changed — the logo

- The logo is the **rhinarium**, the bare nose of a truffle dog: filled in
  the violet-black accent, its nostrils cut out so that any background shows
  through (`trifola-logo.svg`), with a light variant drawn in one umber line
  (`trifola-logo-line.svg`). The program draws it in the accent of the
  current theme and redraws it when the theme changes; the manual shows the
  light or the dark one with its theme; a browser takes the dark one from the
  system's preference. It replaces the placeholder of branching hyphae
  everywhere: the window, the welcome page, the website, the manual, the
  favicon and the README, whose pictures of the window are taken again.

### Added — the manual inside TRIFOLA

- **Help → Manual** (<kbd>F1</kbd>) opens the manual in a window of
  TRIFOLA, from the copy on this computer, search included, without a
  connection; without a copy it shows the manual online and says so. The
  **?** beside a node's name in the Inspector opens its section of the
  Reference. Links that leave the manual open in the browser.
- The window runs in a process of its own (`trifola.gui.manual_viewer`),
  served from `127.0.0.1`; the Reference now writes `reference/nodes.json`,
  where each node's section is. Headings reached by a link are no longer
  hidden under the manual's bar.

### Changed

- The list of keyboard shortcuts moves to <kbd>Ctrl</kbd>+<kbd>/</kbd>:
  <kbd>F1</kbd> opens the manual.

### Added — correcting how a session was read

- A double click on a check or a notice of a session read from CSV files
  opens *Import CSV files* again on its folder, with the structure it was
  read with and its name kept (a tooltip says so on every row). Corrected
  and confirmed, the session is read again in its place; sheets of
  recordings that now read differently are proposed again.
- Results made on a session that has been read differently since stay in
  Results, marked *computed on an earlier version* on their card and in the
  list. Each fixed result records what its sessions were as read
  (`session_contents`, result format 1.1); `Project.import_settings` gives a
  session's folder and structure.

### Fixed

- The token that identifies a session for the engine's cache now includes
  what was read from its files, not only the files: a session read again
  with another structure no longer lets results computed on the old reading
  be taken from the cache.

### Fixed — every element has its room

- The arrows of drop-down lists and number fields sit inside the field's
  rounded border, no longer over its corners; lists and number fields share
  one quiet chevron, and the text of number fields starts where every
  other field's does. Buttons with a menu (*Revert…*) show the same arrow.
- *Import CSV files*: what the preview's reading says (for example
  `time.no-wall-clock`, when the structure gives no wall clock) is listed
  once, with how many recordings said it, under *What TRIFOLA saw*: it is no
  longer printed once per channel over the time axis of the plot. The form
  and the views are kept apart by a margin, and the description shows its
  beginning.
- *Data*: the four buttons (*Import session…*, *Import CSV files…*,
  *Import a package…*, *Share…*) form a grid of two equal columns; the
  legend under the signal goes on a new line instead of being cut; changing
  recording no longer shows the plot jump while it is rebuilt.
- *Results*: the buttons under the reports form the same kind of grid.
- *Patch*: the bar's groups of buttons have room between them, the zoom
  never moves the row, and a long patch name gives up its width first (cut
  in the middle, so the mark of unsaved changes stays).
- Scroll bars are quieter and never touch what they scroll.

### Changed — a README to welcome whoever arrives

- The README is rewritten for the people who find TRIFOLA on GitHub: the
  logo and the motto, links to the website, the manual, the story and the
  roadmap, a picture of the window in the reader's theme (light or dark),
  what the program does and how, how to try it, a map of the manual, where
  it stands, how to cite it and report a problem. Its numbers are the
  program's, held by a test. The repository's layout moves to
  `docs/DEVELOPMENT.md`, with how to take the pictures again.
- `python -m trifola.gui.screenshots` takes `--theme dark`.

### Changed — a palette of earth, easy on the eyes

- The chrome takes the colours of the earth truffles grow in: warm paper
  and umber ink in the light theme, humus and pale hyphae in the dark one.
  The accent is the violet-black of a ripe black truffle's flesh
  (*Tuber melanosporum*), the one hue that the earthy pin types never take,
  so a selection always stands out. The program, the website and the
  manual share the same colours.
- Reading comes first: secondary and faint text, the status colours and
  the edges of controls are darker in the light theme and lighter in the
  dark one, so that every text reads at 4.5:1 or more on every background
  (body text 11:1 or more), controls show their edges at 3:1, and dark-theme
  text no longer glares. `tests/test_gui_palette.py` holds the program and
  the website to these figures.

### Changed — MYCELIA is now TRIFOLA

- The program, its development kit, its commands, its formats and its
  website take the name **TRIFOLA**: *trifola* is Piedmontese for truffle,
  a fungus that lives underground, bound to the roots of trees. The new
  name is free where the program needs it (Python packages, domain); the
  old one was not.
- Python packages `trifola` and `trifola-sdk` (modules `trifola`,
  `trifola_sdk`); commands `trifola` and `trifola-gui`; file formats
  `trifola-package`, `trifola-patch`, `trifola-input-structure`,
  `trifola-catalogue` and the others; environment variables
  `TRIFOLA_SETTINGS` and `TRIFOLA_MANUAL_PICTURES`; settings in the
  `trifola` folder of the system's configuration folder. Files written
  under the old name are not read: nothing had been published.
- The website and the manual are published at <https://trifola.org/>
  (`publish` writes the `CNAME` file); the repository becomes
  `duckt14/trifola`.

### Added — the website, and its publication with the manual

- **The website** in `site/`: the landing page, the story and the roadmap,
  with Inter served from the site itself (nothing is loaded from other
  sites) and links to the manual, to its guardrails, its bibliography and
  its installation page. The roadmap now says the website and the manual
  are done and the installers are under way.
- `python -m trifola.manual.publish OUT` puts the website, the typeface,
  the logo and the rendered manual (under `manual/`) together; it refuses a
  landing page whose numbers (nodes, templates, guardrails, works) are not
  the program's, and says which to write.
- **The Pages workflow** builds the manual with its pictures, puts it
  together with the website and publishes both on GitHub Pages, at
  <https://trifola.org/>, at every push to `main`.

### Changed — the documentation points to the manual

- `docs/INPUT_STRUCTURES.md`, `SHARING.md`, `CATALOGUE.md` and
  `DISCOVERY.md` are now short pages that lead to the same chapters of the
  manual, the one text kept up to date; the README links the manual's
  pages, the website, and says stages 0 to 6 are done.
- The manual's example recording names its species: a fruiting body of
  *Schizophyllum commune*.

### Added — the manual, 4 of 4: Writing nodes, About, pictures of the window

- *Writing nodes*: **Your first node** (from *New node…* to the patch,
  with the very file it writes), **The declaration** (every key of `NODE`,
  of a pin and of a parameter; presets; references), **Running** (what a
  node receives and returns, the context, headlines, problems, guardrails,
  report sections, figures and live charts, the helpers of the kit) and
  **Checking and versions** (examples, power checks, `trifola node check`,
  versions, the cache, where a node runs, giving a node away).
- *About*: **Licence**, **Citing TRIFOLA** (with BibTeX and the methods'
  works), **Changelog** (taken from `CHANGELOG.md` at each render) and a
  **Glossary**.
- Pictures of the real window in the manual: `python -m
  trifola.gui.screenshots` opens it without a screen, in a scratch project
  with scratch settings, goes through the first session with its recording
  (import, look, template, run, report, Library, Settings) and saves each
  step. The manual's generator runs it when the window is installed, again
  only when the recording or the window's code change; the Manual workflow
  requires it. Pictures open larger on a click.

### Changed

- In the Data section the four buttons above the list sit on two rows, so
  that no label is cut when the list is narrow.

### Added — the manual, 3 of 4: Start here and Using TRIFOLA

- *Start here*: **Installing** (uv, the repository, the window, updating,
  without a screen, what to do when something goes wrong), **Your first
  session** (a real recording to download, from the project to the report,
  in the window and from the terminal) and **Concepts in five minutes**.
- *Using TRIFOLA*: **Bringing in data** (projects, the guided import of
  CSV files, USNEA sessions, campaigns), **Input structures** (the format,
  key by key), **Reviewing a session**, **Patches**, **Results and
  reports**, **Sharing recordings**, **The catalogue of motifs**,
  **Discovery packages**, **From the terminal** and **Python environments**.
- The first session's recording is named in `manual/example.json`; before
  each render it is offered for download and imported as a reader would,
  and its names, roles and hours enter the text, with the steps for CSV
  files or for a USNEA session. Changing the descriptor is enough to use
  another recording.
- Blocks of commands can be copied with one click, and wrap instead of
  hiding past the edge.

### Changed

- The Project section no longer says that TRIFOLA reads only USNEA, nor
  that analyses run only from the terminal: patches run in the Patch section.

### Changed — the manual, easier on the eye

- Every block of code sits on its own slab, a shade away from the page, and
  its text follows the theme: on the dark theme it was black, and unreadable.
  The usage lines of the Command line look like a terminal, with a strip on
  top that says so; options keep their two dashes instead of becoming a dash.
- In the Reference each node, template, guardrail, pin type and command
  opens with a line across the page and room above it; its three plain lines
  sit together in a box, its parts are labelled in small capitals, its
  method is set apart, and a guardrail's grade is a coloured label. Table
  headers are small capitals over a firmer line.

### Added — the manual, 2 of 4: the Reference

- The manual's Reference is written from the program each time the manual
  is built: a page per category of nodes, with every node as its page in the
  window shows it (the three plain lines, pins, parameters, answers,
  guardrails, checks, method and references, and a link to its source); the
  patch templates with their question, steps and nodes; the pin types, with
  the nodes that give and take each; the guardrails, with the nodes that
  check each; the command line, every command and option; and the
  bibliography, with the nodes that cite each work and the whole of it as
  CSL-JSON to download. No page of it is typed by hand or kept in git.
- Pages of the Reference end with a link to report a problem, in place of
  "Edit this page", since they have no source to edit.

### Changed

- Every argument of the command line now says what it is for, in `--help`
  and in the manual (51 had no text); a test keeps it so.

### Added — the manual, 1 of 4: its frame

- The manual has a home: `manual/`, a Quarto website with the palette, the
  typeface and the logo of the program, a light and a dark theme that follow
  the system, and a first page, *Welcome*. It will be published at
  trifola.org/manual/.
- `python -m trifola.manual`, run by Quarto before every render, writes
  what the manual takes from the program: the version and the size of the
  library (nodes, templates, guardrails, works), quoted in the text so that
  no number is ever typed by hand, and the typeface and logo of the
  interface. Nothing it writes is kept in git.
- `scripts/check.sh` renders the manual when Quarto is installed; a new
  workflow, *Manual*, renders it on every change and keeps the result.
- The manual loads nothing from other sites: the web fonts of the base theme
  are switched off.

### Added — references, 4 of 4: motifs, states and statistics

- The motif, state, statistics and activity nodes cite what they rest on:
  23 more works (70 in all) across 17 nodes: the matrix profile and motifs
  of every length, dynamic time warping, average linkage, the silhouette
  and the adjusted Rand index, k-means and the medoid, mutual information,
  binary segmentation, the Ornstein-Uhlenbeck process, Akaike's criterion
  and profile-likelihood intervals, the recurrence plot and its measures,
  delay embedding with its delay, dimension and Theiler window, the
  comparison of two Poisson rates and the Bonferroni correction. The
  figures, the reports and *Motif detector export* draw or package results
  and cite none. Every node of the library has now been reviewed.

### Added — references, 3 of 4: events, origin and noise

- The event, origin and noise nodes cite what they rest on: 6 more works
  (47 in all) across 17 nodes: the Allan deviation and the characterisation
  of noise by its slope, Welch's spectrum and the Hann window, the delay as
  the peak of a cross-correlation, Fisher's exact test, with the robust
  sigma, the running median and the surrogates already in the bibliography.
  *Event shapes* and *Spectrogram contrast* rest on no published method and
  cite none.
- A suffix of an author's name (Jr.) is shown in the reference.

### Added — references, 2 of 4: rhythms and environment

- The rhythm and environment nodes cite what they rest on: 19 more works
  (41 in all) across 15 nodes, from the method of surrogate data, the
  spectral window and the test of a line in red noise to the Kalman filter,
  the block bootstrap, the cosinor, temperature compensation, the
  superposed epoch, the solar position and the humidity formulas. *At
  times* and *Sensor check* rest on no published method and cite none.

### Added — references, 1 of 4: the field, and the quality nodes

- A node may declare the published works it rests on (`references`), each
  with its role (method, adapted, background) and a note; the works are
  described once in a `references.json` in CSL-JSON, the nearest above the
  node. TRIFOLA's library has its own, every DOI checked.
- A node's page lists its references; `trifola node references` lists one
  node's or every node's (`--csl` for Zotero, Pandoc and Quarto);
  `trifola node check` says which keys are found nowhere.
- A discovery package carries the works its nodes cite
  (`method/nodes/references.json`), lists them in its README and names them
  in its crate as each tool's `citation` (format 1.1).
- The quality nodes cite theirs: 22 works across 9 nodes (the input nodes,
  which only move data, and the quality nodes that rest on no published
  method cite none).

### Added — the licence

- TRIFOLA and its kit for nodes, `trifola-sdk`, are free software under the
  GNU General Public License, version 3 or any later version
  (`GPL-3.0-or-later`); the documentation and the tests' recordings are under
  CC BY 4.0; the Inter typeface keeps the SIL Open Font License 1.1. Every
  file says which applies (REUSE 3.3: SPDX lines, or `REUSE.toml`).
- *Help → About TRIFOLA* shows the notice of the GPL, links to the licence
  and the source code, and the works TRIFOLA is built on with their versions
  and licences; `trifola --version` and `trifola info` show the licence too.
- `CITATION.cff`, to cite TRIFOLA with its version.

### Added — the discovery package, 3 of 3: the windows

- Results → *Make a discovery package…*: from a report of a run, after
  checking that the patch, its nodes and its data did not change, a window
  in eight steps (what it is, claims, authors and licence, the data,
  version, folder, review, writing) writes the discovery.
- Results → *Open a discovery package…*: a discovery's claims and its
  check (files and data); *Do it again* in a new project, with the level
  reached and each claim held or not; then the new project and the receipt.
- Motif catalogue → *Record a reproduction…*: keeps a receipt in your
  catalogue; an entry's page shows its reproductions.

### Added — the discovery package, 2 of 3: doing it again

- `trifola discovery rerun` does a discovery again in a new project: it
  checks the files and the data, imports the data with their review, runs
  the patch with the discovery's own nodes and the catalogues it compared
  with (optionally in its environment rebuilt from its list of libraries,
  `--rebuild-environment`), and compares at four levels: identical,
  equivalent (to a millionth), conclusions confirmed, different. Each claim
  is said to have held or not.
- The **receipt** of a reproduction, `reproduction.json`, sealed with the
  SHA-256 of its content (`trifola discovery receipt`). `trifola discovery
  record` keeps it in the catalogue of motifs, beside the sightings: an
  entry says how many people reproduced it, and when a reproduction did not
  confirm it. Catalogue packages carry the reproductions.

### Fixed

- An open package now keeps where each electrode sits as the session names
  it (it wrote the session and node instead); emptying it still leaves a
  neutral "position N".

### Added — the discovery package, 1 of 3: writing it

- **Discovery packages** ([docs/DISCOVERY.md](docs/DISCOVERY.md)): a run of
  a patch with one or more claims (positive, negative or descriptive),
  drafted from its verdicts and the catalogue entries it gave, and
  everything needed to check them: the data with their review (inside up to
  200 MB, otherwise beside it and referred to by fingerprint and address),
  the patch as it ran, every node's parameters, seed and code, the
  environment (Python, libraries, and a Dockerfile for those who want one),
  every verdict and the content fingerprint of every output, the tables of
  the claims and the reports. Described as a Provenance Run Crate
  (RO-Crate 1.1).
- Versions keep their id; the project keeps only a small record of each,
  and data that did not change are referred to, not written again.
- `trifola discovery claims | create | list | show | verify`.

### Added — the catalogue of motifs, 3 of 3: the Motif catalogue section

- A new section, **Motif catalogue**, after Results (Ctrl+6; Settings moves
  to Ctrl+7). *To decide* lists what the runs of the project propose: a
  new entry is accepted with a name of your own, a sighting recorded,
  either declined with the reason; an organism not yet described is sent to
  the Data section. *Catalogues* shows your catalogue and those received,
  each entry with its prototype drawn and the band of its members, how far
  it holds, its versions and sightings; your entries can be edited (a new
  version, with the reason) or retired; catalogues are shared as open
  packages and received read-only.
- After a run that proposed something for the catalogue, the Patch section
  says so and opens the section with one click.

### Changed

- In the code, the index of installed nodes is now `NodeIndex`
  (`gui/node_index.py`, formerly `NodeCatalogue` in `gui/catalogue.py`), so
  that "catalogue" means only the catalogue of motifs. Nothing changes on
  screen.

### Added — the catalogue of motifs, 2 of 3: proposing and matching

- **Catalogue propose** turns each family of motifs found beyond chance into
  a proposed entry (prototype, spread, durations, organism, method, test,
  sessions); **Catalogue match** compares new families with the catalogued
  entries found the same way, the closest organisms first, against random
  forms with the same spectrum, and proposes the sightings. Both join the
  templates *Motifs in the signal* and *Motifs in trains of pulses*.
- Nothing enters a catalogue without a person: proposals wait in the
  project (`catalogue/proposals.json`) and `trifola catalogue proposals |
  accept | record | decline` decide them; an entry is accepted with a name
  of your own.
- A new kind of node parameter, **catalogue** (all, yours, or one received):
  the engine copies the catalogues for the node, and a change to them makes
  its result stale.
- Recordings carry their campaign and the organism described for it, so
  nodes know what organism a motif comes from. Results computed before are
  computed again once.
- *Motif search* and *Event sequence motifs* (1.1.0) record how their motifs
  were found; *Motif families* (1.2.0) hands it on with its test.

### Added — the catalogue of motifs, 1 of 3: catalogues

- **Catalogues of motifs** ([docs/CATALOGUE.md](docs/CATALOGUE.md)) keep the
  families of motifs found beyond chance, outside every project: your own
  catalogue and those received from others, consulted together. An entry
  holds the organism (kind, genus, species, or not identified yet), the
  method it was computed with (only entries computed the same way are
  compared), its prototype and how much its members vary, the test against
  chance, its context and provenance.
- An entry is never overwritten: a change (name, notes, retiring it) adds a
  version with its reason, and every version stays. Sightings, later
  matches in new data, add up without changing the entry, and say in words
  how far it holds: *found once*, *found again in the same organism*, *seen
  in 4 organisms of Schizophyllum commune, by 2 people*.
- `trifola catalogue list | show | export | import | retire`: a catalogue
  leaves as a package anyone can read (plain tables, README, licence,
  Croissant 1.1, SHA-256 of every file) and is received read-only, with who
  shared it. `trifola catalogue example` writes a made-up catalogue to try
  the commands.

### Fixed — reading packages back

- A package whose signals were written only as Parquet could not be read
  back: its environmental readings were looked for as CSV.
- A package received as a `.zip` can be imported as it is: **Import a
  package…** in Data (or `trifola import PACKAGE.zip`) unpacks it into the
  project's `received/` folder, refusing an archive that names a file
  outside its own folder; the same zip again reuses its folder.
- **Import session…** says that it opens shared packages too.

### Added — open sharing, 3 of 3: the guided window

- **Share…** in the Data section shares recordings as an open package, one
  choice per step, each explained in plain words: what to share (sessions,
  title), the organisms (each described, from the window itself if
  needed), the authors and the licence, the place (not shared by default;
  the window shows exactly what would leave), every name and note (change
  it, or leave it out), the files (CSV, Parquet or both; the original
  files, with what that means; a .zip), then a review of everything that
  will leave. Nothing is written before the last step; the package is then
  checked against its fingerprints, and the window says where it is.
- The authors and the licence chosen are remembered for the next time; the
  place never is.

### Fixed

- A place whose coordinates were half written (a latitude, no longitude
  yet) stopped the package's description; coordinates are now rounded as
  people round them (7.55 to 7.6).

### Added — open sharing, 2 of 3: open packages

- `trifola share create` writes an **open package** anyone can read without
  TRIFOLA: the signals in microvolts with UTC times (CSV, Parquet or both),
  plain tables of sessions, recordings, segments, organisms and
  environmental readings, a `README.md` in words, a Croissant 1.1
  description (`croissant.json`) and the SHA-256 of every file
  (`SHA256SUMS`). `docs/SHARING.md` describes it file by file.
- The person sharing chooses the licence (CC BY 4.0 or CC0), how precisely
  the place is said (not at all by default; in words; to about 10 km or
  1 km; exactly), every name and note that leaves (`trifola share texts`
  lists them; a file of replacements changes or removes them), and whether
  the original files go too, as provenance.
- Nothing leaves while an organism is undescribed, an author is missing, or
  the place's detail lacks what it needs: the refusal says what to do.
- The review sheets' judgements travel apart from the data, saying who
  decided each one (the checks or a person), when and why.
- `trifola share verify` checks a package's files; `trifola import` (and
  **Import session…** in Data) reads a package back, after checking every
  file: its sessions, with what it says of each recording proposed in the
  new review sheets, and the organisms' descriptions.

### Added — open sharing, 1 of 3: what each campaign records

- **Describe the organism…** in a campaign of the Data section: what it is
  (a fungus, a plant, a lichen, a slime mould… or no organism, for a
  control), its scientific name (or *not identified yet* with a
  description), how the electrodes touch it, and, if wanted, its common
  name, substrate, origin, conditions and notes. Every field has a line
  saying what to write; the window says as you type whether the
  description is ready for sharing or what it still needs. The campaign
  and its line in the list show it too ("to describe").
- `trifola organism list | show | set` does the same from the command line.
- Descriptions are kept in the project's `organisms.json`
  (`trifola-organisms` 1.0), one per campaign, and will go with the
  recordings whenever they are shared.

### Fixed — the run without the interface

- The tests failed to collect where the interface is not installed (the
  headless job of CI): `tests/test_templates.py` imported the gallery, and
  with it Qt. What the templates need without the interface (reading them,
  the roles of sessions and campaigns, filling them in) moved to
  `trifola.engine.templates`; the gallery shows it. A test now checks that
  no test outside the interface's own imports the interface.

### Added — patch templates, the last four

- **States in time** (lasting changes and the environment's at the same
  moments, the order states follow, the dynamics warm and cold), **Motifs
  in the signal** and **Motifs in trains of pulses** (motifs, their
  families, the hours they prefer, the order they follow, detectors for a
  device), **Long campaigns** (sessions joined, coverage and gaps, lasting
  changes, the rhythm week by week, the dynamics period by period). The
  gallery now holds all sixteen templates.
- For **Long campaigns** the gallery asks for a campaign instead of a
  session (campaigns through the same sessions are offered once, under all
  their names) and the patch opens with a Load session and a Load
  environment for each of its sessions, in time order, joined.

### Changed

- **Motif families** (1.1.0): fewer than six motifs are no longer a stop;
  each is handed on as a family of its own, and the verdict says the
  families were not tested. **Motif syntax** (1.1.0): one kind of motif or
  state, or too few transitions, gives "No order to look for" instead of a
  stop, and the headline says *states* when it reads classes of states.
  **Motif detector export** (1.0.1) accepts those families, one detector
  per motif.

### Added — patch templates, four more again

- **Responses to events** (does the organism respond when the light comes
  on, the sun rises, the air dries?), **Rhythms** (is there a rhythm, at
  what period, and what does one turn look like?), **Phase and the clock**
  (does the daily rhythm keep time, and with what?) and **States and a
  device index** (distinct states or a continuum, and one number for a
  small device).

### Added — patch templates, four more

- **Slow events and level changes** (does the level move slowly, and does
  it come back?), **Propagation** (does activity travel from one electrode
  to another?), **Is it the organism?** (the specimen against the
  instrument alone and against the electrodes without the organism) and
  **The environment** (does the activity follow temperature, humidity,
  pressure or light?).
- The gallery warns too when a session has fewer channels of a role than a
  template needs (Propagation: two specimens) or no environmental readings
  (The environment), and says whether the session has them. Templates with
  two controls ask for both (instrument and substrate).

### Changed

- **Discard transient** and **Exclude windows** (1.1.0) also take a whole
  set of recordings, each following its own review sheet. By default the
  set keeps sharing its sample times, as nodes comparing channels sample by
  sample need: every recording starts after the longest settling, and every
  window marked on one leaves all of them (*On a set: the same start for
  all*, *On a set: every window from every recording*).

### Fixed

- **Event shapes** (1.0.1) stopped with a fault when it was given no events; it now
  gives an empty table.
- **Event figures** (1.0.1) stopped with a fault when the channels' events were cut
  to slightly different lengths, and with a problem when there was no
  event: it now draws a figure that says none was found.

### Added — patch templates, the first four

- **From a template…** in the Patch section opens a gallery of templates,
  grouped by theme: each card says the question it answers, what it needs
  (a session, a control channel), what it gives, and how many steps and
  nodes it has. *Use…* leads to one short step: the session to analyse and
  the role of each channel (specimen, control), with a warning when the
  session has no recording of a role. The patch opens in the project filled
  in, ready to run.
- The first four templates: **First look** (what was recorded and how much
  of it can be used), **Cleaning** (keeping only the organism), **Noise and
  the instrument** (how far the specimen stands above the instrument alone)
  and **Pulses** (are there pulses, and are they the organism's).
- **Comment frames explain their step**: a frame has a text under its
  title, written in the dialog that a double-click opens ("What this step
  does, and why"). Every step of the templates is a frame with its text.

### Changed

- `full_analysis` is no longer offered in the library: it stays with the
  tests (`tests/support/patches/full_analysis.json`), which check the
  library against the October analysis with it.

### Changed — R4.3, nodes and parameters explained

- **Three plain lines for every node**: *What it does*, *When to use it*,
  *What you get*, at the top of its page (Library and Inspector), under its
  name in the node search (Tab; the search now finds a node by what it does
  too) and in its tooltip on the canvas. The scientific text (method,
  sources, what changed from the station's scripts) is kept, under
  *Method*, at the end of the page.
- **Every parameter says what it decides**, in a quiet line under its field
  in the Inspector (the names now sit above the fields, so the line has the
  whole width), in its tooltip and in the node's page.
- **Verdicts in words**: the preview, the viewers and the report show the
  answer as a sentence ("specimen has more events than control, beyond
  chance (3.00 against 1.00 an hour)"), with the short answer ("excess")
  and the test beside it; the node's page lists every possible answer with
  what it means.

### Fixed — Run to here, and a canvas that stays still

- **Run to here** no longer marks the other results out of date: the nodes
  outside the part that ran keep their results, and their viewers do not
  fade (the freshness of every node is judged on the plan of the whole
  patch, the part only runs).
- Above the canvas, one **status line** that is always there and always as
  tall: quiet when there is nothing to say ("Ready…"), then "Running: 2 of
  5 done…", "Run complete in 2.5 s.", or what went wrong with the way to
  it. It no longer disappears and comes back with each run, so the canvas
  under it never jumps; the reasons why the patch cannot run yet are said
  in the same line (the first, and *See all* for the rest).

### Fixed — after R4.2 (Enrico's notes of 9 and 10 December)

- Cancelling *Import session…* or *Import CSV files…* stays in Project: Data
  comes forward only once a folder is chosen (and, for CSV files, once the
  guided import is accepted).
- The review sheet's scroll bar keeps clear of the window's edge; scroll
  bars are a little wider, with a handle that darkens under the pointer.
- A viewer whose page does not fit scrolls: with the wheel over it, or with
  the scroll bar it shows at its right edge (drag the handle, or click the
  track for a page).
- The preview looks up the selected node's result when its panel opens, so
  a result that came while it was folded shows at once.
- When a node grows to show its result, the nodes under it come down by as
  much and keep their distance; they go back up when the result goes. The
  patch keeps the places you gave: only the drawing moves.
- Tables of one kind have the same columns whatever their text: a node's
  inputs, outputs and parameters (in the library and the inspector) line up
  with one another, and so do the tables of Help, Pin types. Cells start at
  the top; a type's name never breaks over two lines.
- Number fields have arrows that read as arrows: two halves inside the
  field, apart from the text by a hairline, each with its chevron, tinted
  under the pointer, faded at the end of the range; the tooltip says what
  they do. A number or choice field takes the wheel only once chosen, so
  reading down a panel with the wheel no longer changes the values it
  passes over.

### Changed — R4.2, types and pins explained

- **Every pin says what it carries**: the 385 pins of the library have a
  description (a few that many nodes have alike, such as *Report section*,
  share one). Hovering a pin shows its name, whether it is an input or an
  output, its type in its colour, what it takes or gives, and what the type
  holds.
- **Types have names for people**: "Recording set", "Allan curve",
  "Number" in place of `RecordingSet`, `AllanCurve`, `Scalar`, with the
  code's name beside them where it helps.
- **A refused link explains itself**, while it is being dragged (a tooltip
  over the pin that would refuse) and after: "'Counts and rates' of Rate
  comparison gives a table, but 'Pulses' of Polarity takes events", and
  then what to link instead when one of the two nodes has a pin that fits,
  or where to look for one.
- New page **Help, Pin types**: every type, with its colour and shape, what
  it holds, and which nodes give it and take it.
- A node's page (in the inspector and the library) lists its inputs and
  outputs with what each takes or gives.

### Changed — R4.1 follow-up, results written for a person (Enrico's review)

- Every node of the library says its result in **a sentence of its own**,
  about all its channels: "4 recordings (living specimen), 4.5 days, no
  gaps", "A rhythm of about 24 h in 2 of 4 channels, stronger than the
  background of slow fluctuations would give", "The noise changes from
  hour to hour, 4.8 times more than chance would give". The last line of
  the log no longer stands in for a result (Load session showed its last
  channel's line), and terse verdicts ("excess", "pulses", "inconclusive")
  are said in full. New in the kit: `trifola_sdk.wording`, for plurals,
  durations, shares of channels and the plain names of the environment's
  readings; a test runs every node's example and checks its headline.
- The node shows **its state and its result**: "Cached · 1 warning", "Done",
  "Needs running" (in place of "Stale") on the first line of its footer,
  the result under it on up to three lines (the node grows while it shows
  one; the whole sentence is in its tooltip). A node whose result comes
  from the cache shows that result again when the patch is opened.
- In the receipt the **Result** is the sentence above, and *What the node
  wrote* is the node's log: no longer the same text twice. The log wraps
  to the width of the panel instead of widening it; warnings and errors
  carry their level, in colour.

### Changed — R4.1, clear messages and results

- A node that stops says **what happened, why, and what to do**, in plain
  sentences that name the controls as the interface shows them: the kit's
  new `Problem(what, why=..., fix=...)`. All the library's messages (about
  160) and the kit's were rewritten so.
- A **fault of a node** (an error in its own code or in a library it uses) is
  said to be one: "not your error". Python's account (the traceback) is no
  longer in view: the receipt offers *Show the technical details*, a window
  to read and copy it for whoever maintains the node. The command line
  points to the run's record instead of printing it.
- A failed run's banner names the node that failed first and offers *Why,
  and what to do*, which selects it and opens its receipt. A node not run
  because another failed says which, and what to do.
- **Results at a glance**: each node shows its result in one line on the
  canvas, in place of "Done" (the outcome of its verdict, or a line the node
  says with `ctx.headline`; see the follow-up above); the full line in the
  node's tooltip and at the top of its receipt, and in the command line's
  table. Kept with cached results.
- A node's process that stops unexpectedly, an environment that does not
  start and missing packages are explained the same way.

### Fixed — the canvas, reported by Enrico

- A node being dragged left a trail of its pins: the pins stand half
  outside the node's body, and the view repaints only the node's rectangle.
  The rectangle now reaches the pins (clicks and selections still catch the
  body alone); a test checks that every pixel that changes lies in what the
  view repaints, at three zooms.
- In the Patch section Tab always opens the node search, whatever has the
  focus (a button just clicked, a box of the inspector), except a field
  being written in; Ctrl+Tab and Ctrl+Shift+Tab move the focus between the
  controls instead.

### Added — Stage 6f.2, motifs in time and on a device

- *Motif context* (Motifs): whether each family (or motif) favours an hour
  of the day, a state (an index, an activity or classes) or conditions of
  the environment, against its occurrences shifted together round the
  recording (for the clock, each day's occurrences turned together), with
  Benjamini-Hochberg; each occurrence with its hour, state and environment.
- *Motif syntax*: the order of families, or of state classes run by run:
  preferred and avoided transitions against the symbols shuffled within
  each day, the information of the previous symbol, and memory beyond one
  step against first-order Markov sequences.
- *Motif detector export*: the motifs (or one per confirmed family) as
  detectors for a device, in a table and a JSON file (format
  `trifola-motif-detector`) with the algorithm a firmware must follow;
  checked on a series exactly as a device would run them.
- *Motif search* and *Event sequence motifs* give each motif its template as
  compared, its radius and its floor of spread.

### Added — Stage 6f.1, motifs

- *Motif search* (Motifs): forms that return in any series (an index, an
  activity, a signal), over a range of lengths, by a matrix profile written
  with NumPy (no new dependency); a stretch scores by its k-th nearest
  neighbour, so that only a form returning at least *Fewest occurrences*
  times can score well; each candidate against the candidates of the same
  rank in copies with the same spectrum and values, searched alike, with
  Benjamini-Hochberg; occurrences as events that *Event figures* draws;
  signatures on 32 points.
- *Event sequence motifs*: rhythms of intervals that return in a train of
  events (log intervals; rhythm at any tempo, exact intervals or shape);
  long intervals and new segments end a sequence; the null shuffles the
  intervals within blocks.
- *Motif families*: motifs gathered by their forms (dynamic time warping
  within a band) and durations, the number of families chosen against
  random forms with the same spectra, with stability and no lone member;
  occurrences labelled with their family.
- Kit: `trifola_sdk.clusters` (silhouette from distances, adjusted Rand
  index); `ranked_surrogate` moves to `trifola_sdk.nulls` and `coarser` to
  `trifola_sdk.activity`, so that the state and motif nodes share them.

### Fixed — corrections of the station's motif scripts

- The station tested a template chosen as the best of the data by counting
  its matches in the copies, which flatters it; the copies are now searched
  as the data were, rank for rank.
- Candidates no longer pass a threshold drawn from the profile itself (5th
  percentile, or mean minus 1.5 spreads), which always lets some through.
- Intervals beyond the longest are no longer interpolated (they were
  invented); they end a sequence.
- The number of families is chosen against random forms, not by a rule
  tuned on one run.

### Fixed — Relaxation dynamics on short series

- A series with fewer windows than the lags fitted (a State index of 46
  windows, reported by Enrico) stopped the node: lags are now fitted up to
  half the windows at most, with a line in the log, and a group with too
  few pairs of windows is reported as *not estimated* rather than as one
  relaxation.

### Added — Stage 6e.2, states in time

- *Change points* (States): when the level of an activity or index
  changes for good, by binary segmentation, each split against copies of
  its stretch with the same spectrum; changes between segments marked;
  with an environment, the changes of its daily means, daily ranges and
  their composite, and whether the state's changes coincide with them
  (with the smallest p the test can reach).
- *Recurrence*: recurrence quantification (determinism, mean diagonal,
  laminarity, trapping time, entropy) on delay vectors that never cross a
  gap, lines that never step across one, a Theiler window, against copies
  with the same spectrum and distribution of values; with and without a
  rhythm of a given period.
- *Latent oscillator*: a hidden damped oscillator, a relaxation and a
  level fitted by a Kalman filter over all windows; the period's
  profile-likelihood interval, the comparison without the oscillator and
  the whiteness of the innovations, all required.

### Fixed — corrections of the station's scripts on states in time

- Change points were tested against permutations of the order, which
  destroy the series' correlation and call its wandering a change; the
  null now keeps the spectrum.
- Recurrence surrogates were drawn piece by piece on short pieces, came
  out too smooth, and needed effect thresholds to keep red noise out; they
  are now drawn across the gaps with the distribution of values kept, and
  red noise falls within them without thresholds. Long series are averaged
  into blocks rather than thinned, which broke the lines.
- The latent oscillator's level starts afresh at each segment, so that
  every window is used rather than the longest pieces only; its period is
  judged by its likelihood interval; the whiteness of the innovations by
  size (0.1) rather than by three times a formal threshold.

### Added — Stage 6e.1, states

- *State features* (States): each window of one or several recordings
  described by a vector: level, range, robust spread, noise of the
  differences, the energy in each band the user writes (with a preset for
  *S. commune*), shares and ratios between bands (free of any common gain),
  stationarity, trend, spectral slope, skewness and kurtosis; with the days
  since the start, the segment and, given an environment, its means.
- *State index*: one continuous value per window, the first component of
  the ranks of the chosen features, against features shuffled one by one;
  its weights compared across periods of the recording; a table of
  quantile thresholds and a JSON file for a device, written in the node's
  folder and, when asked, in a folder of the user's.
- *State classes*: k-means on normal scores, with k chosen by the margin
  over clouds without classes; classes are valid only if separated,
  stable, large enough and recurrent; scores too good are flagged.
- *Relaxation dynamics*: how fast the activity returns to its level
  (Ornstein-Uhlenbeck), fitted on the autocorrelation with a share of
  noise, with one or two time scales, a block-bootstrap interval and
  comparison between periods or bands of a variable.

### Fixed — corrections of the station's state scripts

- The band shares are shares of energy (squared spreads), as their name
  says; the station's were shares of spreads.
- The state index's explained share is compared with a null of shuffled
  features, and its sign is fixed by a rule rather than left to the
  decomposition.
- Class separation is tested against clouds without classes: the station
  read silhouettes of 0.32-0.45 as states without one; recurrence is
  measured against shuffled labels.
- A second relaxation time scale is fitted and compared, not read off the
  autocorrelation; the time scale has an interval.

### Added — Stage 6d.2, phase

- *Phase over time* (Rhythms): amplitude and phase cycle by cycle and
  window by window; whether the phase holds (against random phases),
  drifts (own period with its interval) or jumps (circular change point),
  the drift sought on a grid, never by unwrapping; hands on the cycles.
- *Phase anchors*: the daily maximum relative to the clock, sunrise,
  sunset, first and last light, or a variable's daily peak, each against
  itself shuffled among the days.
- *Period by condition*: the own period from the phase advance between
  consecutive cycles, in bands of any variable (temperature, day length),
  against shuffled conditions; Q10 for temperature; the same within each
  half of the recording, against seasons.
- *Amplitude coupling*: the rhythm's amplitude against the environment's
  cycle, detrended, against shifts of whole windows, with control periods
  fitted beside the rhythm (modulation or broadband effect).
- *Phase tracker*: amplitude and phase moment by moment with a Kalman
  filter and smoother at a fixed period, against the same filter on
  continuum surrogates.

### Fixed — corrections of the station's phase scripts

- The phase drift is sought on a grid that maximises coherence; unwrapping
  the phases with missing days had given +15.7 h a day and an impossible
  upper bound.
- Overlapping windows are not counted as independent: the amplitude
  coupling's p comes from shifts of whole windows, after the shared trend
  is removed.
- The period of a band of conditions is measured between consecutive
  cycles, not across the cycles of other bands.

### Added — Stage 6d.1, rhythms

- New category **Rhythms**, for activities (*Activity index*, *Remove
  environment*) or evenly sampled recordings, at any period:
  - *Rhythm search* — every period of a range, holes included: lines over
    the continuum against series of the continuum alone, the spectral
    window flagging the gaps' own peaks, resolution P²/T, three cycles at
    least (guardrails *rhythm.cycles*, *rhythm.window*); presets circadian,
    ultradian, infradian and the *S. commune* families;
  - *Rhythm fit* — one oscillation with a phase common to the whole
    recording and a level per piece: period with its interval (block
    bootstrap), amplitude, time of the maximum;
  - *Average cycle* — the cycle folded on the period measured, against
    the continuum folded the same way; harmonic content, rise and fall,
    and whether the shape is more than a sinusoid under the same noise;
  - *Harmonic or independent* — exact ratio, phase lock, amplitudes,
    survival after the whole shape is removed, with a power check before
    a missing lock is believed.
- `trifola_sdk.activity`: activity tables and evenly sampled recordings as
  series on a grid, shared by the environment and rhythm nodes;
  `trifola_sdk.nulls.bridged_surrogate`.

### Fixed — corrections of the station's rhythm scripts

- A spectral line is tested against the continuum (drawn in its own shape),
  never against phase-randomised surrogates, which keep the line.
- The harmonic test's phase-lock null is uniform angles (permuted angles
  have the same R); its windows no longer overlap.
- The sinusoidal null of a cycle's shape has the residual's spectrum: with
  slow noise, the white null called a sinusoid "not a sinusoid".

### Added — after Stage 6c

- *Event figures* (Figures): the shape of the events of any node, channel
  by channel, upward and downward apart and never flipped, aligned on the
  peak, with a window of 1.5 median durations each side (pulses of a
  second and waves of hours alike), one vertical scale, at most 40 traces
  per panel drawn with a seed, and a table of the median shapes.

### Fixed — after Stage 6c

- *Pulse shapes* stopped with "not at samples of" when the pulses had been
  found on another version of the same channel (resampled, without its
  baseline, band-filtered): each peak now takes the nearest sample within
  half a step; peaks outside the recording still stop the node, as another
  clock. It warns when the events last longer than the window it shows.

### Added — Stage 6c, the environment

- **Channels by name.** *Select recordings* has *Names*: one or more names
  (``channel_0``, a point such as ``A1``), matched exactly, in the order
  written; an unknown name stops the node and lists the names there are.
- *Gather recordings* (Input): recordings worked on one by one, and whole
  sets, back into one set; two recordings with the same name are refused.
- *Pulse shapes* keeps only the pulses of its recording's channel when the
  events name several channels (it stopped with "not at samples of").
- *Activity index* (new category **Activity**): how active a signal is,
  window by window — dispersion, RMS, level or events per hour — on a grid
  of the clock shared by every channel; windows less than 90% observed or
  across a gap stay empty.
- **Environment** nodes, reviewed from the station's scripts and usable
  with any sensors:
  - *Sensor check* — saturation, resolution, excursion of every variable;
    a saturated or nearly constant one is left out of every test
    (guardrail *environment.saturated*);
  - *Derived environment* — vapour pressure deficit, dew point, absolute
    humidity, rates of change (never across a gap), light on and off, and
    with a location the sun's elevation, sunrise, sunset and day length;
  - *Environmental coupling* — lagged correlation against surrogates of
    the activity, the delay with its sign, a peak at the edge declared not
    an estimate, Benjamini-Hochberg; with a power check;
  - *Joint regression* — all the variables together at several delays:
    unique contribution, signed partial correlation, collinearity, against
    surrogates; with a power check;
  - *Environmental transitions* — the crossings of a threshold as events
    (light on and off, sunrise and sunset, air leaving saturation), with
    hysteresis and settled states;
  - *Response around events* — the average activity around any events
    against random instants or the same hour on other days, with dose and
    asymmetry; with a power check;
  - *Remove environment* — the activity without the part that follows the
    environment, to ask what survives.
- `trifola_sdk.nulls`: phase-randomised surrogates, empirical p,
  Benjamini-Hochberg, for any node.

### Fixed — corrections of the station's environment scripts

- Lagged correlations no longer drop the missing windows and join the
  rest (after each gap the delays paired windows hours or days apart).
- The humidity sensor saturated at 99.99% is no longer correlated (its
  r = −0.28 was the sensor's rounding).
- Rates of change are no longer taken across gaps in the readings.

### Fixed — after Stage 6b

- *Event shapes* stopped with "Duplicate column names" on the events of
  *Band events*: both wrote a `symmetry` column. A measure the events
  already carry is now measured again on the signal linked and replaced.
- *Event shapes* now refuses a channel linked on both *Signal* and
  *Signals* (it silently measured one in place of the other).
- *Environment at times* replaces readings joined before instead of
  doubling their columns.

### Added — Stage 6b, events by band, common mode, shapes, coincidence, propagation

- *Band events* (Events): events in a frequency band of your choice, beyond
  a threshold in robust sigmas of the band, judged against surrogates of
  each channel with the same spectrum and random phases (empirical p,
  Benjamini-Hochberg over channels). A band the recording cannot hold is
  raised or set aside; the amplitudes say whether the events are the tail
  of the noise or a population of their own. With a power check.
- *Remove common mode* (Quality): removes what several channels share at
  the same instant, and says whether it was a common mode (concordant
  loadings) or crosstalk (alternating ones).
- *Event shapes* (Events): peak, rise, decay, slopes, areas, energy,
  symmetry, width at half peak and intervals of every event, measured on
  the signal it was found in against the line between its ends; intervals
  across gaps or unmeasured events are flagged.
- *Coincidence* (Events): events coming together on pairs of channels more
  often than chance, with their median delay.
- *Propagation* (Events): delays between channels from the
  cross-correlation, against phase-randomised surrogates; asymmetry, order
  of the channels day after day, speed from the electrodes' positions.
- **Presets**: a *choice* parameter may fill other parameters
  (`"fills"` in the declaration); the inspector sets them in one step,
  they stay editable. Band presets name their source (for now the three
  families of *S. commune*, Adamatzky and others 2023).
- `trifola_sdk.filters`: band-pass, even rate, robust sigma and segments,
  every one working segment by segment, for any node.
- Guardrails *band.underdetermined* (warning) and *fdr.default* (block).

### Changed — the station's nodes are for every recording

- *Block quality*: the converter's full scale is a parameter, or the
  instrument's; when unknown, saturation is not judged (it was assumed to
  be an ADS1262 at 2.5 V).
- *Remove baseline*: the slowest activity to keep is a parameter (it was
  the slowest family of *S. commune*, 2 hours).
- *Continuity*, *Contact steps*: days in the computer's time zone by
  default (it was Rome).
- Every node page starts from what the node does for anyone; the station's
  history stays as the reason for its rules.

### Added — Stage 6a, the station's library: quality and campaigns

- **The monitoring station's weeks can be imported** (*Import session…* in
  Data recognises a folder of day folders, or a single day). The importer
  sets the logger's clock on the wall clock from the environmental
  sensors' arrival times (each stretch between two restarts on its own),
  reads the values as volts and stores them in µV, measures the rate (about
  5 samples a second, where the station's scripts assumed 20), and reads
  temperature, humidity, pressure and light. Spectral sensors stay out.
- **Environment for every session.** Nodes can now receive a session's
  environmental readings (*Load environment*), whatever imported it.
- New **Quality** nodes, reviewed from the station's scripts:
  - *Resample* — onto an even grid, segment by segment, the filter set from
    the measured rate (guardrail *rate.measured*);
  - *Remove baseline* — moving median per segment, never across a gap;
    warns below 2 hours (guardrail *baseline.slow_family*);
  - *Average channels* — the mean of channels recorded together;
  - *Block quality* — half hours judged for steps, noise and saturation,
    with the reason of every rejection (only noisy, artefact, flat);
  - *Good stretches* — good blocks joined into stretches, short
    disturbances carried inside and listed;
  - *Continuity* — coverage and gaps day by day; with blocks, what was
    discarded and why, never confused with what is absent;
  - *Contact steps* — the electrode–tissue contact's jumps, their rate,
    bursts and sizes, and a threshold for a wanted rate;
  - *Selection bias* — whether keeping good blocks depends on the
    environment, with a power statement when nothing is found.
- **Environment at times** (new category *Environment*): the readings
  beside events or table rows, never interpolated across a gap; it stops
  when the instants and the readings do not share a clock (guardrail
  *environment.overlap*).
- **Join sessions**: the weeks of a campaign as one recording per
  electrode, the review sheets' discarded hours kept as excluded windows.

### Changed

- *Import USNEA session…* is now *Import session…*.
- The estimate of the initial transient counts the settled half on the
  medians present, not on the clock (a long pause no longer leaves it with
  a single point).

### Corrected during the review (station scripts)

- Anti-alias filter at 0.1 Hz instead of 0.4 Hz (rate assumed 20, actually 5).
- Merged tables with no environmental value at all (clocks never aligned).
- Moving median run across gaps on interpolated values.
- Steps counted across gaps, and a noisier half hour taken for thousands of
  steps (threshold set on the whole day).
- A drift criterion that divided volts by a thousand and could never fire.
- Environmental values interpolated across gaps of hours.

### Added — Stage 5b, live figures in Results

- **Results** draws a report's figures live, as the Preview does, inside
  the page: text, figure, text, scrolling as one. Each figure keeps the
  shape of its image at the width of the view, with every gesture of the
  Preview: values under the pointer, legend, *Reset view*, *Save view…*,
  *Image*.
- On the page the wheel scrolls the page, also over a figure; Ctrl (⌘ on
  the Mac) with the wheel zooms the figure under the pointer, as a small
  note beside its buttons says.
- Figures fixed before Stage 5 (or by a node that writes no chart) stay
  pictures; a chart that cannot be read leaves the picture too. *Compare
  with…* shows both reports live, side by side.
- The last six reports read stay built: going back to one is immediate.
- *Export .md…* writes the figures as images, as before.

### Changed

- The *Image* button of a live figure reads *Live chart* while the image is
  shown: it says the way back.

### Added — Stage 5a, figures as live charts

- Every figure node now writes, beside its PNG and SVG, the same figure as
  a **chart** (`{name}.chart.npz`): its panels, and in each the curves,
  areas, points, colour maps, reference lines, labels, axes and scales,
  with the numbers themselves. It is read from the figure as drawn, so the
  live chart says what the paper says.
- The **Preview** opens a figure live, in the theme's colours: zoom with
  the wheel, move by dragging, a double-click or *Reset view* to come back
  (panels sharing a time axis move together); the values under the pointer,
  beside it; a click on a name in the legend hides that curve and a second
  shows it; *Save view…* writes what is in sight as PNG or SVG; *Image*
  shows the figure as written, one click away. The recording plot of the Preview is
  the same live chart.
- In a narrow Preview words keep off the data: legends sit under the panel
  title, long titles wrap, colour scales keep their width and shorten their
  name (whole in the tooltip).
- Any node can write a chart beside its figure with `trifola_sdk.charts`
  (see the kit's README).
- A figure without a chart (made before this version, or one that could not
  be read) shows its image as before. Figure results computed by earlier
  versions are computed again once; nothing else in the cache changes.

### Added — interface polish R3.2, the router and the viewer

- The **router** tidies links: a small pill in the colour of the type it
  carries (grey until something reaches it), its input on the left, its
  outputs stacked on the right — one for each link leaving it, plus one
  free, drawn hollow. A double-click on a link cuts it with a router there;
  it is also in the search (Tab → *Router*) and in the Library, under
  *Patch*. Selected, the Preview shows what passes through it; deleted, the
  links it carried stay joined.
- The **viewer** shows a result on the canvas: a figure as an image; a
  recording, a spectrum, events or an Allan curve as a small plot; a
  number, a verdict, a table or a section of the report as the page the
  Preview shows. It resizes from its corner and keeps its size; a
  double-click opens the full Preview. When the patch changes after a run,
  the picture stays, faded, under *out of date · run to refresh*.
- Neither computes anything. Before a patch is planned, links through
  routers become direct links and routers and viewers go: a patch with them
  plans, runs and fingerprints exactly as without them, and finds the same
  results in the cache; `trifola run` works the same.
- Patch files are revision 1.2 of `trifola-patch` (nodes
  `trifola.patch.router` and `trifola.patch.viewer`).

### Added — interface polish R3.1, words on the canvas

- Notes: sheets of paper on the canvas, a shade warmer than the nodes,
  written in light Markdown (**bold**, *italic*, lists, links) and drawn in
  the theme's colours. *Patch → Add note* (Ctrl+Shift+N) or N on the canvas
  puts one where the pointer is, ready for typing; a double-click writes in
  it again. While writing, every key belongs to the text (Delete, F, Space,
  + and − no longer reach the canvas); Ctrl+Return or a click elsewhere
  keeps the text, Esc gives up. A note moves and resizes like a frame, grows
  to show what is written, opens its links with a click, and can also be
  written in the Inspector.
- A short comment above a node, in italics: a double-click on it, *Patch →
  Comment the node* (Ctrl+Shift+M) with the node selected, or the
  Inspector's *Comment* field writes it (up to 160 characters, one line).
  It follows the node when renamed, copied, pasted or duplicated; frames
  around nodes include it, and *Arrange* leaves room for it.
- Patch files are revision 1.1 of `trifola-patch`: a node's `comment` and
  the `view`'s `notes`. Neither changes what the patch computes, its
  fingerprints or its cached results; files of revision 1.0 read as before.

### Changed — interface polish R2, the editor and the panels

- Settings has a *Patch editor* card: links drawn curved, straight, or at
  right angles as in a circuit diagram; a magnetic or free grid; the grid
  shown or hidden. A small drawing shows the choice; the canvas follows at
  once. The choice is the person's, the same for every patch.
- With the magnetic grid, nodes and comment frames snap while they are
  dragged; with the free grid they stay where they are let go. Holding
  Shift during a drag does the opposite for that one move.
- The panels beside a section's main content fold away and expand, each as
  suits it: in Patch the Preview (↧) and the Inspector (↦) do both; in Data
  the list of sessions folds (↤) but does not expand, the signals (↥), the
  details (↧) and the review sheet (↦) do both; in Results the list of
  reports folds (↤) but does not expand; the Library keeps its list and its
  page side by side, always. The fold button is an arrow towards the edge
  the panel goes to; folded, it leaves a thin rail with its name and the
  arrow back, and a click opens it again at its size. Expanded, a panel
  takes the whole section under a header in the accent's tint (*Inspector ·
  full view*) with a button in words, *Back to the layout*; Esc or a
  double-click on the header do the same. *View → Show all panels*
  (Ctrl+Shift+A) reopens everything in the section on screen.
- What is folded and how wide each area is are remembered between sessions.
- The review sheet's title row stays in view and usable while the sheet
  scrolls, and while there is no recording to review.
- Each family of pin types has its own earthy hue, at the same quiet
  strength (slate for signals, rust for results computed from them, ochre
  for tables, moss for numbers and verdicts, plum for figures and reports,
  warm grey for a node's own types); within a family a lighter or darker
  tone tells types apart. Violet stays for the accent and the selection.
  The Library and the previews show each type in the colour of its pins.
- Tables keep the rounded corners of their frame: the header no longer
  paints square corners over it.

### Changed — interface polish R1, readability and Results

- Every page people read is drawn in the program's style, in the light and
  dark themes: a node's documentation (in the inspector and the Library),
  its receipt, every preview, the Library's pages of input structures, the
  evidence of the checks in Data, and Results. Headings, tables with
  alternate rows, boxes for outcomes, warnings and notes; logs and traces
  in their own boxes. Nothing is left out.
- The receipt is a card: what happened (computed, from the cache, failed),
  the time, the parameters with those not at their default marked, the
  sessions, the overridden guardrails, where the result comes from, and
  what the node wrote.
- The preview names the node as people know it (*Preview · Load session*).
  Tables of numbers open on an overview beside the table and a plot drawn
  for their kind (recordings against time, events as points, Allan curves
  and spectra on logarithmic axes) over every row; several recordings can
  be looked at one by one; figures, verdicts, numbers, report sections and
  reports have pages of their own.
- Figures fit the width of the view; a screen copy is made once and kept,
  the original opens with a click.
- Results is immediate when going from one report to another (the 5000-pixel
  figures were decoded at full size every time). Each report says, in the
  list and in a card on top, which run made it: the patch, when, the
  sessions, what changed since the previous run of the same patch, and
  every setting not at its default.
- A run identical to an earlier one (the same report fingerprint: same
  patch, settings, sessions and sheets, node versions) replaces its result
  instead of adding a second one.
- After confirming a value in the inspector, the cursor stays in its field.

### Added

- *Export .md…* in Results: the report as a Markdown file, its figures in a
  folder beside it.
- *Remove duplicates…* in Results: deletes the results identical to a newer
  one (also those fixed before runs were recorded), after asking.
- Every result in `results/` has a `result.json` saying which run made it.
- The `gui` extra needs `markdown-it-py`: run `uv sync --all-extras` once.

### Fixed

- The preview of a table with a text column no longer fails.

### Added — stage 4c.2, guided import

- *Data → Import CSV files…* (Ctrl+Shift+I): one window that proposes how to
  read a folder of CSV files (files, separator, decimal sign, header, time,
  signal and unit, recordings, environment), says what each proposal rests
  on and which are guesses, shows the first rows with the role of each
  column (right-click to change it), and previews what the import would
  give, with a plot, before importing. A saved structure that fits the
  folder is offered by itself.
- *Library → Input structures*: see, edit, duplicate, rename, delete, export
  and import structures; TRIFOLA's own are copied before being changed.
- `trifola structure propose FOLDER`.

### Changed

- *Import session…* is now *Import USNEA session…* (Ctrl+I), beside
  *Import CSV files…*.

### Added — stage 4c.1, importers

- Folders of CSV files written by any instrument are imported as sessions
  through an *input structure* (`docs/INPUT_STRUCTURES.md`): which files, the
  delimiter and decimal sign, the time (seconds since 1970, an instrument's
  own count with its wall clock, a date and time with its zone, or a fixed
  rate), the signal columns and their unit, how files make recordings, and
  environmental columns. After the import they are sessions like USNEA's:
  checks, review sheets, campaigns, cache and nodes.
- Structures live in the project, in your own folder, or come with TRIFOLA
  (`october_2026_recorder`); the structure used is kept with the session.
- `trifola import FOLDER --structure NAME [--name NAME]`,
  `trifola structure list` and `trifola structure check FILE`.
- Every recording's meta carries what is known of its instrument (from the
  USNEA manifest, or declared by the structure); panel D of *Noise figure*
  writes it when no lines are given.

### Changed

- The October recordings are read by the CSV importer everywhere, bit for
  bit as the October scripts read them; the bundled `full_analysis` runs on
  the imported session through *Load session*.
- A changed session is imported again the way it was first imported.

### Removed

- The provisional October nodes and the bundled patch `analisi_completa`:
  the library nodes and `full_analysis` reproduce every October number. The
  October scripts stay as the tests' reference.

### Fixed

- Typing a value in a numeric field of the inspector and pressing Enter
  (for instance 96 in the *dpi* of *Save figure*) closed TRIFOLA at once.
  The edit rebuilt the parameter form while the field was still sending its
  signal, and the field was destroyed under it. The form's widgets are now
  removed after the edit has finished; every kind of control is tested by
  keyboard and mouse.

### Added — stage 4b.4b, report

- Every analysis node has an optional *section* output: what it did, its
  result, its numbers (the key ones marked), its verdict with the caveats,
  its warnings and its parameters.
- Reports: *Report* (key numbers, figures, one part per section, *What is
  missing*, warnings; British English or Italian), *Text section* (a part
  written by hand) and *Save figure* (PNG or JPG at the dpi chosen, into a
  folder of the project).
- `trifola_sdk.report` (sentences as translatable templates, sections) and
  the Italian catalogue of every sentence of the library.
- Tolerant multiple inputs: a node can run with the sources that arrived,
  and `ctx.missing` says which did not.
- The bundled patch `full_analysis`: the October analysis on library nodes,
  from a session to the report. Its Italian report gives the October key
  numbers value for value.

### Added — stage 4b.4a, figures

- Figures: *Noise figure*, *Spectra and stability*, *Signal strips*,
  *Spectrogram figure* and *Pulse shapes*, the five October figures drawn
  from the analysis nodes' outputs, with the same panels, rules and style.
  Names, provenance, references and the instrument's description come from
  the data or from parameters instead of being written into the figures.
- A shared figure style (palette, Inter, notes above the panels, legends,
  min-max envelopes) and deterministic PNG + SVG output.
- `decimation.envelope` applied to every trace drawn.
- `Table.meta` (label, role and what later nodes need) and
  `Figure.alternates` (the same figure in other formats).
- Spectrogram, hourly stationarity, Allan curve, spectrum and event outputs
  say which recording, organism and session they come from.

### Changed

- *Slow events*: the power check counts only events found where they were
  injected, and subtracts any found elsewhere.

### Added — stage 4b.3, events, pulses and statistics

- Events: *Scale scan* (the change detector at every window length, with
  the suggested window and whether the suggestion is weak), *Level changes*
  (events measured against the trend before them; steps, pulses, mixed or
  inconclusive with the reason, with its power check), *Short pulses*
  (local, global or fixed threshold, written in the events' meta) and *Slow
  events* (adjacent one-minute windows), both with their power checks.
- Statistics: *Counts at a common amplitude* (the remedy to the October
  mistake of comparing 4.75 µV with 0.19 µV) and *Rate comparison* (exact
  test for two Poisson counts, refused unless both sides share a threshold).
- Origin: *Control coupling* (level within 5 times, Allan slope within 0.3),
  *Polarity* (binomial), *Polarity comparison* (Fisher, on all pulses and in
  the common amplitude band), *Duration comparison* (Mann-Whitney) and
  *Drift association* (4000 random draws); each with its power check. Their
  verdicts say what they exclude, never that a signal is biological.
- Quality: *Remove pulses*, the October cleaning (samples replaced by the
  local baseline, never deleted).
- `trifola_sdk.events` (the October methods, operation for operation) and
  `trifola_sdk.comparison`; guardrails applied: `threshold.common`,
  `origin.exclusion`, `control.coupling`, `transient.same`, `power.checked`.
- `Tabular.of()` and `with_meta()` are typed as returning their own class.
- Regression: the scan, search, pulse count (local and common threshold)
  and pulse origin numbers of the 29 October reference come out of the new
  nodes to within 1e-12; pulses, slow events, scan, event measures, counts
  at a common amplitude, rate, polarity, duration, drift and coupling tests
  are bit for bit those of the scripts; the cleaned copy matches the
  script's to 1e-12 through CSV.

### Added — stage 4b.2, quality and noise nodes

- Quality: *Discard transient* (hours from the review sheet or given),
  *Exclude windows* (segments split where a window is cut), *Segments*,
  *Recording integrity* (gaps, disturbances beyond six robust sigmas and
  their duration, a permutation test of their nearness to gaps, with its
  power check).
- Noise: *Allan deviation* (the October robust adjacent-window variant, with
  its slope), *Specimen over instrument*, *Spectral density (Welch)* with the
  slope its Allan curve predicts, *Hourly stationarity* (against a
  stationary synthetic, with its power check).
- Time-frequency: *Spectrogram* (logarithmic bands, band amplitudes) and
  *Row-by-row contrast* (general modulation, bouts at one scale, or nothing
  that noise does not explain, with its power check).
- `trifola_sdk.methods`: the October numerical methods, operation for
  operation; `Recording.arrays()` and `Recording.subset()`.
- A negative verdict (stationary, not near gaps, nothing in the contrast)
  without a passed power check comes out *inconclusive*, through the
  `power.checked` guardrail.
- Regression: the integrity, noise, spectra and spectrogram numbers of the
  29 October reference come out of the new nodes to within 1e-12; curves,
  spectra and spectrogram matrices are bit for bit those of the scripts.


### Added — stage 4b.1, data types, guardrails, sessions as inputs

- The kit's analysis types (`trifola_sdk.series`): `Recording`,
  `RecordingSet`, `TimeSeries`, `Events`, `AllanCurve`, `Spectrum`. Each is a
  table plus a small meta (unit, clock, segments, review sheet, band,
  threshold…), stored in the result folder as Arrow and JSON.
- A recording's time column is `t`, in seconds on the clock named by
  `meta["clock"]` (`unix` for USNEA, `node` for the October recorder), with
  `t0_unix` as the wall-clock anchor.
- Guardrails (`trifola_sdk.guardrails`): ten rules from the design, graded
  block, warning or note; `ctx.guard(rule, ok, detail)` applies one. A block
  can be overridden on one node with a reason in writing, stored in the
  patch's `overrides`, part of the fingerprint, printed in the receipt.
  Nodes list the guardrails they apply (`NODE["guardrails"]`), and the
  inspector shows them, with a field for the reason of an override.
- Parameters of type `session`: the engine reads the session and its review
  sheets once into `cache/sessions/<token>/`; the token (file fingerprints,
  sheet versions and states) enters the fingerprint, so confirming or
  correcting a sheet makes the results stale. The inspector offers the
  project's sessions.
- Input nodes: *Load session* (warns when sheets are unreviewed) and
  *Select recordings* (by role, organism, node, confirmed sheets).
- Tests only: a reader of the October 2026 recordings as `Recording`
  values, checked against the sample counts of the reference.


### Added — stage 4a, the node editor and the Library

- Patch section: the node editor.
  - Canvas with zoom (Ctrl/⌘ + wheel, pinch), panning (space or middle
    button), an 8 px grid, a minimap, *Fit* and *Arrange* (columns along the
    links).
  - *Tab* searches the nodes by name, category or identifier; a link dragged
    to empty space offers only the nodes that fit it and links the new one.
  - Pins have a shape for their family and a colour for their type; a
    refused link says why (wrong type, a loop, a node feeding itself).
  - A node dropped on a link goes in the middle.
  - Each node shows its state with a progress ring, in words, and a mark for
    its warnings.
  - Multiple selection, copy and paste between patches, duplicate, comment
    frames that carry their nodes, unlimited undo and redo (parameter edits
    merge into one step per field).
  - Inspector with controls generated from the declaration, *↺* to restore a
    default, the node's documentation and its receipt.
  - Preview of the selected node's output: tables (with a plot of any
    numeric column), figures, numbers, verdicts, report sections and
    reports.
  - *Run*, *Run to here*, *Stop*, *Auto-run*: in the background, with the
    engine, cache and logs of `trifola run`; reports go to `results/` and
    appear in Results. Before running, the problems of the patch are listed.
  - The open patch is saved by itself every 30 s and before each run in
    `patches/.recovery/`; after a crash the section offers to bring the
    changes back.
  - Patches that come with the library can be copied into the project.
- Library section: nodes by category with their generated page, the
  project's own nodes first, unreadable node files listed with the reason,
  *New node…* (a working example in the project's `nodes/`), *Check node*
  (the checks of `trifola node check`), *Add to patch*.
- `trifola.engine.editing`: every edit of a patch as a pure function, with
  links checked as the plan checks them; `trifola.engine.reference`: node
  reference pages and the new-node template.
- Edit and Patch menus; new shortcuts listed with F1.

### Fixed

- After a run, a check of the patch that arrived late (on a slower computer)
  showed the nodes as *Cached* instead of the run's *Done*, *Warning* or
  *Failed*; a node now keeps its run's outcome while its result is the same.
- Wrapped texts placed in centred rows (under the logo on the welcome page,
  in empty views) were cut above and below.
- The bundled `analisi_completa` patch is laid out so its nodes no longer
  overlap (positions only: the computation is unchanged).


### Added — stage 3, the first interface

- Main window with six sections in a sidebar: Project, Data and Results work;
  Patch and Library say they arrive in stage 4; Settings holds the theme and
  the default Python environment, nothing else. Every action has a keyboard
  shortcut, listed with F1.
- TRIFOLA's own palette, light (“paper and ink”) and dark (“humus”), one
  violet accent, three data colours; colour never carries a meaning alone:
  every state has a shape and a word. Inter 4.1 is bundled (four static
  weights, 1.7 MB, SIL Open Font Licence) so the window looks the same on
  macOS and Linux.
- Project: create or open, recent projects, editable description; linked
  sessions with the state of their sheets and of their files, checked in the
  background; a moved session is located again by its fingerprints, a
  changed one is offered for import again; campaigns; the latest runs.
- Data: import in the background; the whole recording drawn with pyqtgraph
  (peak decimation, gaps, undeclared gaps, reboots, saturation) with the
  environment and the diary on the same time axis; initial hours and
  excluded windows dragged on the plot; the eleven checks with their
  evidence, the notices, the diary and the segments; the review sheet with
  origin per field, uncertain fields marked, Accept, correction with reason,
  Confirm, Revert and history; campaign links confirmed one by one.
- Results: the Markdown reports in `results/` with their figures, a filter,
  and two reports side by side.
- Import record (`trifola-import` 1.0, `reviews/<session>/import.json`): the
  notices, check results and recording labels of the last import, so the
  interface shows them without reading the session again.
- `reopen_session`: a linked session rebuilt from its cached sample tables
  and its small files. `trifola.core.settings`: the user's settings file,
  shared by the interface and `trifola env default`.
- Every text goes through Qt's translation system; a `.qm` file for the
  system's language is loaded at start when present.


### Added — stage 2, the engine without the interface

- Node kit (`trifola-sdk`): `NODE` declarations read from source without
  importing and checked in full; pin types (the design's, plus namespaced
  ones); values `Scalar`, `Verdict`, `Table`, `Figure`, `ReportSection`,
  `Report` and `Data`, stored as files with JSON descriptors; the run context
  `ctx` (progress, log, warnings, cancellation, work folder, seed, power
  result); the worker process; `python -m trifola_sdk.check` for a node's
  declaration, documentation, example and power check.
- Engine (`trifola.engine`): patch files (`trifola-patch` 1.0); a registry of
  nodes by identifier and version (same major only); plans with every link
  checked and every fingerprint computed before running (node code or whole
  node package, normalised parameters, content of source files, upstream
  fingerprints, review versions, reader and kit versions, seed); a result
  cache committed atomically; worker processes on a loopback socket with JSON
  lines, data passed through files; parallel execution, failures that block
  only what depends on them, crashed workers detected, cancellation; a record
  of every run in `logs/`.
- Python environments: conda, micromamba, pyenv, project virtual
  environments and the system Python are found and probed; node, project and
  general default levels; the command that installs the kit is shown, never
  run on the user's behalf.
- `trifola run PATCH --project DIR [--set NODE.PARAM=VALUE]`, `trifola node
  check FILE [--python PATH]`, `trifola env list|check|default`.
- Provisional October nodes (`trifola.library.october`) and the bundled
  patch `analisi_completa`: the October 2026 analysis re-run as a patch, with
  its scripts kept verbatim. The regression test finds the reference numbers
  of 29 October 2026 identical.

### Added — stage 1, reading and checking USNEA sessions

- `trifola.core.usnea`: reader of the USNEA session format, revision 1.2,
  which also reads revisions 1.0 and 1.1 with the allowances the format lists
  for them, and refuses an unknown major revision. It reads the manifest,
  the daily samples files, `buchi.csv`, `ambiente.csv` and `diario.jsonl`;
  sorts and deduplicates unconsolidated sessions; recomputes µV from the raw
  code; cuts each recording into continuous segments; and compares every
  statement of the manifest and of `buchi.csv` with the files. Each departure
  is a notice with a stable code, a severity and the paragraph of the format.
- `trifola.core.checks`: the eleven automatic checks of the design document,
  with the proposals they lead to (role, initial transient, windows to
  exclude) and the evidence behind each.
- `trifola.core.review`: the review sheet, format `trifola-review` 1.0, with
  per-field origin (auto with evidence, manual with date and reason),
  uncertain fields to look at before confirming, versions and revert.
- `trifola.core.campaign`: `campaigns.json`, links proposed from organism name
  and MAC address, always to be confirmed; a declared gap between sessions.
- `trifola.core.project`: the project folder, `sessions.json` (format
  `trifola-sessions` 1.0, sessions linked by relative path and fingerprints),
  and the import of a session into a project.
- `trifola.core.cache` and `trifola.core.fingerprint`: Parquet copies of the
  samples, named by a BLAKE2b fingerprint of reader version and files.
- `trifola import SESSION [--project DIR]`: reads and checks a session and
  prints a report; with `--project` it links the session, caches the samples
  and proposes review sheets and campaigns. Exit status 0, 1 (a check
  failed), 3 (refused).
- A project may be created in a folder that already holds other files
  (`trifola run` does so); those files and an existing `.gitignore` are left
  untouched.
- Tests: a builder of synthetic sessions and a coverage matrix that fails if
  any case of the format document has no test; the session written by
  USNEA 1.5 is the real fixture.

### Changed

- The USNEA format this build is written for is revision 1.2 (was 1.0).
- A wrong count in the manifest is a finding, not a reason to refuse the
  session: counts have no bounds in the manifest model.

### Fixed

- CI on macOS: the `macos-14` image was retired by GitHub on 2 November 2026;
  both jobs now run on `macos-15` (Apple Silicon).
- CI annotations: `actions/checkout` moved to v5 and `actions/setup-python` to
  v6, which run on Node.js 24; the previous majors ran on the deprecated
  Node.js 20.

### Added — stage 0, foundations

- Repository with two distributions: the application (`trifola`) and the node
  kit (`trifola-sdk`), in one uv workspace with a lock file covering macOS on
  Apple Silicon and Linux.
- Package layout `core`, `engine`, `library`, `cli`, `gui`, each with its
  responsibility and import boundary stated in its docstring.
- Layer rules enforced by `tests/test_architecture.py`, with a power check
  showing the checker detects violations.
- `trifola.core.revisions`: the `major.minor` revision rule of the file
  formats, shared with the USNEA session format.
- `trifola` command with `--version` and `info`; `import`, `run` and `node`
  reserved, each stating the stage in which it arrives.
- `trifola-gui`: an empty main window, opened and closed by a smoke test on
  both platforms.
- Checks: ruff (lint and formatting), mypy in strict mode, pytest with
  Hypothesis and coverage; `scripts/check.sh` runs them all.
- Continuous integration on GitHub Actions: macOS 15 (Apple Silicon) and
  Ubuntu 24.04, Python 3.12 and 3.13, with every extra; plus a headless job on
  both platforms that installs no interface and checks that tests and the
  command line still run.
- `gui-test` extra: `pytest-qt` travels with PySide6, because without a Qt
  binding it stops the whole test session.
- Documentation for contributors: conventions, development set-up, decisions.
