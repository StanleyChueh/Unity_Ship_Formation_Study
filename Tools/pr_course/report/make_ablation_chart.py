"""Slide chart for the Q1 traditional-detector ablation (ablation_report.json, test1 + test2)."""
from pathlib import Path
import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
REPORT = json.loads((ROOT / "Experiments/PR_Course/final_1120/ablation_report.json").read_text())
OUT = ROOT / "Documentation/PR_Course/final_1120/slide_assets_test1_test2/Q1_07_ablation.png"
NAVY, MUTED, GRID = "#0B1F3A", "#5B6573", "#E3E7EC"
ARMS = [("full", "HOG → FLDA proposals → PCA + Bayes (ours)", "#EB6834"),
        ("pca_flda_bayes", "HOG → PCA → FLDA → Bayes", "#F2C14E"),
        ("no_flda", "HOG → PCA → Bayes (no FLDA)", "#F2A27E"),
        ("flda_bayes", "HOG → FLDA → Bayes (no PCA)", "#8C3A12")]
METRICS = [("success50", "Box success"), ("precision", "Precision"), ("ap50", "AP50")]

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 15, "savefig.dpi": 200})
fig, (left, right) = plt.subplots(1, 2, figsize=(15, 5.6), gridspec_kw={"width_ratios": [2.2, 1]})
y = np.arange(len(METRICS))[::-1]
h = 0.2
for i, (key, label, color) in enumerate(ARMS):
    vals = [100 * REPORT["arms"][key]["pooled"][m] for m, _ in METRICS]
    pos = y + 1.5 * h - i * h
    left.barh(pos, vals, height=h * 0.9, color=color, label=label)
    for p, v in zip(pos, vals):
        left.text(v + 0.8, p, f"{v:.1f}%", va="center", fontsize=12, color=NAVY, fontweight="bold")
left.set_yticks(y, [name for _, name in METRICS], fontsize=16)
left.set_xlim(0, 85)
left.set_xlabel("test1 + test2, 1,405 frames · thresholds chosen on validation", color=MUTED)
left.legend(loc="lower right", frameon=False, fontsize=12.5)
y2 = np.arange(len(ARMS))[::-1]
times = [REPORT["latency"]["stats"][k]["p50_ms"] for k, _, _ in ARMS]
right.barh(y2, times, color=[c for _, _, c in ARMS], height=0.6)
for yy, t in zip(y2, times):
    right.text(t + 2, yy, f"{t:.0f} ms", va="center", fontsize=13, color=NAVY, fontweight="bold",
               bbox=dict(facecolor="white", edgecolor="none", pad=1.5), zorder=5)
right.axvline(1000 / 30, color="#1BAF7A", ls="--", lw=2, zorder=1)
right.text(1000 / 30 + 2, y2[0] + 0.45, "30 fps", color="#1BAF7A", fontsize=12, fontweight="bold")
right.set_yticks(y2, ["FLDA → PCA+Bayes", "PCA → FLDA → Bayes", "PCA → Bayes", "FLDA → Bayes"], fontsize=13)
right.set_xlim(0, 165)
right.set_xlabel("CPU time per frame, median", color=MUTED)
for ax in (left, right):
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(axis="y", length=0)
fig.tight_layout()
fig.savefig(OUT, facecolor="white", bbox_inches="tight")
print("wrote", OUT)
