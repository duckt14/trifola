# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The patch templates of the library: what they are, and that they run.

Each template is a bundled patch whose ``view["template"]`` is its card in
the gallery (title, question, what it needs and gives, the parameters the
gallery fills in) and whose frames explain its steps. They are written by
``support/templates.py``; on the October session they run from start to end.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime
from typing import Any

import pytest

from mycelia.cli.commands import LIBRARY, bundled_patches, registry_for
from mycelia.core.project import Project
from mycelia.engine import editing
from mycelia.engine import templates as gallery
from mycelia.engine.patch import Patch, PatchNode
from mycelia.engine.registry import Registry
from mycelia.engine.runner import Engine
from mycelia_sdk.declaration import Declaration
from support import templates
from support.regression import ARCHIVE, SESSION, october_project
from support.station import days_with_environment, reference_week

WHEN = datetime(2026, 11, 30, 12, tzinfo=UTC)


def test_the_templates_are_what_the_builder_writes() -> None:
    built = templates.build()
    assert set(built) <= set(bundled_patches())
    for name, patch in built.items():
        assert templates.path_of(name).read_text("utf-8") == templates.text(patch)


@pytest.mark.parametrize("name", [t.__name__ for t in templates.TEMPLATES])
def test_a_template_explains_itself(name: str) -> None:
    patch = Patch.load(bundled_patches()[name])
    card: dict[str, Any] = patch.view["template"]
    for key in ("title", "question", "gives"):
        assert card[key] and card[key][0].isupper(), key
    assert card["needs"][0] == "session"
    for slot, places in card["slots"].items():
        for key, param in places:
            node = patch.node(key)
            assert node is not None and param in node.params, (slot, key, param)
    frames = editing.frames(patch)
    assert len(frames) >= 3 and all(f.title and f.text for f in frames)
    # every node sits in a frame, and frames do not overlap
    for node in patch.nodes:
        x = node.position[0]
        assert any(
            f.rect[0] <= x and x + 216 <= f.rect[0] + f.rect[2] for f in frames
        ), node.key
    lefts = sorted(f.rect[0] for f in frames)
    widths = {f.rect[0]: f.rect[2] for f in frames}
    assert all(a + widths[a] < b for a, b in itertools.pairwise(lefts))
    # every link joins pins that exist and fit, and every parameter exists
    registry = Registry([LIBRARY])

    def lookup(node: PatchNode) -> Declaration | None:
        return registry.resolve(node.node, node.version).declaration

    for link in patch.links:
        without = editing.remove_links(patch, [link])
        assert editing.link_problem(without, link, lookup) is None, link
    for node in patch.nodes:
        declared = set(registry.resolve(node.node, node.version).declaration.params)
        assert set(node.params) <= declared, (node.key, set(node.params) - declared)


@pytest.fixture(scope="module")
def engines(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Engine, str]]:
    """An engine on each session the templates run on, by kind."""
    root = tmp_path_factory.mktemp("templates")
    found = {}
    if ARCHIVE.is_file():
        project = october_project(
            root / "october", {"carpoforo": 3600.0, "elettrodi": 3600.0}
        )
        found["october"] = (project, SESSION)
    # the station's reference day: four electrodes on one logger, one clock
    week = reference_week(root / "station")
    project = Project.create(root / "station" / "project", "Station")
    project.import_session(week, when=WHEN)
    found["station"] = (project, week.name)
    # two made-up weeks with a daily rhythm and the environment every minute
    week = days_with_environment(root / "days" / "03_week", days=14, rate=0.2)
    project = Project.create(root / "days" / "project", "Days")
    project.import_session(week, when=WHEN)
    found["days"] = (project, week.name)
    # three made-up days a sample a second: the trains of pulses are short
    week = days_with_environment(root / "pulses" / "04_week", days=3)
    project = Project.create(root / "pulses" / "project", "Pulses")
    project.import_session(week, when=WHEN)
    found["pulses"] = (project, week.name)
    # the same two weeks as two sessions of one campaign
    project = Project.create(root / "campaign" / "project", "Campaign")
    for name, first in (("05_week", 0), ("06_week", 7)):
        week = days_with_environment(
            root / "campaign" / name, days=7, rate=0.2, first=first
        )
        project.import_session(week, when=WHEN)  # proposes the campaigns
    found["campaign"] = (project, "")
    return {
        kind: (Engine(p.folder, registry_for(p.folder), workers=4), session)
        for kind, (p, session) in found.items()
    }


RUNS_ON = {
    "propagation": "station",
    "environment": "days",
    "responses": "days",
    "rhythms": "days",
    "phase": "days",
    "states": "days",
    "states_in_time": "days",
    "signal_motifs": "days",
    "sequence_motifs": "pulses",
    "long_campaign": "campaign",
}
"""Where each template runs in the tests; October for the others. October's
channels were not recorded on one clock, it has no environment, and its ten
hours hold no daily rhythm."""


def ready(name: str, session: str) -> Patch:
    """A template filled in as the gallery would, for ``session``."""
    patch = Patch.load(bundled_patches()[name])
    for key, param in patch.view["template"]["slots"]["session"]:
        patch = patch.with_params(key, **{param: session})
    return patch


@pytest.mark.parametrize("name", [t.__name__ for t in templates.TEMPLATES])
def test_a_template_runs_on_a_real_session(
    name: str, engines: dict[str, tuple[Engine, str]]
) -> None:
    kind = RUNS_ON.get(name, "october")
    if kind not in engines:
        pytest.skip("the October recordings are not here")
    engine, session = engines[kind]
    if kind == "campaign":
        project = Project.open(engine.project)
        [campaign] = gallery.campaign_roles(project, gallery.session_roles(project))
        template = next(
            t for t in gallery.templates(bundled_patches()) if t.name == name
        )
        patch = gallery.filled(
            template,
            campaign.sessions[0],
            {"specimen": "living specimen"},
            campaign.sessions,
        )
        assert [n.key for n in patch.nodes if n.node.endswith("load_session")] == [
            "load",
            "load_2",
        ]
    else:
        patch = ready(name, session)
    result = engine.run(engine.plan(patch))
    stopped = {k: o.error for k, o in result.outcomes.items() if o.error}
    assert result.ok, stopped
    assert result.outcomes["report"].headline.startswith("Report written")
