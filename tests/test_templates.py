"""The patch templates of the library: what they are, and that they run.

Each template is a bundled patch whose ``view["template"]`` is its card in
the gallery (title, question, what it needs and gives, the parameters the
gallery fills in) and whose frames explain its steps. They are written by
``support/templates.py``; on the October session they run from start to end.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest

from mycelia.cli.commands import LIBRARY, bundled_patches, registry_for
from mycelia.engine import editing
from mycelia.engine.patch import Patch, PatchNode
from mycelia.engine.registry import Registry
from mycelia.engine.runner import Engine
from mycelia_sdk.declaration import Declaration
from support import templates
from support.regression import ARCHIVE, SESSION, october_project

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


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
def october(tmp_path_factory: pytest.TempPathFactory) -> Engine:
    root = tmp_path_factory.mktemp("templates")
    project = october_project(root, {"carpoforo": 3600.0, "elettrodi": 3600.0})
    return Engine(project.folder, registry_for(project.folder), workers=4)


@october_data
@pytest.mark.parametrize("name", [t.__name__ for t in templates.TEMPLATES])
def test_a_template_runs_on_a_real_session(name: str, october: Engine) -> None:
    patch = Patch.load(bundled_patches()[name]).with_params("load", session=SESSION)
    result = october.run(october.plan(patch))
    stopped = {k: o.error for k, o in result.outcomes.items() if o.error}
    assert result.ok, stopped
    assert result.outcomes["report"].headline.startswith("Report written")
