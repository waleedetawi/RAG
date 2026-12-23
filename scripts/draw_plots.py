"""Draws the README plots from docs/plots/data.json and map.csv, for light and dark pages.

`uv run --group plots python scripts/draw_plots.py`
"""

import csv
import json
import os
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

import matplotlib as mpl
import numpy as np
from fontTools.ttLib import TTFont
from matplotlib import font_manager
from matplotlib import pyplot as plt
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch, Rectangle

OUT = Path("docs/plots")
FONTS = Path("web/node_modules/@fontsource/alegreya-sans/files")
DATA: dict[str, Any] = json.loads((OUT / "data.json").read_text(encoding="utf-8"))
WIDE, HALF = 8.6, 5.6
SETUPS = {
    "memory": "AI model alone",
    "vector": "Vector search",
    "hybrid": "Hybrid search",
    "agent": "FaunaGraph",
}

# Both sets pass the colour-blind and contrast checks on their own background.
MODES: dict[str, dict[str, str]] = {
    "light": {
        "surface": "#ffffff",
        "ink": "#1f2328",
        "soft": "#59636e",
        "grid": "#e4e8ec",
        "rest": "#c3ccd3",
        "teal": "#0086a0",
        "pale": "#7fc2cf",
        "orange": "#e5651b",
        "low": "#dff1f4",
        "high": "#00566a",
    },
    "dark": {
        "surface": "#0d1117",
        "ink": "#f0f6fc",
        "soft": "#9198a1",
        "grid": "#262c36",
        "rest": "#4a535e",
        "teal": "#1b9db5",
        "pale": "#0f5c6b",
        "orange": "#e76624",
        "low": "#12303a",
        "high": "#8fdcec",
    },
}
C = MODES["light"]


def use_app_font() -> None:
    """The same typeface as the app. Its web files are turned into ones matplotlib can read."""
    folder = Path(mpl.get_cachedir()) / "faunagraph"
    folder.mkdir(parents=True, exist_ok=True)
    for weight in ("400-normal", "500-normal", "700-normal", "400-italic"):
        source = FONTS / f"alegreya-sans-latin-{weight}.woff"
        if not source.exists():
            raise SystemExit("Run `npm --prefix web ci` first: the plots use the app's font.")
        target = folder / f"{weight}.ttf"
        font = TTFont(source)
        font.flavor = None
        font.save(target)
        font_manager.fontManager.addfont(target)
    plt.rcParams.update(
        {"font.family": "Alegreya Sans", "font.size": 13, "svg.fonttype": "path",
         "svg.hashsalt": "faunagraph", "axes.unicode_minus": False}
    )  # fmt: skip


def canvas(width: float, height: float, columns: int = 1, rows: int = 1) -> tuple[Figure, Any]:
    figure, axes = plt.subplots(rows, columns, figsize=(width, height), facecolor=C["surface"])
    for axis in np.atleast_1d(axes).flat:
        axis.set_facecolor(C["surface"])
        axis.tick_params(colors=C["soft"], length=0, labelsize=12.5)
        for side in axis.spines.values():
            side.set_visible(False)
    return figure, axes


def heading(figure: Figure, title: str, note: str) -> None:
    """The finding first, then what is measured."""
    height = figure.get_figheight()
    figure.text(
        0.02, 1 - 0.12 / height, title, fontsize=17, fontweight=700, color=C["ink"], va="top"
    )
    figure.text(0.02, 1 - 0.50 / height, note, fontsize=12.5, color=C["soft"], va="top")


def bars(
    axis: Axes, names: list[str], values: list[float], colors: list[str], label: Callable[..., str],
    limit: float = 1.3, thickness: float = 0.6,
) -> None:  # fmt: skip
    """Horizontal bars with a square start, a rounded end and the value beside it."""
    axis.set_ylim(len(names) - 0.4, -0.6)
    axis.set_xlim(0, limit * max(values))
    axis.set_yticks(range(len(names)), names, color=C["ink"])
    axis.set_xticks([])
    for row, (value, color) in enumerate(zip(values, colors, strict=True)):
        rounded(axis, 0, row, value, thickness, color)
        axis.annotate(
            label(value), (value, row), (6, 0), textcoords="offset points", va="center",
            color=C["ink"], fontsize=12.5,
        )  # fmt: skip


