"""Plot level 2 detection power and false alarm rate for experiment e1.

Reads summary.csv of the e1_exact_flood and e0_background runs and writes
e1_level2.pdf next to this script.

Usage (from the project root):
   ~/miniconda3/envs/iai/bin/python report/figures/plot_e1.py
"""

import os
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

FIG_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(FIG_DIR, "..", "..", "output")
E1_DIR = "e1_exact_flood__26-12-10-19-37_total"
E0_DIR = "e0_background__26-12-10-19-36_total"
TEST = "2_flood_candidates"

# Categorical slots 1 and 2 of the reference palette (validated: CVD dE 26.6).
COLORS = {"1h": "#257de0", "12h": "#f47230"}
MARKERS = {"1h": "o", "12h": "s"}
TEXT = "#333333"
GRID = "#e3e3e3"


def read_e1():
   """Return the level 2 rows of e1 with duration and rate columns."""

   df = pd.read_csv(os.path.join(OUTPUT_DIR, E1_DIR, "summary.csv"))
   df = df[df["Test"] == TEST].copy()
   parts = df["Dataset"].str.extract(r"exact_(\d+h)_(\d+)ph")
   df["Duration"] = parts[0]
   df["Rate"] = parts[1].astype(int)
   return df.sort_values("Rate")


def read_e0_false_alarm_rate():
   """Return the level 2 false alarm rate on background-only data."""

   df = pd.read_csv(os.path.join(OUTPUT_DIR, E0_DIR, "summary.csv"))
   return float(df.loc[df["Test"] == TEST, "FalseAlarmRate"].iloc[0])


def draw_panel(ax, df, column, title):
   """Draw one metric against the flood rate, one line per duration."""

   for duration in ["1h", "12h"]:
      part = df[df["Duration"] == duration]
      ax.plot(part["Rate"], part[column], color=COLORS[duration],
              marker=MARKERS[duration], markersize=4, linewidth=1.5,
              markeredgecolor="white", markeredgewidth=0.6,
              label=f"{duration[:-1]} h flood")
   ax.set_xscale("log")
   rates = sorted(df["Rate"].unique())
   ax.set_xticks(rates)
   ax.set_xticklabels([str(r) for r in rates])
   ax.minorticks_off()
   ax.set_ylim(-0.04, 1.06)
   ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
   ax.set_xlabel("Flood rate (rows / hour)", color=TEXT)
   ax.set_title(title, color=TEXT, fontsize=8, pad=4)
   ax.grid(axis="y", color=GRID, linewidth=0.6)
   ax.set_axisbelow(True)
   for side in ["top", "right"]:
      ax.spines[side].set_visible(False)
   for side in ["left", "bottom"]:
      ax.spines[side].set_color("#9c9c9c")
   ax.tick_params(colors=TEXT, length=2)


def main():
   plt.rcParams.update({"font.family": "serif",
                        "font.serif": ["Times New Roman", "DejaVu Serif"],
                        "mathtext.fontset": "stix", "font.size": 7,
                        "pdf.fonttype": 42})
   df = read_e1()
   e0_rate = read_e0_false_alarm_rate()

   fig, axes = plt.subplots(1, 2, figsize=(3.45, 1.75), sharey=True)
   draw_panel(axes[0], df, "DetectionPower", "(a) Detection power $P$")
   draw_panel(axes[1], df, "FalseAlarmRate", "(b) False alarm rate")

   # Background-only reference (e0) in panel (b).
   axes[1].axhline(e0_rate, color="#9c9c9c", linewidth=0.8, linestyle="--")
   axes[1].text(26, e0_rate - 0.11, "no flood (e0)", color=TEXT, fontsize=6)

   # Direct labels on panel (a): the lines end apart at low rates.
   axes[0].text(105, 0.08, "1 h", color=TEXT, fontsize=6.5)
   axes[0].text(33, 0.40, "12 h", color=TEXT, fontsize=6.5)
   handles, labels = axes[0].get_legend_handles_labels()
   fig.legend(handles, labels, loc="upper center", ncol=2, frameon=False,
              bbox_to_anchor=(0.55, 1.03), fontsize=6.5)

   fig.tight_layout(rect=(0, 0, 1, 0.93), w_pad=0.8)
   out = os.path.join(FIG_DIR, "e1_level2.pdf")
   fig.savefig(out)
   fig.savefig(out.replace(".pdf", ".png"), dpi=300)
   print(f"wrote {out}")


if __name__ == "__main__":
   main()
