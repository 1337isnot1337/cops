"""Plot cumulative provider usage and active turn time for one completed lifecycle pair."""
import argparse
from itertools import accumulate
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, StrMethodFormatter


PHASES = ("Practice", "Rename", "Planner", "CI")
ARMS = {"control": "Standard tools", "treatment": "cops available"}
STYLES = {
    "control": dict(color="#17627a", marker="o", markerfacecolor="white", linestyle="-"),
    "treatment": dict(color="#ad4618", marker="D", linestyle="--"),
}


def cumulative(report):
    sessions = report["sessions"]
    if len(sessions) != 2 or {s["arm"] for s in sessions} != set(ARMS):
        raise ValueError("expected one standard-tools session and one cops session")
    series = {}
    for session in sessions:
        phases = session["phases"]
        if [p["stage"] for p in phases] != ["practice1", "scored1", "scored2", "scored3"]:
            raise ValueError("expected practice, rename, planner and CI in order")
        for p in phases:
            if not math.isfinite(p["seconds"]) or p["seconds"] <= 0:
                raise ValueError("each phase must have positive, finite active time")
            if type(p["total_tokens"]) is not int or p["total_tokens"] < 0:
                raise ValueError("each phase must have a provider token count")
        series[session["arm"]] = {
            "tokens": list(accumulate(p["total_tokens"] for p in phases)),
            "seconds": list(accumulate(p["seconds"] for p in phases)),
        }
    return series


def plot(series, destination):
    mpl.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "svg.fonttype": "none", "svg.hashsalt": "cops-sustained-lifecycle"})
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.42))
    fig.subplots_adjust(left=.085, right=.976, top=.66, bottom=.22, wspace=.25)
    ink = "#24343e"
    fig.text(.035, .912, "Maintaining python-dotenv across three changes", color=ink,
             weight="bold", size=17)
    fig.text(.035, .837, "Cumulative usage including practice  ·  One matched pair", color="#415662")
    stages = range(len(PHASES))
    for ax, field, divisor, title in zip(
        axes, ("tokens", "seconds"), (1000, 1),
        ("Provider tokens (thousands)", "Active time (seconds)"),
    ):
        for arm, label in ARMS.items():
            values = [x / divisor for x in series[arm][field]]
            ax.plot(stages, values, linewidth=1.9, markersize=5.5, markeredgewidth=1.5,
                    label=label, **STYLES[arm])
        ax.set_xlim(-.10, 3.10)
        ax.set_ylim(bottom=0)
        ax.set_xticks(stages, PHASES)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.grid(axis="y", color="#d8dfe3", lw=.7)
        ax.set_axisbelow(True)
        ax.spines[["left", "right", "top"]].set_visible(False)
        ax.spines["bottom"].set_color("#a0aeb6")
        ax.tick_params(axis="both", length=0, pad=5, colors="#415662")
        ax.set_title(title, loc="left", color=ink, fontsize=11, weight="bold", pad=9)
        fmt = ",d" if field == "tokens" else ",.2f"
        standard, cops = (format(series[a][field][-1], fmt) for a in ARMS)
        unit = "tokens" if field == "tokens" else "s"
        ax.text(0, -.29, f"Final totals   {standard} {unit} (standard)   ·   {cops} {unit} (cops)",
                transform=ax.transAxes, color=ink, fontsize=8.5)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper right",
               bbox_to_anchor=(.982, .881), ncols=2, frameon=False, labelcolor=ink,
               handlelength=2.1, handletextpad=.55, columnspacing=1.1, fontsize=9)
    fig.text(.035, .025, "Tokens count all input (including cached input) and output. Active time sums the four recorded turns.",
             size=9, color="#415662")
    title = "Cumulative tokens and active time across one python-dotenv lifecycle pair"
    descr = ["Circles and a solid line show standard tools. Diamonds and a dashed line show cops available."]
    for arm, label in ARMS.items():
        points = [f"{name}, {n:,} tokens and {s:,.2f} seconds"
                  for name, n, s in zip(PHASES, series[arm]["tokens"], series[arm]["seconds"])]
        descr.append(f"{label}. " + ". ".join(points) + ".")
    fig.savefig(destination, format="svg", metadata={"Date": None, "Title": title})
    plt.close(fig)
    # Expose exact values as the root image description while retaining selectable text.
    svg = destination.read_text()
    svg = svg.replace("<svg ", '<svg role="img" aria-labelledby="chart-title chart-desc" ', 1)
    svg = svg.replace("<title>", '<title id="chart-title">', 1)
    svg = svg.replace("</title>", "</title>\n <desc id=\"chart-desc\">" + escape(" ".join(descr)) + "</desc>", 1)
    destination.write_text("\n".join(line.rstrip() for line in svg.splitlines()) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="public dotenv-lifecycle.json report")
    parser.add_argument("svg", type=Path, help="output SVG")
    args = parser.parse_args()
    plot(cumulative(json.loads(args.report.read_text())), args.svg)
