# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A small chart using every kind of thing a chart holds, for the tests."""

from __future__ import annotations

import numpy as np

from mycelia_sdk.charts import Chart, Heatmap, Label, Mark, Panel, Series


def sample_chart() -> Chart:
    t = np.linspace(0, 10, 50)
    return Chart(
        title="A title",
        subtitle="what it shows",
        footer="a note",
        rows=2,
        columns=2,
        panels=(
            Panel(
                0,
                0,
                title="A",
                note="a note above",
                x_label="time (s)",
                y_label="value",
                x_range=(0.0, 10.0),
                y_range=(-1.5, 1.5),
                series=(
                    Series("line", t, np.sin(t), label="sine"),
                    Series("points", t[::5], np.cos(t[::5]), colour="series1"),
                    Series("area", np.array([0, 1, 1, 0.0]), np.array([0, 0, 1, 1.0])),
                ),
                marks=(Mark("vline", 5.0), Mark("hspan", -0.2, 0.2, alpha=0.1)),
                labels=(Label("peak", 1.57, 1.0, dy=6),),
                legend=True,
            ),
            Panel(
                0,
                1,
                x_log=True,
                y_log=True,
                x_range=(0.1, 100.0),
                y_range=(0.01, 10.0),
                y_ticks=((1.0, "one"), (10.0, "ten")),
                series=(Series("line", np.array([0.1, 1, 10, 100.0]), np.ones(4)),),
            ),
            Panel(
                1,
                0,
                columns=2,
                heatmap=Heatmap(
                    np.tile(np.arange(4.0), (3, 1)),
                    np.tile(np.arange(3.0)[:, None] + 1, (1, 4)),
                    np.array([[1.0, 2.0, 4.0], [0.5, 1.0, np.nan]]),
                    ("#000000", "#ffffff"),
                    0.25,
                    4.0,
                    log=True,
                    label="ratio",
                ),
                shares_x_with=0,
            ),
        ),
        meta={"row_heights": [0.4, 0.3]},
    )
