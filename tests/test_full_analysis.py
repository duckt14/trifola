"""Stage 4b.4b: the October analysis rebuilt on library nodes, with its report.

The bundled patch ``full_analysis`` runs through the real engine on the
October recordings. They come in through a small project node that hands on
the recordings the tests read (the program itself has no reader of the old
format: the importers come with stage 4c); everything after it is the patch
as shipped. The report, written in Italian, must give the October key
numbers row for row and value for value; the one difference is explained
below.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from mycelia.cli.commands import LIBRARY, bundled_patches, registry_for
from mycelia.core.project import Project
from mycelia.engine.patch import Patch, PatchNode
from mycelia.engine.runner import Engine, State
from mycelia_sdk import RecordingSet
from mycelia_sdk.series import PREPARED
from mycelia_sdk.values import decode, encode
from support import full_analysis
from support.regression import ARCHIVE, HERE, october_recordings

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)

SOURCE_NODE = '''"""The October recordings, as the tests prepared them (tests only)."""

from mycelia_sdk.series import load_session

NODE = {
    "id": "tests.input.october_recordings",
    "name": "October recordings",
    "category": "Input",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"recordings": {"type": "RecordingSet"}},
    "params": {"folder": {"type": "path", "default": ""}},
}


def run(inputs, params, ctx):
    return {"recordings": load_session({"folder": params["folder"]})}
'''

SETTLING_S = {"carpoforo": 3600.0, "cortocircuito": 0.0, "elettrodi": 3600.0}
"""What the October review would have written: an hour for the electrodes,
nothing for the shorted input, which has none to settle."""

OCTOBER_LABELS = {
    "pendenza di Allan, cortocircuito": "pendenza di Allan, Shorted input",
    "pendenza di Allan, carpoforo": "pendenza di Allan, Fruiting body",
    "rumore dello strumento a 5 s": "rumore dello strumento a 5 s",
    "carpoforo sopra lo strumento a 5 s": "Fruiting body sopra lo strumento a 5 s",
    "carpoforo sopra lo strumento a 600 s": "Fruiting body sopra lo strumento a 600 s",
    "pendenza spettrale del carpoforo": "pendenza spettrale di Fruiting body",
    "il preparato e' stazionario ora per ora": "Fruiting body stazionario ora per ora",
    "spettrogramma contro «Shorted input»": "spettrogramma contro «Shorted input»",
    "polarita' carpoforo contro elettrodi": (
        "polarità Fruiting body contro Electrodes in water"
    ),
    "la stessa, a parita' di ampiezza": "la stessa, a parità di ampiezza",
    "il controllo «Elettrodi» e' accoppiato": (
        "il controllo «Electrodes in water» è accoppiato"
    ),
    "il controllo «Cortocircuito» e' accoppiato": (
        "il controllo «Shorted input» è accoppiato"
    ),
    "ricerca eventi: finestra e soglia": "ricerca eventi: finestra e soglia",
    "ricerca eventi: esito": "ricerca eventi: esito",
    "scelta della scala temporale": "scelta della scala temporale",
}
"""October label -> label in the rebuilt report, where they are not the
same words with the recording's name in place of the October one."""

NAMES = {
    "carpoforo": "Fruiting body",
    "cortocircuito": "Shorted input",
    "elettrodi": "Electrodes in water",
}

PER_RECORDING = {
    "durata utile": "durata utile",
    "buchi nella registrazione": "buchi nella registrazione",
    "durata mediana degli eventi (fase 1)": "durata mediana dei disturbi",
    "impulsi brevi": "impulsi brevi",
    "ampiezza degli impulsi": "ampiezza degli impulsi",
    "impulsi positivi": "impulsi positivi",
    "durata mediana degli impulsi": "durata mediana degli impulsi",
}

EXPLAINED = {
    "NO (vedi il passo 3.5)": "NO (vedi la sua sezione)",
}
"""Values that differ in words, not in substance: October pointed to its
step 3.5, a report of nodes points to the control's own section."""


def ascii_accents(text: str) -> str:
    """October wrote accents as apostrophes; the rebuilt report writes them."""
    for accented, plain in (("è", "e'"), ("é", "e'"), ("à", "a'"), ("ì", "i'"),
                            ("ò", "o'"), ("ù", "u'")):  # fmt: skip
        text = text.replace(accented, plain)
    return text


