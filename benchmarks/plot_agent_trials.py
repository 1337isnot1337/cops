"""Render the ordinary primary cohort from the public JSON emitted by agent_report.py."""
import argparse
import json
import math
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator


TASKS = {
    "retry_budget": "Python override edit",
    "batch_status": "Batch status",
    "crash_trace": "Traceback triage",
    "release_diff": "Git release diff",
    "manifest_count": "Shipment tally",
}
ARMS = ("control", "treatment")
CONTROL, TREATMENT, INK = "#17627a", "#ad4618", "#1f3039"


def plot(report, destination):
    rows = {(r["task"], r["seed"], r["arm"]): r for r in report["rows"]}
    seeds = sorted({r["seed"] for r in rows.values()})
    keys = {(task, seed, arm) for task in TASKS for seed in seeds for arm in ARMS}
    if len(seeds) != 2 or set(rows) != keys or len(rows) != len(report["rows"]):
        raise ValueError("expected five primary tasks with two seeds and both arms for each pair")
    if any(r["status"] == "missing" for r in rows.values()):
        raise ValueError("cohort still has unobserved attempts")

    mpl.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "svg.fonttype": "none", "svg.hashsalt": "cops-live-agent-primary"})
    fig = plt.figure(figsize=(10, 4.9), facecolor="white")
    grid = fig.add_gridspec(1, 3, width_ratios=(1.6, 2.6, 2.6), left=.025, right=.97,
                            bottom=.15, top=.76, wspace=.16)
    labels, elapsed, tokens = (fig.add_subplot(cell) for cell in grid)
    fig.text(.025, .94, "Coding-agent trials with and without cops", size=18, weight="bold", color=INK)
    fig.text(.025, .881, f"{report['model']}  ·  {report['effort']} effort  ·  10 planned pairs  ·  20 assigned attempts",
             color="#415662", size=10.5)
    handles = [Line2D([], [], linestyle="", marker="o", markersize=8, markerfacecolor="white",
                      markeredgewidth=1.7, markeredgecolor=CONTROL, label="Standard tools"),
               Line2D([], [], linestyle="", marker="D", markersize=5.2, color=TREATMENT, label="cops available")]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(.98, .914), ncol=2,
               frameon=False, handlelength=1, handletextpad=.35, columnspacing=1.3, labelcolor=INK)

    axes = (labels, elapsed, tokens)
    for ax in axes:
        ax.set_ylim(4.54, -.54)
        ax.set_yticks([])
        ax.spines[:].set_visible(False)
        for y in (.5, 1.5, 2.5, 3.5):
            ax.axhline(y, color="#dfe5e7", linewidth=.6, zorder=0)
    labels.set_xlim(0, 1)
    labels.set_xticks([])
    labels.set_title("Task", loc="left", weight="bold", color=INK, fontsize=11)
    labels.text(.99, 1.03, "Seed", ha="right", transform=labels.transAxes, color=INK, weight="bold")
    for index, label in enumerate(TASKS.values()):
        labels.text(0, index, label, va="center", color=INK, fontsize=9.3)
        for offset, seed in zip((-.17, .17), seeds):
            labels.text(.99, index + offset, str(seed), va="center", ha="right", color="#596974", fontsize=8)

    paired_counts = []
    for ax, key, divisor, title in ((elapsed, "wall_seconds", 1, "Elapsed time (seconds)"),
                                    (tokens, "total_tokens", 1000, "Total tokens (thousands)")):
        available = [r[key] / divisor for r in rows.values() if r[key] is not None]
        comparable = sum(all(rows[t, s, a][key] is not None for a in ARMS) for t in TASKS for s in seeds)
        unit = "elapsed time" if key == "wall_seconds" else "total tokens"
        paired_counts.append(f"{unit} for {comparable}/10 pairs")
        if not available or any(x < 0 or not math.isfinite(x) for x in available):
            raise ValueError(f"no usable scale for {key}")
        ax.set_xlim(0, max(available) * 1.055 or 1)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        ax.tick_params(axis="x", labelcolor="#405360", color="#acbabf", length=3, labelsize=9)
        ax.grid(axis="x", linewidth=.6, color="#e5eaeb")
        ax.set_title(title, loc="left", weight="bold", color=INK, fontsize=11)
        for index, task in enumerate(TASKS):
            for offset, seed in zip((-.17, .17), seeds):
                y = index + offset
                c, t = (rows[task, seed, a][key] for a in ARMS)
                if c is not None and t is not None:
                    ax.plot([c / divisor, t / divisor], [y, y], lw=1.5, color="#97a6ae", zorder=2)
                if c is not None:
                    ax.plot(c / divisor, y, "o", ms=8, mfc="white", mew=1.7, mec=CONTROL, zorder=3)
                if t is not None:
                    ax.plot(t / divisor, y, "D", ms=5.2, color=TREATMENT, zorder=4)
    fig.text(.025, .054, "Each line joins two sessions on the same fixture. Total tokens include cached input and generated output.",
             color="#405360", size=9)
    fig.text(.025, .020, "Both arms reported " + " and ".join(paired_counts) + ". A lone marker shows the observed arm.",
             color="#405360", size=9)
    fig.savefig(destination, format="svg", metadata={
        "Date": None, "Title": "Paired coding-agent trials",
        "Description": "Elapsed time and total tokens by task and seed. Circles show standard tools. Diamonds show cops available.",
    })
    plt.close(fig)
    # Matplotlib leaves a trailing space on wrapped SVG path coordinates.
    destination.write_text("\n".join(line.rstrip() for line in destination.read_text().splitlines()) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="public agent_report.py --json output")
    parser.add_argument("svg", type=Path, help="destination SVG file")
    args = parser.parse_args()
    plot(json.loads(args.report.read_text()), args.svg)