def rounded(
    axis: Axes, left: float, row: float, width: float, thickness: float, color: str
) -> None:
    """Drawn in screen units, so the corner is round whatever the scale of the axis is."""
    if width <= 0:
        return
    axis.figure.canvas.draw()
    start = axis.transData.transform((left, row - thickness / 2))
    end = axis.transData.transform((left + width, row + thickness / 2))
    wide, tall = end[0] - start[0], abs(end[1] - start[1])
    radius = min(4 * axis.figure.dpi / 72 * 0.9, wide / 2, tall / 2)
    x0, y0 = start[0], min(start[1], end[1])
    x1, y1 = x0 + wide, y0 + tall
    path = mpl.path.Path
    points = [(x0, y0), (x1 - radius, y0), (x1, y0), (x1, y0 + radius), (x1, y1 - radius),
              (x1, y1), (x1 - radius, y1), (x0, y1), (x0, y0)]  # fmt: skip
    codes = [path.MOVETO, path.LINETO, path.CURVE3, path.CURVE3, path.LINETO, path.CURVE3,
             path.CURVE3, path.LINETO, path.CLOSEPOLY]  # fmt: skip
    corners = axis.transData.inverted().transform(points)
    axis.add_patch(mpl.patches.PathPatch(path(corners, codes), facecolor=color, linewidth=0))


def grid(axis: Axes, which: str) -> None:
    axis.grid(axis=which, color=C["grid"], linewidth=0.8)
    axis.set_axisbelow(True)


def legend(figure: Figure, items: list[tuple[str, str]], inches: float = 0.86) -> None:
    """Colour names in one row, `inches` below the top."""
    handles = [Rectangle((0, 0), 1, 1, facecolor=color, linewidth=0) for color, _ in items]
    drawn = figure.legend(
        handles,
        [name for _, name in items],
        loc="upper left",
        bbox_to_anchor=(0.02, 1 - inches / figure.get_figheight()),
        ncols=len(items),
        frameon=False,
        fontsize=12.5,
        handlelength=0.9,
        handleheight=0.9,
        columnspacing=1.6,
        handletextpad=0.5,
        borderpad=0,
        borderaxespad=0,
    )
    for text in drawn.get_texts():
        text.set_color(C["ink"])


def cells(
    axis: Axes, rows: list[str], columns: list[str], values: list[list[float]], size: float = 14
) -> None:
    """A grid of shares: the darker, the higher."""
    colors = LinearSegmentedColormap.from_list("teal", [C["low"], C["teal"], C["high"]])
    for row, line in enumerate(values):
        for column, share in enumerate(line):
            fill = colors(float(share))  # A whole number would be read as a position in the map.
            axis.add_patch(
                FancyBboxPatch(
                    (column + 0.03, row + 0.06),
                    0.94,
                    0.88,
                    linewidth=0,
                    facecolor=fill,
                    boxstyle="round,pad=0,rounding_size=0.05",
                    mutation_aspect=2,
                )
            )
            axis.text(
                column + 0.5,
                row + 0.52,
                "<1%" if 0 < share < 0.005 else f"{100 * share:.0f}%",
                ha="center",
                va="center",
                fontsize=size,
                fontweight=700,
                color=readable_on(fill),
            )
    axis.set_xlim(0, len(columns))
    axis.set_ylim(len(rows), 0)
    axis.xaxis.tick_top()
    axis.set_xticks([i + 0.5 for i in range(len(columns))], columns, color=C["ink"], fontsize=13)
    axis.set_yticks([i + 0.5 for i in range(len(rows))], rows, color=C["ink"], fontsize=13)


def readable_on(color: Any) -> str:
    red, green, blue = mpl.colors.to_rgb(color)
    parts = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (red, green, blue)
    ]
    light = 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    return "#0d1117" if light > 0.2 else "#ffffff"


# --- Results ------------------------------------------------------------------------------