def table_after(text: str, heading: str) -> list[tuple[str, str]]:
    """The two-column table under a heading of a Markdown document."""
    rows: list[tuple[str, str]] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == heading
            continue
        if inside and line.startswith("| ") and not line.startswith("| |"):
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if len(cells) == 2:
                rows.append((cells[0], cells[1]))
    return rows


def expected_rows() -> list[tuple[str, str]]:
    """The October key numbers, with the labels of the rebuilt report."""
    reference = (HERE / "reference" / "numeri_chiave.md").read_text("utf-8")
    rows = []
    for label, value in table_after(reference, "Numeri chiave"):
        if label in OCTOBER_LABELS:
            ours = OCTOBER_LABELS[label]
        else:
            name, _, what = label.partition(": ")
            ours = f"{NAMES[name.lower()]}: {PER_RECORDING[what]}"
        rows.append((ours, EXPLAINED.get(value, value)))
    return rows


def test_the_bundled_patch_is_what_the_builder_writes() -> None:
    assert full_analysis.PATH.read_text("utf-8") == full_analysis.text()
    assert bundled_patches()["full_analysis"] == full_analysis.PATH
    patch = Patch.load(full_analysis.PATH)
    report = [link for link in patch.links if link.target == "report"]
    assert sum(1 for k in report if k.target_pin == "figures") == 5
    analysed = {k.source for k in report if k.target_pin == "sections"}
    with_section = {
        n.key
        for n in patch.nodes
        if "section"
        in registry_for(Path()).resolve(n.node, n.version).declaration.outputs
    }
    # every section reaches the report, but the controls' spectra
    assert analysed == with_section - set(full_analysis.UNREPORTED)


@pytest.fixture(scope="module")
def october_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("full")
    recordings = october_recordings(root / "raw")
    reviewed = RecordingSet(
        tuple(
            recordings[name].with_meta(transient_s=SETTLING_S[name], reviewed=True)
            for name in ("carpoforo", "cortocircuito", "elettrodi")
        )
    )
    prepared = root / "prepared"
    prepared.mkdir()
    descriptor = encode("RecordingSet", reviewed, prepared, "recordings")
    (prepared / PREPARED).write_text(json.dumps(descriptor), encoding="utf-8")

    project = Project.create(root / "project", "October")
    (project.folder / "nodes").mkdir(exist_ok=True)
    (project.folder / "nodes" / "october_recordings.py").write_text(SOURCE_NODE)
    shipped = Patch.load(full_analysis.PATH)
    nodes = tuple(
        PatchNode(
            "load", "tests.input.october_recordings", "1.0.0", {"folder": str(prepared)}
        )
        if n.key == "load"
        else n
        for n in shipped.nodes
    )
    patch = Patch("full_analysis", nodes, shipped.links)
    engine = Engine(project.folder, registry_for(project.folder), workers=4)
    results = {}
    for language in ("it", "en"):
        result = engine.run(engine.plan(patch.with_params("report", language=language)))
        assert result.ok, {k: o.error for k, o in result.outcomes.items() if o.error}
        folder = result.outcomes["report"].folder
        assert folder is not None
        stored = json.loads((folder / "outputs.json").read_text("utf-8"))
        report = decode(stored["report"], folder)
        results[language] = {
            "result": result,
            "text": (report.folder / report.main).read_text("utf-8"),
            "folder": report.folder,
        }
    return results


@october_data
def test_the_italian_report_gives_the_october_key_numbers(
    october_run: dict[str, Any],
) -> None:
    text = october_run["it"]["text"]
    ours = [
        (ascii_accents(a), ascii_accents(b))
        for a, b in table_after(text, "Numeri chiave")
    ]
    expected = [(ascii_accents(a), ascii_accents(b)) for a, b in expected_rows()]
    assert sorted(ours) == sorted(expected)
    assert "I conteggi non vanno confrontati fra loro" in text
    assert "non hanno traduzione" not in text


