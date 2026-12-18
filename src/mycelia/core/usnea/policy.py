# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What a reader tolerates, by format revision.

The revision table of the format (section 2) lists, for sessions written by
older versions of USNEA, the ways in which they may depart from revision 1.2.
This module turns that list into named switches, so every check states which
tolerance it relies on instead of comparing revision numbers itself.

A tolerated departure is still reported, as information, so that whoever
reads the import report knows the session was read with an allowance.
"""

from __future__ import annotations

from dataclasses import dataclass

from mycelia.core.notices import Notices, Severity
from mycelia.core.revisions import Revision


@dataclass(frozen=True, slots=True)
class Policy:
    """The allowances that apply to one session.

    Attributes:
        revision: The revision the session declares.
        counts_may_include_monitoring: Revisions 1.0 and 1.1: the manifest's
            counts, boots, configurations and gaps may include the monitoring
            that preceded the recording, so they may be larger than, or start
            before, what the files contain.
        legacy_environment: Revision 1.0: environmental nodes have
            ``riavvii`` instead of ``avvii`` and no ``pacchetti``.
        organisms_may_list_absent: Revision 1.0: an organism may list fewer
            nodes than took part, the rest being named only in the report.
        boot_start_gaps_may_be_missing: Revision 1.0: after a reboot, the
            samples from 1 to the first one received may be missing without a
            row in ``buchi.csv``.
        has_file_list: Revision 1.1 onwards: the manifest lists every file.
        gaps_only_for_organisms: Revision 1.1 onwards: ``buchi.csv`` has rows
            for organism nodes only.
    """

    revision: Revision
    counts_may_include_monitoring: bool
    legacy_environment: bool
    organisms_may_list_absent: bool
    boot_start_gaps_may_be_missing: bool
    has_file_list: bool
    gaps_only_for_organisms: bool

    @classmethod
    def for_revision(cls, revision: Revision) -> Policy:
        """The allowances for a session of this revision (major 1)."""
        is_1_0 = revision < Revision(1, 1)
        return cls(
            revision=revision,
            counts_may_include_monitoring=revision < Revision(1, 2),
            legacy_environment=is_1_0,
            organisms_may_list_absent=is_1_0,
            boot_start_gaps_may_be_missing=is_1_0,
            has_file_list=not is_1_0,
            gaps_only_for_organisms=not is_1_0,
        )

    def report(
        self,
        notices: Notices,
        tolerated: bool,
        code: str,
        message: str,
        *,
        node: int | None = None,
        file: str | None = None,
        rule: str | None = None,
    ) -> None:
        """Record a departure: information if tolerated, otherwise a warning."""
        if tolerated:
            notices.add(
                code,
                Severity.INFO,
                f"{message} Tolerated for revision {self.revision} "
                "(format, section 2).",
                node=node,
                file=file,
                rule="2",
            )
        else:
            notices.add(
                code, Severity.WARNING, message, node=node, file=file, rule=rule
            )
