"""The MYCELIA node kit: everything a node may use, and nothing more.

A node is a Python file with a literal ``NODE`` declaration and a ``run``
function. This package provides the pin types, the run context (progress,
logging, cancellation, the working folder, the seed), the worker process
that executes nodes, and the tools that check a node and its power test.

The kit is installed into whichever Python environment the user chooses for
running nodes, so it depends on as little as possible and never on the
MYCELIA application itself.
"""

from mycelia_sdk._version import __version__

__all__ = ["__version__"]
