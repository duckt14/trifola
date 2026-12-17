# Discovery packages

A discovery package is **a claim with everything needed to check it**. It
is made from one run of a patch: the run is the container, and in it are one
or more claims, each tied to what supports it. Whoever receives it can check
that nothing changed, and do the analysis again to see whether they get the
same.

This page describes discovery packages as delivered so far: what they hold,
how they are written, and the command line. Doing an analysis again
(`mycelia discovery rerun`) and the windows of the interface come next.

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
  discovery.json            "mycelia-discovery" 1.0: claims, data, run, versions
  README.md                 the claims in words, and how to check them
  LICENSE.txt, SHA256SUMS
  ro-crate-metadata.json    Provenance Run Crate (RO-Crate 1.1, profiles 0.5)
  method/
    patch.json              the patch exactly as it ran
    run.json                every node: parameters, seed, version, when computed
    nodes/                  the code of every node used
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
`Dockerfile` is there; it is not needed to check a discovery.

**The results expected** are every verdict, the fingerprint of every
output's content (tables by their columns, values, units and meta, not by
the bytes of their files; figures and reports, made for people, are kept but
not fingerprinted), the tables the claims rest on, and the reports.

`ro-crate-metadata.json` describes all of this as a *Provenance Run Crate*:
the patch is the workflow, each node a step with its code as the tool, the
run an action whose object is the data and whose result is what is expected,
each node's execution an action of its own.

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
```

`claims` and `create` run the patch first: from the cache when nothing
changed, so the claims are those of the results you see. A patch is named as
the project keeps it, or given as a file, or as a template of the library
(then `--set load.session=NAME` says which session it reads). A discovery is
made only from a run where every node finished.