def outcome() -> Figure:
    figure, axis = canvas(WIDE, 3.5)
    figure.subplots_adjust(left=0.18, right=0.98, top=0.66, bottom=0.03)
    heading(
        figure,
        "FaunaGraph is right far more often, and almost never wrong",
        "What happened to 127 questions with known answers, in each setup",
    )
    names = {"teal": "Right", "rest": "Said it could not answer", "orange": "Wrong or incomplete"}
    legend(figure, [(C[color], name) for color, name in names.items()])
    rows = DATA["answers"]["outcome"]
    axis.set_xlim(0, 104)
    axis.set_ylim(3.6, -0.6)
    axis.set_yticks(range(4), SETUPS.values(), color=C["ink"], fontsize=13.5)
    axis.set_xticks([])
    for row, setup in enumerate(SETUPS):
        total = sum(rows[setup].values())
        left = 0.0
        for kind, color in (("right", "teal"), ("none", "rest"), ("wrong", "orange")):
            share = 100 * rows[setup][kind] / total
            axis.barh(row, max(share - 0.35, 0), 0.62, left=left, color=C[color], linewidth=0)
            inside = share >= 6
            axis.text(
                left + 1.2 if inside else left + share + 0.6,
                row,
                f"{share:.0f}%",
                va="center",
                fontsize=13,
                fontweight=700,
                color=readable_on(C[color]) if inside else C["ink"],
            )
            left += share
    return figure


def categories() -> Figure:
    figure, axis = canvas(WIDE, 4.5)
    figure.subplots_adjust(left=0.27, right=0.98, top=0.74, bottom=0.03)
    heading(
        figure,
        "The family tree wins on lists and relationships. On plain text it has no edge",
        "Share of questions answered correctly, by kind of question",
    )
    found, size = DATA["answers"]["category"], DATA["answers"]["size"]
    cells(
        axis,
        [f"{kind.capitalize()} ({size[kind]})" for kind in size],
        list(SETUPS.values()),
        [[found[setup][kind] for setup in SETUPS] for kind in size],
    )
    return figure


def fame() -> Figure:
    figure, axis = canvas(HALF, 3.7)
    figure.subplots_adjust(left=0.27, right=0.94, top=0.66, bottom=0.13)
    heading(
        figure,
        "It copes with animals few people know",
        "Correct answers, by how well known the animal is",
    )
    legend(figure, [(C["teal"], "Well known"), (C["orange"], "Few people know it")])
    rows = DATA["answers"]["fame"]
    for row, setup in enumerate(SETUPS):
        known, rare = (100 * rows[setup][k] for k in ("well-known", "lesser-known"))
        axis.plot([known, rare], [row, row], color=C["rest"], linewidth=2, zorder=1)
        for value, color in ((known, "teal"), (rare, "orange")):
            axis.scatter(
                value, row, s=110, color=C[color], edgecolor=C["surface"], linewidth=2, zorder=3
            )
        first, last = sorted((known, rare))
        axis.annotate(f"{first:.0f}%", (first, row), (-9, 0), textcoords="offset points",
                      ha="right", va="center", color=C["ink"])  # fmt: skip
        axis.annotate(f"{last:.0f}%", (last, row), (9, 0), textcoords="offset points",
                      va="center", color=C["ink"])  # fmt: skip
    axis.set_xlim(0, 104)
    axis.set_ylim(3.5, -0.5)
    axis.set_yticks(range(4), SETUPS.values(), color=C["ink"], fontsize=13)
    axis.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    grid(axis, "x")
    return figure


def seconds() -> Figure:
    figure, axis = canvas(HALF, 3.7)
    figure.subplots_adjust(left=0.27, right=0.96, top=0.74, bottom=0.17)
    heading(
        figure,
        "The price is about two more seconds",
        "Every answer as a dot. The line marks the median",
    )
    spread = np.random.default_rng(3)
    for row, setup in enumerate(SETUPS):
        values = np.array(DATA["answers"]["seconds"][setup])
        color = C["teal"] if setup == "agent" else C["rest"]
        shown = values[values <= 11]
        axis.scatter(shown, row + spread.uniform(-0.24, 0.24, len(shown)), s=15, color=color,
                     alpha=0.6, linewidth=0)  # fmt: skip
        middle = float(np.median(values))
        axis.plot([middle, middle], [row - 0.36, row + 0.36], color=C["ink"], linewidth=2.5)
        axis.annotate(f"{middle:.1f} s", (middle, row - 0.36), (4, 1), textcoords="offset points",
                      va="bottom", color=C["ink"], fontsize=12)  # fmt: skip
    axis.set_ylim(3.5, -0.75)
    axis.set_xlim(0, 11)
    axis.set_yticks(range(4), SETUPS.values(), color=C["ink"], fontsize=13)
    axis.set_xticks([0, 2, 4, 6, 8, 10], ["0", "2", "4", "6", "8", "10 s"])
    hidden = sum(v > 11 for s in SETUPS for v in DATA["answers"]["seconds"][s])
    if hidden:
        axis.set_xlabel(f"{hidden} slower answers are not shown", color=C["soft"], fontsize=11.5)
    grid(axis, "x")
    return figure