@october_data
def test_the_report_is_complete_and_honest(october_run: dict[str, Any]) -> None:
    text = october_run["en"]["text"]
    for heading in ("Key numbers", "Warnings", "Figures", "Sections"):
        assert f"## {heading}" in text
    assert "## What is missing" not in text
    figures = sorted(
        p.name for p in (october_run["en"]["folder"] / "figures").iterdir()
    )
    assert [n for n in figures if n.endswith(".png")] == [
        "01_noise_characterisation.png",
        "02_spectra_and_stability.png",
        "03_what_the_instrument_records.png",
        "04_does_the_activity_come_in_bouts.png",
        "05_the_shape_of_the_pulses.png",
    ]
    assert len([n for n in figures if n.endswith(".svg")]) == 5
    # the warnings of the nodes reach the report: the two controls are not
    # coupled, and the drift test on locally found pulses says nothing
    assert text.count("guardrail.control.coupling") == 2
    assert "guardrail.power.checked" in text
    # every origin section says what it excludes, and never more
    assert text.count("it does not show that they are biological") >= 2
    claims = text.replace("it does not show that they are biological", "")
    assert not re.search(r"\b(is|are) biological\b", claims)
    result = october_run["en"]["result"]
    assert result.outcomes["report"].state in (State.DONE, State.WARNING)


def test_a_report_says_what_is_missing(tmp_path: Path) -> None:
    """A section whose node failed is named in the report, which still runs."""
    project = Project.create(tmp_path / "project", "Missing")
    nodes_folder = project.folder / "nodes"
    nodes_folder.mkdir(exist_ok=True)
    (nodes_folder / "breaks.py").write_text(
        '''"""Fails on purpose."""
NODE = {"id": "tests.check.breaks", "name": "Breaks", "category": "Tests",
        "version": "1.0.0", "sdk": ">=0.1.dev0,<1", "inputs": {},
        "outputs": {"section": {"type": "ReportSection"}}, "params": {}}


def run(inputs, params, ctx):
    raise RuntimeError("on purpose")
'''
    )
    patch = Patch(
        "missing",
        (
            PatchNode(
                "notes",
                "mycelia.reports.text_section",
                "1.0.0",
                {"title": "Set-up", "text": "One pair."},
            ),
            PatchNode("broken", "tests.check.breaks", "1.0.0"),
            PatchNode("report", "mycelia.reports.report", "1.0.0", {"language": "it"}),
        ),
        (),
    )
    from mycelia.engine.patch import Link

    patch = Patch(
        patch.name,
        patch.nodes,
        (
            Link("notes", "section", "report", "sections"),
            Link("broken", "section", "report", "sections"),
        ),
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    plan = engine.plan(patch)
    result = engine.run(plan)
    assert result.outcomes["broken"].state is State.FAILED
    report = result.outcomes["report"]
    assert report.state is State.WARNING
    assert report.fingerprint != plan.nodes["report"].fingerprint
    assert ("inputs.missing", "ran without: broken.section") in report.warnings
    folder = report.folder
    assert folder is not None
    stored = json.loads((folder / "outputs.json").read_text("utf-8"))
    value = decode(stored["report"], folder)
    text = (value.folder / value.main).read_text("utf-8")
    assert "## Quello che manca" in text and "broken (section)" in text
    assert "on purpose" in text and "One pair." in text
    # once the broken node is mended, the report is made again, complete
    (nodes_folder / "breaks.py").write_text(
        (nodes_folder / "breaks.py")
        .read_text()
        .replace(
            'raise RuntimeError("on purpose")',
            "from mycelia_sdk import ReportSection\n"
            '    return {"section": ReportSection("Mended")}',
        )
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    again = engine.run(engine.plan(patch))
    assert again.outcomes["report"].state is State.DONE, again.outcomes["report"].error


def test_every_sentence_of_the_library_has_its_italian() -> None:
    import ast

    from mycelia_sdk.report import catalogue

    italian = catalogue("it")
    lacking = []
    for root in (LIBRARY, Path(__file__).parents[1] / "sdk" / "src" / "mycelia_sdk"):
        for path in sorted(root.rglob("*.py")):
            if "october" in path.parts:
                continue
            for call in ast.walk(ast.parse(path.read_text("utf-8"))):
                if not isinstance(call, ast.Call) or not call.args:
                    continue
                name = getattr(call.func, "id", getattr(call.func, "attr", ""))
                first = call.args[0]
                if (
                    name in ("say", "t")
                    and isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                    and first.value not in italian
                ):
                    lacking.append(f"{path.name}: {first.value}")
    assert lacking == []
    for english, translated in italian.items():
        assert sorted(re.findall(r"\{[^}]*\}", english)) == sorted(
            re.findall(r"\{[^}]*\}", translated)
        ), english
