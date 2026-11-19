"""Allow ``python -m mycelia`` as a synonym of the ``mycelia`` command."""

from mycelia.cli.main import main

raise SystemExit(main())