# --- Search -------------------------------------------------------------------------------


def ranks() -> Figure:
    figure, axis = canvas(HALF, 3.9)
    figure.subplots_adjust(left=0.35, right=0.98, top=0.72, bottom=0.03)
    heading(
        figure,
        "Keywords beat meaning alone here",
        "24 descriptions: is the right animal among the first results?",
    )
    methods = ["Vectors only", "Keywords only", "Both", "Both, then reranked"]
    shown = [1, 3, 5, 10]
    cells(
        axis,
        methods,
        ["First", "First 3", "First 5", "First 10"],
        [[DATA["ranks"][method][k - 1] for k in shown] for method in methods],
    )
    return figure


def width() -> Figure:
    """Measured on the earlier film version of this project, which had 2 million passages."""
    figure, axis = canvas(HALF, 3.9)
    figure.subplots_adjust(left=0.11, right=0.72, top=0.76, bottom=0.17)
    heading(
        figure,
        "The usual setting quietly fails at scale",
        "Share of the true best 10 found, on 162,000 and 2 million film passages",
    )
    small = {32: 91.88, 64: 96.59, 128: 98.53, 256: 99.59}
    large = {64: 82.67, 128: 89.59, 256: 94.56, 512: 97.18, 1024: 98.31}
    for values, color in ((small, "rest"), (large, "teal")):
        axis.plot(list(values), list(values.values()), color=C[color], linewidth=2.2, marker="o",
                  markersize=8, markeredgecolor=C["surface"], markeredgewidth=1.6)  # fmt: skip
    axis.axhline(95, color=C["soft"], linewidth=1.3, dashes=(5, 3.5), zorder=1)
    axis.annotate("Target 95%", (1024, 95), (8, 0), textcoords="offset points", va="center",
                  color=C["ink"], annotation_clip=False)  # fmt: skip
    axis.annotate("2 million\npassages", (1024, 98.31), (8, 0), textcoords="offset points",
                  va="center", color=C["ink"], annotation_clip=False, linespacing=1.0)  # fmt: skip
    axis.annotate("162,000 passages", (256, 99.59), (0, 8), textcoords="offset points",
                  ha="center", color=C["ink"], annotation_clip=False)  # fmt: skip
    axis.annotate("usual: 128", (128, 89.59), (9, -5), textcoords="offset points", va="top",
                  color=C["ink"])  # fmt: skip
    axis.annotate(
        "used here: 512",
        (512, 97.18),
        (-7, 6),
        textcoords="offset points",
        ha="right",
        color=C["ink"],
    )
    axis.set_xscale("log", base=2)
    axis.set_xticks([32, 64, 128, 256, 512, 1024], ["32", "64", "128", "256", "512", "1024"])
    axis.minorticks_off()
    axis.set_ylim(80, 101.5)
    axis.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    axis.set_xlabel("Search width (ef)", color=C["soft"])
    grid(axis, "y")
    return figure


def speed() -> Figure:
    """Measured on the earlier film version of this project, like `width`."""
    figure, axis = canvas(HALF, 3.9)
    figure.subplots_adjust(left=0.40, right=0.97, top=0.76, bottom=0.06)
    heading(
        figure,
        "6 times faster than checking everything",
        "Median time of one search, on 162,000 and 2 million film passages",
    )
    names = [
        "162,000: full scan",
        "162,000: vector graph",
        "2 million: full scan",
        "2 million: vector graph",
    ]
    colors = [C["rest"], C["teal"]] * 2
    bars(axis, names, [9.0, 3.7, 56.0, 9.3], colors, lambda v: f"{v:.1f} ms", thickness=0.5)
    return figure


