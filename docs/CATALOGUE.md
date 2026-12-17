# Catalogues of motifs

A catalogue keeps the motifs an organism repeats, so that what is found in one
project can be compared with what was found before: by the same person in
other organisms, or by other people who study the same species. Its purpose
is scientific: each entry says exactly what was found, how, in what, by whom,
and why it is not chance, and how far it has held since.

This page describes catalogues: their files and rules, the two nodes that
propose entries and look for them in new data, how a person decides, the
Motif catalogue section of the interface and the command line.

The motif catalogue is not the Library: the Library lists the nodes (the
analyses MYCELIA can run); the motif catalogue keeps what those analyses
found in organisms.

## What a catalogue holds

An **entry** is a family of motifs found beyond chance (by *Motif families*,
or by *Event sequence motifs* for rhythms). It holds:

| Part | What it says |
| --- | --- |
| Name and kind | A name a person gives; `shape` (of a series) or `rhythm` (of intervals between events). |
| Organism | Its kind (fungus, plant, lichen…), genus and species, or *not identified yet* with a description: taken from the campaign's description (`mycelia organism`). |
| Method | The node that found it and its major version, what counted as alike (`shape`, `centred` or `raw`), the series it was found in (`dispersion (MAD), windows of 600 s`; `intervals between events (…)`), the points of the signature. |
| Prototype | The family's typical member (its medoid), how far members lie from it point by point, the shortest, median and longest member, how many motifs and occurrences. |
| Against chance | The test, its outcome and its p value, as the node said them. |
| Context | An hour or a condition it prefers, if one was found. |
| Detector | What *Motif detector export* gives a device for it, if exported. |
| Provenance | Who found it, when, in which project, organism and sessions, and where the data can be had if they were shared as a package. |
| Status | `catalogued`, or `retired` with the reason. |

A **sighting** is a later match of a new motif with an entry: when, in which
organism and sessions, how close it came (the distance the method measures),
how often chance comes as close (p), and who saw it.

A **reproduction** is the analysis an entry rests on, done again by someone
on the same data from a discovery package ([DISCOVERY.md](DISCOVERY.md)):
at which level it came (identical, equivalent, conclusions confirmed,
different), whether the claim held, who and when. A sighting checks the
phenomenon; a reproduction checks the work.

## The rules

- **Only what a person reviewed is catalogued.** Nodes propose; a person
  decides. Any family found against chance may be catalogued: whether a motif
  is real is shown by sightings, not decided in advance.
- **Entries are compared only when computed the same way.** The method is
  part of the entry; two methods compare when the node, its major version,
  the comparison, the series and the points are all the same. A shape found
  in an activity index is not compared with one found in a state index.
- **Matches never change an entry.** They add sightings.
- **An entry is never overwritten.** Renaming it, adding a note, giving the
  address of its data, retiring it: each adds a version, with the reason, and
  every version stays. A retired entry stays too, marked. What was found
  (organism, method, prototype, evidence) cannot be changed: a new finding is
  a new entry.
- **The closest organisms first.** A new motif is compared with entries of
  the same species, then of the same genus, then of the same kind. Only
  sightings in the same species (in the same genus, for an entry known only
  by its genus) count towards how far an entry holds.
- **How far it holds is said in words, not as a score:** *found once, not yet
  seen again*; *found again in the same organism (3 sessions)*; *seen in 4
  organisms of Schizophyllum commune, in 9 sessions, by 2 people*.

## The nodes: propose, match

Both nodes follow *Motif families* in the templates *Motifs in the signal*
and *Motifs in trains of pulses*, and both take the families, the shapes
they were made from and the recordings (whose campaign and organism they
read: describe the organism first, in the Data section or with `mycelia
organism set`).

**Catalogue propose** turns each family found beyond chance (with at least
*Fewest members* motifs) into a proposed entry: the prototype is the
family's medoid, its spread the root mean square of the members' distance
from it, point by point. A continuum of forms, or motifs too few to test,
gives no proposal. A proposal from an organism not described, or from
recordings of different organisms, is made but cannot be accepted until
that is put right.

**Catalogue match** compares each family (a family of one included) with
the entries of the catalogues chosen in *Catalogues*: all (yours and those
received), yours only, or one received. Only entries found the same way and
in an organism of the same kind at least are compared; entries found in
these same recordings are left out (a motif is not a sighting of itself).
The distance is that of *Motif families* (warping within a band, per
point), between the family's medoid and the entry's prototype; p is how
often copies of the medoid with its spectrum and random phases come as
close (*Surrogates* of them), corrected together (Benjamini-Hochberg). A
family matches when q is at most *Significance* and its median duration
lies within the entry's durations widened by *Duration factor*; the match
proposed is the one of the closest organism (species, then genus, then
kind), then the most significant. When the organism is not described the
node compares nothing and says so: the rest of the analysis goes on.

The catalogues a node compares with are copied into the project's cache
before it runs, and their content enters its fingerprint: when a catalogue
changes, the node's result is stale and runs again.

## Deciding

After every run, what the nodes propose waits in the project, in
`catalogue/proposals.json` (`mycelia-catalogue-proposals` 1.0). The same
proposal made again (the same patch run twice) is not proposed twice, and a
decision stays. A person then:

- **accepts** a proposed entry, giving it a name of their own: it enters
  their catalogue, with who found it, when (the run's time), in which
  project and sessions;
- **records** a proposed sighting in their catalogue (a sighting of an
  entry of a received catalogue is kept in theirs);
- or **declines** either, with the reason; it stays in the project, marked.

## The Motif catalogue section

The section sits after Results in the sidebar (Ctrl+6) and has two tabs.

**To decide** lists what the runs of the open project propose. Choose one
to see it: a new entry with its prototype drawn (the band around it shows
how far its members lie from it), its organism, durations, method and
test; a sighting with the entry it matches, how closely the organisms
agree, its distance, p and q. *Accept…* asks a name of your own and who
found it; *Record…* who saw it; *Decline…* why. A proposal from an organism
not described cannot be accepted: *Describe the organism* opens the Data
section. *Show those already decided* lists the others too, with what was
decided. After a run that proposed something, the Patch section says so,
with a button that opens this tab.

**Catalogues** lists your catalogue and those received, with their
entries (*Show retired entries* adds the retired ones). An entry shows its
prototype, how far it holds, every fact of its finding, its versions and its
sightings. Entries of your catalogue can be edited (*Edit…*: name, notes,
context, data address, with the reason, as a new version) or retired
(*Retire…*, with the reason); received ones are kept as they came.
*Share…* writes the chosen catalogue as a package (authors, licence, folder,
and a .zip if wanted); *Receive…* keeps a catalogue someone shared (its
.zip, or `catalogue.json` in its folder).

In a patch, the parameter *Catalogues* of *Catalogue match* offers all
catalogues, yours only, or each received catalogue by name.

## Where catalogues live

Catalogues live outside projects, beside MYCELIA's settings (on Linux
`~/.config/mycelia/catalogues/`, on macOS
`~/Library/Application Support/MYCELIA/catalogues/`; `MYCELIA_SETTINGS` moves
both):

```
catalogues/
  mine/                     your own catalogue, made with its first entry
    catalogue.json
    entries/<id>.json       one entry, every version
    sightings/<id>.json     the sightings of an entry
  received/<name>/          each catalogue received, as it came, read-only
```

Several catalogues are consulted at once: yours and every one received.
Received catalogues are kept exactly as they came, with who shared them and
when; you cannot change them. Receiving the same catalogue again (a newer
copy, same id) replaces the earlier copy; your own is never replaced.

Every file says what it is (`"format"`) and its revision (`"revision"`):
`mycelia-catalogue`, `mycelia-catalogue-entry` and
`mycelia-catalogue-sightings`, revision 1.0. A later minor revision reads
here; a later major revision is refused with a request to update MYCELIA.

## Sharing a catalogue

`mycelia catalogue export` writes a catalogue as a package, as recordings
are ([SHARING.md](SHARING.md)): the catalogue's own files, plus

| File | What it holds |
| --- | --- |
| `entries.csv` | One row per entry as it is now: organism, method (as one key: equal keys compare), durations, members, test, provenance, credibility. |
| `prototypes.csv` | Each prototype point by point, with its spread. |
| `versions.csv` | Every version of every entry, and why it changed. |
| `sightings.csv` | Every sighting recorded in the catalogue. |
| `README.md` | The catalogue in words, entry by entry. |
| `LICENSE.txt` | CC BY 4.0 (others credit you) or CC0 1.0 (no condition). |
| `croissant.json` | Croissant 1.1: the four tables as record sets. |
| `SHA256SUMS` | The fingerprint of every file: `sha256sum -c SHA256SUMS`. |

Your catalogue, called *My catalogue* at home, leaves as *Catalogue of*
followed by its authors. Each entry can give the address of the package of
its data (`package` in its provenance), so that anyone can look at the
recordings it was found in.

## The command line

```
mycelia catalogue list [--catalogue NAME] [--retired]
mycelia catalogue show ENTRY [--catalogue NAME]
mycelia catalogue export --out FOLDER --author "Name <https://orcid.org/...>"
                         [--catalogue NAME] [--licence cc-by-4.0|cc0-1.0] [--zip]
mycelia catalogue import FOLDER-OR-ZIP
mycelia catalogue retire ENTRY --because "why"
mycelia catalogue example (--out FOLDER | --mine)

mycelia catalogue proposals --project FOLDER [--all]
mycelia catalogue accept PROPOSAL --project FOLDER --name "a name"
                         [--author "Name <https://orcid.org/...>"] [--notes ...]
mycelia catalogue record PROPOSAL --project FOLDER [--author ...] [--notes ...]
mycelia catalogue decline PROPOSAL --project FOLDER --because "why"
```

A proposal is named by its id or its first eight characters. Without
`--author`, the keeper of your catalogue is credited (the first author
named), or else the author you share packages with.

An entry is named by its id or by its first eight characters. When the same
start names entries of two catalogues, `--catalogue` (`mine`, or a
catalogue's name or id) says which. `retire` acts only on your own
catalogue.

`example` writes a catalogue of three made-up entries (two shapes of
*Schizophyllum commune* and a rhythm of an unidentified lichen) and one
sighting, to try the commands before anything is catalogued: as a package
with `--out` (then `import` it), or into your own catalogue with `--mine`.
Their names begin with *Example* and their notes say they are not findings.
The two shapes are recorded as found in `dispersion (MAD), windows of 600 s`,
the activity the motif templates search: *Catalogue match* compares new
motifs of *Schizophyllum commune* with them.
To keep your real catalogue clean, try `--mine` with `MYCELIA_SETTINGS`
pointing to a scratch folder.
