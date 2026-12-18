# Discovery packages

A discovery package is **a claim with everything needed to check it**. It
is made from one run of a patch: the run is the container, and in it are one
or more claims, each tied to what supports it. Whoever receives it can check
that nothing changed, and do the analysis again to see whether they get the
same.

This page describes discovery packages: what they hold, how they are
written, how they are done again and what the receipt of a reproduction
says, the windows of the interface and the command line.

## Claims

A claim says, in a sentence, what the run found. It is of one of three
kinds:

| Kind | For example |
| --- | --- |
| **positive** (*found*) | A rhythm of about 24 h, stronger than the background would give. |
| **negative** (*not found*) | No hidden oscillation: a plain return to the level describes the activity. |
| **descriptive** (*described*) | The activity rises at night. |

MYCELIA drafts one claim per verdict of the run, with the test, its p, its
cautions and whether its power was checked, and one per entry of the motif
catalogue that was accepted from this run. Verdicts of tests that were not
made (*not tested*, *not compared*) are not drafted. The kind is drafted from
the outcome (*no …*, *nothing …* make a negative claim; an outcome that
decides neither way, or has no p, a descriptive one); you choose which claims
to keep, change their kind, say them in your own words, and add descriptive
claims of your own.

A negative result is worth as much as a positive one, as long as the test
could have found what it did not find: that is why every claim says whether
the test's power was checked.

## What a discovery holds

```
<name>/
  discovery.json            "mycelia-discovery" 1.1: claims, data, run, versions
  README.md                 the claims in words, and how to check them
  LICENSE.txt, SHA256SUMS
  ro-crate-metadata.json    Provenance Run Crate (RO-Crate 1.1, profiles 0.5)
  method/
    patch.json              the patch exactly as it ran
    run.json                every node: parameters, seed, version, when computed,
                            the works it cites
    nodes/                  the code of every node used, and references.json:
                            the works those nodes cite (CSL-JSON)
    catalogues/             the copies of the catalogues compared with, if any
    environment/            environment.json, requirements.txt, Dockerfile
  data/                     the data package, when it travels inside
  data-reference.json       otherwise: where the data are, and their fingerprint
  expected/
    verdicts.json           every verdict of the run
    fingerprints.json       the content fingerprint of every output
    outputs/<node>/         the tables the claims rest on (Parquet)
    reports/<node>/         the reports
```

**The data** are the sessions the patch read, with their review (excluded
windows, roles, annotations), as an open package ([SHARING.md](SHARING.md)).
Up to 200 MB they travel inside (`--embed auto`, with `--limit-mb` to change
the limit; `always` and `never` decide it yourself). Larger, they are written
beside the discovery, in `<name>_data/`, and the discovery refers to them by
their **fingerprint**, the SHA-256 of their `SHA256SUMS`, and by their
address once published (`--data-url`, a DOI's address at best): whoever gets
them can check that they are exactly those, review included. A discovery
keeps the names its analysis used (they are in its results); notes can be
removed or changed as for any package (`--texts`).

**The method** is the patch as it ran, each node's parameters and seed, the
code of every node (the project's own nodes as well as the library's), the
copies of the catalogues of motifs a node compared with, and the
environment: the version of Python, the system, every library with its
version, MYCELIA's own. A parameter that names a file on your computer
leaves as the file's name only. For those who want a container, a
`Dockerfile` is there; it is not needed to check a discovery. The published
works the nodes rest on travel with their code (`method/nodes/references.json`),
and the README lists them under *What the method rests on*.

**The results expected** are every verdict, the fingerprint of every
output's content (tables by their columns, values, units and meta, not by
the bytes of their files; figures and reports, made for people, are kept but
not fingerprinted), the tables the claims rest on, and the reports.

`ro-crate-metadata.json` describes all of this as a *Provenance Run Crate*:
the patch is the workflow, each node a step with its code as the tool, the
run an action whose object is the data and whose result is what is expected,
each node's execution an action of its own. The works a node's code cites are
its tool's `citation`.

## Versions

A discovery keeps its id across versions. A new version (`--version-of ID`,
with `--changes` saying what changed) lists the versions before it, with
their fingerprints. In the project only a small record of each version is
kept, in `discoveries/<id>.json`; the packages are written where you choose.
When the data did not change and were referred to, a new version refers to
them again instead of writing them twice.

Published on Zenodo, a discovery fits its versions: Zenodo gives each
version a DOI of its own and one DOI for all of them, and accepts up to 100
files per record, which is why MYCELIA also writes the `.zip` (`--zip`).

## Checking

`mycelia discovery verify FOLDER` checks every file against its SHA-256,
and the data: inside, or beside (found by their folder's name), or where
`--data` says. It says whether they are the data the discovery was made
from. `sha256sum -c SHA256SUMS` checks the files without MYCELIA.

## Doing it again

`mycelia discovery rerun FOLDER --into NEW-FOLDER` does a discovery again:

1. it checks the discovery (every file against its SHA-256) and its data
   (inside, beside, or where `--data` says): they must be the data it was
   made from;
2. it makes a new project in `NEW-FOLDER`, imports the data package with
   its review (excluded windows, roles, settling, notes, organisms), and
   copies the discovery's method into its `discovery/` folder;
3. it runs the patch with **the code of the nodes in the discovery**, not
   the nodes installed here (when they differ, the receipt says so), with
   the catalogues the discovery compared with, not yours. A folder a node
   exported to is now in the project's `exports/`. With
   `--rebuild-environment` it first rebuilds the discovery's environment in
   the project's `environment/` (with `uv` when installed, which also
   fetches the very version of Python; otherwise with this Python): the
   discovery's libraries at their versions, those of MYCELIA's window and
   development left out, then MYCELIA's kit. It needs the network and some
   room; without it, the nodes run in MYCELIA's own environment;