def steps() -> Figure:
    figure, axis = canvas(WIDE, 4.7)
    figure.subplots_adjust(left=0.40, right=0.97, top=0.75, bottom=0.11)
    heading(figure, "Lists are found almost at once. Reading text takes longer",
            "Where the time went in the nine recorded demo answers")  # fmt: skip
    kinds = [
        ("planner", "Plan (AI)", "teal"),
        ("tool", "Search and rank (this computer)", "orange"),
        ("writer", "Write (AI)", "pale"),
    ]
    legend(figure, [(C[color], name) for _, name, color in kinds])
    rows = sorted(DATA["steps"], key=lambda r: sum(r.get(k, 0) for k, *_ in kinds))
    axis.set_ylim(len(rows) - 0.4, -0.6)
    longest = max(sum(r.get(k, 0) for k, *_ in kinds) for r in rows) / 1000
    axis.set_xlim(0, longest * 1.04)
    for row, item in enumerate(rows):
        left = 0.0
        for kind, _, color in kinds:
            value = item.get(kind, 0) / 1000
            axis.barh(
                row, max(value - longest * 0.004, 0), 0.6, left=left, color=C[color], linewidth=0
            )
            left += value
    axis.set_yticks(range(len(rows)), [r["question"] for r in rows], color=C["ink"], fontsize=12.5)
    axis.xaxis.set_major_formatter(lambda v, _: f"{v:.0f} s" if v else "0")
    axis.xaxis.set_major_locator(mpl.ticker.MaxNLocator(integer=True, nbins=6))
    grid(axis, "x")
    return figure


# --- Data ---------------------------------------------------------------------------------


def squares(values: list[float], x: float, y: float, w: float, h: float) -> list[tuple[float, ...]]:
    """A squarified treemap: areas in proportion, shapes as close to square as possible."""
    if not values:
        return []
    scale = w * h / sum(values)
    sizes = [v * scale for v in values]
    placed: list[tuple[float, ...]] = []

    def worst(row: list[float], side: float) -> float:
        total = sum(row)
        return max(max(side**2 * r / total**2, total**2 / (side**2 * r)) for r in row)

    while sizes:
        side = min(w, h)
        row = [sizes[0]]
        while len(row) < len(sizes) and worst([*row, sizes[len(row)]], side) <= worst(row, side):
            row.append(sizes[len(row)])
        thick = sum(row) / side
        at = 0.0
        for size in row:
            length = size / thick
            placed.append((x, y + at, thick, length) if w >= h else (x + at, y, length, thick))
            at += length
        if w >= h:
            x, w = x + thick, w - thick
        else:
            y, h = y + thick, h - thick
        sizes = sizes[len(row) :]
    return placed


def treemap() -> Figure:
    figure, axis = canvas(WIDE, 5.9)
    wide, tall = WIDE * 0.96, 5.9 * 0.79
    figure.subplots_adjust(left=0.02, right=0.98, top=0.85, bottom=0.06)
    species = DATA["species"]
    heading(
        figure,
        "Two of every three known animal species are insects",
        "Living species in the database, by area."
        f" The orange box is every mammal: {species['Mammals']:,}",
    )
    insects = [
        "Beetles",
        "Flies",
        "Butterflies and moths",
        "Ants, bees and wasps",
        "True bugs",
        "Other insects",
    ]
    axis.set_xlim(0, wide)
    axis.set_ylim(tall, 0)
    axis.set_xticks([])
    axis.set_yticks([])
    # Insects are kept together, so their share of the whole can be seen.
    others = sorted((n for n in species if n not in insects), key=lambda n: -species[n])
    others.sort(key=lambda n: n == "Everything else")
    groups = [sorted(insects, key=lambda n: -species[n]), others]
    left = 0.0
    unnamed = []
    for names in groups:
        across = wide * sum(species[n] for n in names) / sum(species.values())
        boxes = squares([species[n] for n in names], left, 0, across, tall)
        for name, (x, y, w, h) in zip(names, boxes, strict=True):
            color = C["teal"] if name in insects else C["rest"]
            color = C["orange"] if name == "Mammals" else color
            axis.add_patch(
                Rectangle((x + 0.015, y + 0.015), w - 0.03, h - 0.03, facecolor=color, linewidth=0)
            )
            if not write_inside(axis, name, f"{species[name]:,}", (x, y, w, h), readable_on(color)):
                unnamed.append(f"{name.lower()} {species[name]:,}")
        left += across
    figure.text(
        0.02, 0.018, f"Boxes without a name: {', '.join(unnamed)}", fontsize=12, color=C["soft"]
    )
    return figure


def write_inside(axis: Axes, name: str, number: str, box: tuple[float, ...], color: str) -> bool:
    """Write a name and number in a box, on more lines if needed. False if they do not fit."""
    x, y, w, h = box
    words = name.split()
    for lines in range(1, len(words) + 1):
        rows = np.array_split(words, lines)
        text = "\n".join(" ".join(row) for row in rows)
        title = axis.text(
            x + 0.1, y + 0.09, text, color=color, fontsize=13, fontweight=700, va="top",
            linespacing=1.05,
        )  # fmt: skip
        extent = title.get_window_extent(axis.figure.canvas.get_renderer())
        corners = axis.transData.inverted().transform(extent)
        if corners[1][0] <= x + w - 0.1 and corners[0][1] + 0.26 <= y + h - 0.05:
            axis.text(x + 0.1, corners[0][1] + 0.05, number, color=color, fontsize=12, va="top")
            return True
        title.remove()
    return False


def status() -> Figure:
    figure, axis = canvas(WIDE, 3.6)
    figure.subplots_adjust(left=0.20, right=0.84, top=0.66, bottom=0.03)
    heading(
        figure,
        "Amphibians are in the most trouble",
        "Animals with a backbone. Fewer than 1 in 100 insects or spiders here have a status",
    )
    ramp = LinearSegmentedColormap.from_list("danger", [C["rest"], C["orange"]])
    kinds = [
        ("Least concern", ["least concern"], 0.0),
        ("Near threatened", ["near threatened"], 0.22),
        ("Vulnerable", ["vulnerable"], 0.5),
        ("Endangered", ["endangered"], 0.74),
        ("Critical", ["critically endangered", "extinct in the wild"], 1.0),
    ]
    legend(figure, [(mpl.colors.to_hex(ramp(at)), name) for name, _, at in kinds])
    rows = {}
    for name in ("Mammals", "Birds", "Reptiles", "Amphibians", "Fish"):
        found = DATA["status"][name]
        total = sum(v for k, v in found.items() if k != "data deficient")
        rows[name] = ([sum(found[s] for s in which) / total for _, which, _ in kinds], total)
    names = sorted(rows, key=lambda n: -sum(rows[n][0][2:]))
    axis.set_ylim(len(names) - 0.4, -0.6)
    axis.set_xlim(0, 100)
    axis.set_xticks([])
    for row, name in enumerate(names):
        left = 0.0
        for share, (_, _, at) in zip(rows[name][0], kinds, strict=True):
            color = mpl.colors.to_hex(ramp(at))
            axis.barh(row, max(100 * share - 0.35, 0), 0.62, left=left, color=color, linewidth=0)
            left += 100 * share
        axis.annotate(
            f"{100 * sum(rows[name][0][2:]):.0f}% threatened",
            (100, row),
            (8, 0),
            textcoords="offset points",
            va="center",
            color=C["ink"],
            fontsize=12.5,
            annotation_clip=False,
        )
    labels = [f"{name} ({rows[name][1]:,})" for name in names]
    axis.set_yticks(range(len(names)), labels, color=C["ink"], fontsize=13)
    return figure


def coverage() -> Figure:
    figure, axis = canvas(WIDE, 5.3)
    figure.subplots_adjust(left=0.36, right=0.98, top=0.78, bottom=0.03)
    heading(
        figure,
        "What the database knows, and what it does not",
        "Share of living species with each kind of information",
    )
    rows = DATA["known"]
    kinds = ["Article", "Photo", "Status", "Places"]
    cells(
        axis,
        [f"{name} ({found['species']:,})" for name, found in rows.items()],
        ["Wikipedia article", "Photo", "Conservation status", "Where it lives"],
        [[found[kind] for kind in kinds] for found in rows.values()],
        size=13,
    )
    return figure


def places() -> Figure:
    figure, axis = canvas(HALF, 6.0)
    figure.subplots_adjust(left=0.27, right=0.97, top=0.86, bottom=0.01)
    heading(figure, "Where species are recorded", "Living species with each country listed, top 20")
    rows = DATA["places"]
    bars(
        axis,
        [n for n, _ in rows],
        [v for _, v in rows],
        [C["teal"]] * len(rows),
        lambda v: f"{v:,}",
    )
    return figure


def ants() -> Figure:
    figure, axis = canvas(HALF, 6.0)
    figure.subplots_adjust(left=0.36, right=0.97, top=0.86, bottom=0.01)
    heading(figure, "What “types of ants” returns", "All 14,438 living ant species, by subfamily")
    rows = DATA["ants"]
    bars(
        axis,
        [n for n, _ in rows],
        [v for _, v in rows],
        [C["teal"]] * len(rows),
        lambda v: f"{v:,}",
    )
    return figure