4. it compares what it obtained with what the discovery expected, and says
   it at one of four levels, the same for everybody:

| Level | What it means |
| --- | --- |
| **identical** | Every output has the same content fingerprint: the same calculation, to the bit. |
| **equivalent** | Every verdict has the same outcome, and every number of the verdicts (p, statistic) and of the claims' tables agrees to a millionth, in proportion (as when another numpy or another processor rounds differently). |
| **conclusions confirmed** | Every verdict has the same outcome, though some numbers differ more (as when a library draws other random numbers). |
| **different** | At least one verdict changed its outcome, or a node did not finish: what changed is listed. |

Each claim is said to have **held** or not: a claim on a verdict holds when
the verdict has the same outcome; a claim on a catalogued entry when the
same family is proposed again; a descriptive claim of one's own words is
not tested.

A reproduction is not a sighting. A **sighting** finds the same phenomenon
in new data, and checks nature; a **reproduction** does the same calculation
on the same data, and checks the work. Both are needed.

## The receipt

Doing it again writes `reproduction.json` (`mycelia-reproduction` 1.0) in
the new project: which discovery (its id, version and fingerprint, the
data's fingerprint), the level, each claim and whether it held, the
differences, the outputs whose content is not exactly the one expected, the
notes (a node's code that differs from the library here, a seed that
changed), the environment it ran in, who did it and when, and the content
fingerprint of every output obtained. It is **sealed**: its last field is
the SHA-256 of all the others, so that a receipt changed after it was
written is noticed (`mycelia discovery receipt`).

Sent back to the discovery's authors, `mycelia discovery record RECEIPT`
keeps it in their catalogue of motifs: one reproduction for each claim that
rests on a catalogued entry, beside its sightings
(`reproductions/<entry>.json`). An entry then says how far it holds also
through them: *reproduced by 1 person*, or *1 reproduction did not confirm
it*.

## The windows

Everything above is also done from the interface, in two places.

**Results → *Make a discovery package…*** Choose a report in the list (a
report of a run, with its record) and press the button. MYCELIA runs the
patch of that report again, from the cache when nothing changed, and refuses
if the patch, its nodes or its data changed since the report was made: the
claims must be those of the results you are looking at. A window then goes
through eight steps:

1. *What it is*: the title, and optionally a description and keywords.
2. *Claims*: each verdict of the run, and each catalogue entry accepted from
   it, drafted as a claim. Keep those you make, choose their kind (*found*,
   *not found*, *described*), say them in your own words, or add a
   description of your own. The last column says what the claim rests on:
   the test, its p, whether its power was checked.
3. *Authors and licence*: names with an ORCID or a link if you have one, and
   CC BY 4.0 or CC0. Both are remembered for the next time, as for sharing
   recordings.
4. *The data*: inside if small enough (up to 200 MB, which you can change),
   always inside, or always beside it; where they are or will be published;
   and whether the notes leave as written or are left out (names cannot be
   renamed: they are in the results).
5. *Version*: a new discovery, or a new version of one written before from
   this project, with what changed.
6. *Folder*: where the discovery is written, and optionally a .zip as well.
7. *Review*: a last look at what it will say and hold, with anything still
   missing.
8. *Writing*: the discovery is written and checked against its SHA-256 sums.

**Results → *Open a discovery package…*** Choose the `discovery.json` of a
discovery someone sent you. The window shows its claims and checks it at
once: its files, and its data (when they travel apart, the folder beside it
is found by itself, or you choose it). *Do it again* makes a new project
where you say, runs the patch with the discovery's own nodes, optionally in
its environment rebuilt (it needs the network and some room), and shows the
level reached and whether each claim held. The new project can then be
opened, and the receipt shown.

**Motif catalogue → *Record a reproduction…*** Receipts sent back to you
are kept in your catalogue from here, as `mycelia discovery record` does,
and the entries' pages show them in a table beside the sightings.

## The command line

```
mycelia discovery claims --project P --patch NAME [--set KEY.PARAM=VALUE]
mycelia discovery create --project P --patch NAME [--set ...] --out FOLDER
                         --title "…" --author "Name <https://orcid.org/…>"
                         [--claim ID[=KIND]]... [--words ID=TEXT]... [--say TEXT]...
                         [--description …] [--keyword …] [--licence cc-by-4.0|cc0-1.0]
                         [--embed auto|always|never] [--limit-mb 200] [--data-url URL]
                         [--texts FILE] [--format csv|parquet|both]
                         [--version-of ID --changes "…"] [--zip]
mycelia discovery list --project P
mycelia discovery show FOLDER
mycelia discovery verify FOLDER [--data FOLDER]
mycelia discovery rerun FOLDER --into NEW-FOLDER [--data FOLDER]
                        [--author "Name <https://orcid.org/…>"] [--rebuild-environment]
mycelia discovery receipt RECEIPT
mycelia discovery record RECEIPT [--notes "…"]
```

`claims` and `create` run the patch first: from the cache when nothing
changed, so the claims are those of the results you see. A patch is named as
the project keeps it, or given as a file, or as a template of the library
(then `--set load.session=NAME` says which session it reads). A discovery is
made only from a run where every node finished.