def matching() -> Figure:
    figure, axis = canvas(WIDE, 3.5)
    figure.subplots_adjust(left=0.24, right=0.98, top=0.78, bottom=0.02)
    found = DATA["matched"]
    heading(
        figure,
        "Joining two sources by name is not enough",
        "Wikidata entries, by how each one found its animal in the Catalogue of Life."
        f" Another {found['None']:,} matched nothing",
    )
    kinds = {
        "Recorded ID": "id",
        "Same name and rank": "name and rank",
        "An older name": "older name",
        "Other Latin ending": "other ending",
        "Same name only": "name",
        "Rejected: wrong group": "rejected",
    }
    colors = [C["orange"] if kind == "rejected" else C["teal"] for kind in kinds.values()]
    values = [found[kind] for kind in kinds.values()]
    bars(axis, list(kinds), values, colors, lambda v: f"{v:,}", limit=1.15)
    return figure


def lengths() -> Figure:
    figure, axis = canvas(HALF, 3.9)
    figure.subplots_adjust(left=0.13, right=0.98, top=0.80, bottom=0.16)
    rows = {int(k): v for k, v in DATA["lengths"]}
    one = 100 * rows[1] / sum(rows.values())
    heading(
        figure,
        f"{one:.0f}% of animal articles are one passage long",
        "Articles, by number of passages of up to 1,000 characters",
    )
    axis.bar(list(rows), list(rows.values()), 0.72, color=C["teal"], linewidth=0)
    axis.set_xticks([1, 5, 10, 15, 20], ["1", "5", "10", "15", "20+"])
    axis.set_xlabel("Passages in the article", color=C["soft"])
    axis.yaxis.set_major_formatter(lambda v, _: f"{v / 1000:.0f}K" if v else "0")
    grid(axis, "y")
    return figure


def meaning() -> Figure:
    """One small map per group, because eight colours on one map cannot be told apart."""
    figure, axes = canvas(WIDE, 5.2, columns=4, rows=2)
    figure.subplots_adjust(left=0.02, right=0.98, top=0.80, bottom=0.02, wspace=0.05, hspace=0.18)
    with (OUT / "map.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    x, y = (np.array([float(r[k]) for r in rows]) for k in ("x", "y"))
    group = np.array([r["group"] for r in rows])
    heading(figure, "Nobody told the search what a bird is",
            f"{len(rows):,} animals placed by the meaning of their first paragraph."
            " Close together means similar text")  # fmt: skip
    names = [
        "Birds",
        "Mammals",
        "Fish",
        "Reptiles",
        "Butterflies and moths",
        "Ants, bees and wasps",
        "Beetles",
        "Spiders and relatives",
    ]
    for axis, name in zip(axes.flat, names, strict=True):
        mine = group == name
        axis.scatter(
            x[~mine], y[~mine], s=1.6, color=C["rest"], alpha=0.45, linewidth=0, rasterized=True
        )
        axis.scatter(
            x[mine], y[mine], s=5, color=C["teal"], alpha=0.9, linewidth=0, rasterized=True
        )
        axis.set_title(name, fontsize=13, fontweight=700, color=C["ink"], pad=3)
        axis.set_xticks([])
        axis.set_yticks([])
        axis.set_aspect("equal")
    return figure


PLOTS: dict[str, Callable[[], Figure]] = {
    "outcome": outcome, "categories": categories, "fame": fame, "seconds": seconds,
    "ranks": ranks, "width": width, "speed": speed, "steps": steps, "treemap": treemap,
    "status": status, "coverage": coverage, "places": places, "ants": ants,
    "matching": matching, "lengths": lengths, "meaning": meaning,
}  # fmt: skip


def save(figure: Figure, path: Path) -> None:
    buffer = BytesIO()
    figure.savefig(buffer, format="svg", facecolor=C["surface"], dpi=200, metadata={"Date": None})
    path.write_bytes(buffer.getvalue().replace(b"\r\n", b"\n"))


def main() -> None:
    global C
    use_app_font()
    preview = Path(os.environ["PLOT_PREVIEW"]) if "PLOT_PREVIEW" in os.environ else None
    for mode, colors in MODES.items():
        C = colors
        for name, draw in PLOTS.items():
            figure = draw()
            save(figure, OUT / f"{name}-{mode}.svg")
            if preview:  # Quick pictures to look at while working on a plot.
                figure.savefig(preview / f"{name}-{mode}.png", dpi=110, facecolor=C["surface"])
            plt.close(figure)
    print(f"{len(PLOTS)} plots drawn for light and dark pages")


if __name__ == "__main__":
    main()
