"""Export charts, GIFs and example frames for pasting into the Google Slides final presentation.

    python make_slide_assets.py MEDIA_DIR [--clips test1 test2] [--out slide_assets_test1_test2] [--rescue-suffix _two_clip]

MEDIA_DIR holds the GIFs/MP4s extracted from final_project_slides.html. All pooled numbers are
recomputed from per-clip counts for the chosen clips. Timing uses latency_geometry.json (the paired
run the HTML deck reports), filtered to the chosen clips. The Q2 rescue reads
rescue_report{suffix}.json, produced by `rescue.py evaluate --clips ... --suffix ...`.
Colors follow the proposal deck: traditional orange, YOLO blue, tracking green.
"""
import argparse
from pathlib import Path
import json
import shutil
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "Experiments/PR_Course/final_1120"
DOC = ROOT / "Documentation/PR_Course/final_1120"
sys.path.insert(0, str(ROOT / "Tools/pr_course/proposal"))
ALIAS = {"test1": "testv4", "test2": "img7888", "test3": "img7923"}

TRAD, YOLO, TRACK, MLE, GRAY, NAVY, MUTED, GRID = "#EB6834", "#2A78D6", "#1BAF7A", "#EDA100", "#8A94A3", "#0B1F3A", "#5B6573", "#E3E7EC"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 17, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": NAVY, "axes.titleweight": "bold", "savefig.dpi": 200})
OUT = None


def read(name):
    return json.loads((EXP / f"{name}.json").read_text())


def frame_axes(ax, xmax, unit="%"):
    ax.set_xlim(0, xmax)
    ax.grid(axis="x", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", length=0, labelsize=18)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}{unit}"))


def grouped_barh(ax, groups, series, colors, fmt, xmax, unit="%", height=0.36):
    n = len(series)
    y = np.arange(len(groups))[::-1]
    for i, ((label, values), color) in enumerate(zip(series, colors)):
        pos = y + (n - 1) * height / 2 - i * height
        bars = ax.barh(pos, values, height=height * 0.9, color=color, label=label)
        for bar, v in zip(bars, values):
            ax.text(bar.get_width() + xmax * 0.008, bar.get_y() + bar.get_height() / 2, fmt(v),
                    va="center", ha="left", fontsize=15, color=color, fontweight="bold",
                    bbox=dict(facecolor="white", edgecolor="none", pad=1.5), zorder=5)
    ax.set_yticks(y, groups)
    frame_axes(ax, xmax, unit)


def save(fig, name):
    fig.savefig(OUT / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", name)


def legend_top(ax, ncol):
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=ncol, frameon=False, fontsize=16, handlelength=1, handleheight=1)


def pool(rows):
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    return dict(success50=tp / (tp + fn), precision=tp / (tp + fp) if tp + fp else 0., f1=2 * tp / (2 * tp + fp + fn), n=tp + fn)


# ---------------- Q1 ----------------
def q1_numbers(m, clips):
    out = {}
    for k in ("traditional", "yolo"):
        rows = [m["videos"][c][k] for c in clips]
        p = pool(rows)
        p["candidate_recall50"] = sum(r["candidate_recall50"] * (r["tp"] + r["fn"]) for r in rows) / p["n"]
        p["ap50"] = float(np.mean([r["ap50"] for r in rows]))
        out[k] = p
    timing = read("latency_geometry")["samples"]
    for k in ("traditional", "yolo"):
        wall = np.array([s["wall_ms"] for s in timing if s["method"] == k and s["video"] in {ALIAS[c] for c in clips}])
        out[k].update(p50_ms=float(np.median(wall)), p95_ms=float(np.percentile(wall, 95)),
                      within_30fps=float((wall <= 1000 / 30).mean()), timed=len(wall))
    return out


def q1_charts(m, clips, q):
    n = q["yolo"]["n"]
    fig, ax = plt.subplots(figsize=(12, 4.6 if len(clips) < 3 else 5.2))
    grouped_barh(ax, clips + ["Pooled"],
                 [("Traditional (HOG–LDA–PCA–Bayes)", [100 * m["videos"][c]["traditional"]["success50"] for c in clips] + [100 * q["traditional"]["success50"]]),
                  ("YOLOv8s", [100 * m["videos"][c]["yolo"]["success50"] for c in clips] + [100 * q["yolo"]["success50"]])],
                 [TRAD, YOLO], lambda v: f"{v:.1f}%", 108)
    ax.set_xlabel("Box success (top box IoU ≥ 0.50)")
    legend_top(ax, 2)
    save(fig, "Q1_01_box_success_by_clip.png")

    fig, ax = plt.subplots(figsize=(12, 4.6))
    grouped_barh(ax, ["Box success", "AP50", "Precision"],
                 [("Traditional", [100 * q["traditional"][k] for k in ("success50", "ap50", "precision")]),
                  ("YOLOv8s", [100 * q["yolo"][k] for k in ("success50", "ap50", "precision")])],
                 [TRAD, YOLO], lambda v: f"{v:.1f}%", 112)
    legend_top(ax, 2)
    ax.set_xlabel(f"Pooled over {n:,} frames (AP50 = mean over clips)")
    save(fig, "Q1_02_three_metrics.png")

    fig, ax = plt.subplots(figsize=(12, 4.2))
    grouped_barh(ax, ["Traditional", "YOLOv8s"],
                 [("Median", [q["traditional"]["p50_ms"], q["yolo"]["p50_ms"]]), ("95th percentile", [q["traditional"]["p95_ms"], q["yolo"]["p95_ms"]])],
                 ["#3B4C63", GRAY], lambda v: f"{v:.1f} ms", 290, unit=" ms")
    ax.axvline(1000 / 30, color=TRACK, linestyle="--", linewidth=2, zorder=1)
    ax.text(1000 / 30 + 3, ax.get_ylim()[1] - 0.05, "33.3 ms = 30 fps budget", color=TRACK, fontsize=14, va="top", fontweight="bold")
    ax.set_xlabel(f"CPU time per frame, Intel Core 7 240H ({q['yolo']['timed']} frames each)")
    legend_top(ax, 2)
    save(fig, "Q1_03_cpu_time.png")

    fig, ax = plt.subplots(figsize=(12, 4.2))
    grouped_barh(ax, ["Correct box among outputs", "Correct box ranked first"],
                 [("Traditional", [100 * q["traditional"]["candidate_recall50"], 100 * q["traditional"]["success50"]]),
                  ("YOLOv8s", [100 * q["yolo"]["candidate_recall50"], 100 * q["yolo"]["success50"]])],
                 [TRAD, YOLO], lambda v: f"{v:.1f}%", 108)
    legend_top(ax, 2)
    ax.set_xlabel(f"Share of {n:,} test frames")
    save(fig, "Q1_04_found_vs_ranked.png")

    V = m["validation"]
    fig, ax = plt.subplots(figsize=(12, 4.2))
    grouped_barh(ax, ["Release validation (222)", f"Test clips ({n:,})"],
                 [("Traditional", [100 * V["traditional"]["success50"], 100 * q["traditional"]["success50"]]),
                  ("YOLOv8s", [100 * V["yolo"]["success50"], 100 * q["yolo"]["success50"]])],
                 [TRAD, YOLO], lambda v: f"{v:.1f}%", 108)
    legend_top(ax, 2)
    ax.set_xlabel("Box success (IoU ≥ 0.50)")
    save(fig, "Q1_05_validation_vs_test.png")


# ---------------- Q2 ----------------
def q2_charts(r, m, clips):
    d = r["pooled_detection"]
    arms = [("yolo", "YOLOv8s alone"), ("rescue_conf", "Lower threshold only"), ("rescue_conf+temporal", "+ temporal prior"),
            ("rescue_conf+hog", "+ HOG–Bayes score"), ("rescue_full", "+ HOG–Bayes + temporal (ours)")]
    fig, ax = plt.subplots(figsize=(12, 5.4))
    y = np.arange(len(arms))[::-1]
    colors = [YOLO, GRAY, "#7FCFB1", "#4FC096", TRACK]
    vals = [100 * d[k]["success50"] for k, _ in arms]
    lo = 5 * np.floor((min(vals) - 6) / 5)
    ax.barh(y, vals, height=0.62, color=colors)
    for yy, (k, _), v in zip(y, arms, vals):
        ax.text(v + 0.25, yy, f"{v:.1f}%   F1 {d[k]['f1']:.3f}", va="center", fontsize=15, color=NAVY, fontweight="bold")
    ax.set_yticks(y, [label for _, label in arms])
    frame_axes(ax, 100)
    ax.set_xlim(lo, 100)
    n = sum(row["tp"] + row["fn"] for row in r["detection"]["yolo"].values())
    ax.set_xlabel(f"Same-frame box success (IoU ≥ 0.50), {n:,} frames · axis starts at {lo:g}%")
    save(fig, "Q2_01_rescue_ablation.png")

    t = r["pooled_tracking"]
    keys = [("yolo_latest", "YOLO, latest box", YOLO), ("rescue_latest", "YOLO + rescue, latest box", TRACK),
            ("yolo_fixed", "YOLO + flow/Kalman", "#3B4C63"), ("rescue_fixed", "YOLO + rescue + flow/Kalman", "#7FCFB1")]
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.2), sharey=True)
    for ax, delay, title in zip(axes, ("1", "3"), ("1-frame delay (33 ms)", "3-frame delay (100 ms)")):
        y = np.arange(len(keys))[::-1]
        for yy, (k, label, c) in zip(y, keys):
            v = 100 * t[delay][k]["success50"]
            ax.barh(yy, v, height=0.62, color=c)
            ax.text(v + 1, yy, f"{v:.1f}%  F1 {t[delay][k]['f1']:.3f}", va="center", fontsize=14, color=NAVY, fontweight="bold")
        ax.set_yticks(y, [label for _, label, _ in keys])
        frame_axes(ax, 125)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_title(title, fontsize=18, color=NAVY, loc="left")
        ax.set_xlabel("Current-frame box success")
    save(fig, "Q2_02_tracking_2x2.png")

    P = {d: {a: pool([m["tracking"][f"{c}:{d}"]["arms"][a] for c in clips])["success50"] for a in ("latest", "fixed", "learned")} for d in ("1", "3")}
    fig, ax = plt.subplots(figsize=(12, 4.6))
    grouped_barh(ax, ["1-frame delay", "3-frame delay"],
                 [("Latest box", [100 * P["1"]["latest"], 100 * P["3"]["latest"]]),
                  ("Flow + Kalman, fixed Q/R", [100 * P["1"]["fixed"], 100 * P["3"]["fixed"]]),
                  ("Flow + Kalman, MLE-learned Q/R", [100 * P["1"]["learned"], 100 * P["3"]["learned"]])],
                 [GRAY, TRACK, MLE], lambda v: f"{v:.1f}%", 108, height=0.27)
    legend_top(ax, 3)
    ax.set_xlabel(f"Current-frame box success, pooled over {' + '.join(clips)}")
    save(fig, "Q2_03_fixed_vs_mle_kalman.png")
    return P


def rescue_example(clips, suffix):
    """A frame where YOLO has no box at 0.22 and the rescue recovers the drone."""
    import rescue
    from score import analyze, replay, top
    from detect import INPUT, TEST_NAMES
    rescue.configure([ALIAS[c] for c in clips], suffix)
    _, streams = rescue.fit_and_apply()
    best = None
    for v in rescue.VIDEOS:
        base = read(f"yolo_{v}")["frames"]
        gt = analyze.fuse_gt(str(INPUT / f"gt_dino_{v}.json"))[0]
        for i, (b, s, g) in enumerate(zip(base, streams[("full", v)], gt)):
            if g is None or s is b or not s:
                continue
            box, raw = s[0], top(b)
            overlap = replay.iou(g, box)
            if overlap >= .6 and raw is not None and raw[4] < .15:
                score = overlap + (g[2] - g[0]) / 2000
                if best is None or score > best[0]:
                    best = (score, v, i, box, g, raw[4], overlap)
    _, v, i, box, g, conf, overlap = best
    cap = cv2.VideoCapture(str(INPUT / "videos" / f"{v}.mp4"))
    cap.set(cv2.CAP_PROP_POS_FRAMES, i)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise ValueError("Could not read example frame")
    panels = []
    for rescued in (False, True):
        img = frame.copy()
        cv2.rectangle(img, tuple(map(int, g[:2])), tuple(map(int, g[2:4])), (80, 200, 60), 5)
        if rescued:
            cv2.rectangle(img, tuple(map(int, box[:2])), tuple(map(int, box[2:4])), (214, 120, 42), 5)
        img = cv2.resize(img, (960, int(960 * img.shape[0] / img.shape[1])))
        bar = np.full((70, img.shape[1], 3), (58, 31, 11), np.uint8)
        label = (f"YOLOv8s @ 0.22: no box (top score {conf:.2f})" if not rescued
                 else f"+ HOG-Bayes rescue: box kept, IoU {overlap:.2f}")
        cv2.putText(bar, label, (18, 46), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        panels.append(np.vstack([bar, img]))
    out = np.hstack([panels[0], np.full((panels[0].shape[0], 12, 3), 255, np.uint8), panels[1]])
    cv2.imwrite(str(OUT / "Q2_04_rescue_example.jpg"), out, [cv2.IMWRITE_JPEG_QUALITY, 92])
    print(f"wrote Q2_04_rescue_example.jpg ({TEST_NAMES[v]} frame {i}, top YOLO score {conf:.2f}, IoU {overlap:.2f})")


def dataset_shift(clips):
    """Redraw the HOG-PCA dataset-shift figure for the chosen clips. PCA and the validation
    threshold are fitted on training/validation only, so dropping a clip changes nothing else."""
    import data_variation as dv
    hog = cv2.HOGDescriptor(dv.FRAME_SIZE, (16, 16), (8, 8), (8, 8), 9)
    groups = dv.training_inputs(hog)
    names = {ALIAS[c]: c for c in clips}
    for name, alias in names.items():
        groups[alias] = dv.test_inputs(hog, name, alias)
    explained = dv.project(groups)
    scores, _, threshold = dv.distances(groups)
    counts = {c: (int(np.sum(scores[c] > threshold)), len(scores[c])) for c in clips}
    dv.TEST_NAMES = names
    dv.DEST = OUT
    # Draw with matplotlib defaults so this module's large slide-chart style does not leak in.
    defaults = {k: v for k, v in matplotlib.rcParamsDefault.items() if k != "backend"}
    with matplotlib.rc_context(defaults):
        dv.plot(groups, explained, scores, threshold)
    (OUT / "data_variation.png").rename(OUT / "Data_dataset_shift_HOG_PCA.png")
    print("wrote Data_dataset_shift_HOG_PCA.png", counts)
    return counts


def copy_media(media, clips):
    pairs = {
        "Cover_test1_frame182.jpg": DOC / "test_examples/test1-182.jpg",
        "Data_train_outdoor.jpg": media / "training_0_still.jpg",
        "Data_train_phone.jpg": media / "training_1_still.jpg",
        "Data_train_drone_camera.jpg": media / "training_2_still.jpg",
        "Data_train_background.jpg": media / "training_3_still.jpg",
        "Problem_test2_motion.gif": media / "problem_0_anim.gif",
        "Q1_06_detection_demo.gif": media / "demo_0_anim.gif",
        "Q1_06_detection_demo.mp4": media / "demo_0.mp4",
        "Q2_05_tracking_demo.gif": media / "tracking-demo_0_anim.gif",
    }
    for c in clips:
        pairs[f"Data_{c}_clip.gif"] = media / f"test-clips_{int(c[-1]) - 1}_anim.gif"
    for name, source in pairs.items():
        shutil.copyfile(source, OUT / name)
        print("copied", name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media")
    parser.add_argument("--clips", nargs="+", default=["test1", "test2", "test3"], choices=list(ALIAS))
    parser.add_argument("--out", default="slide_assets")
    parser.add_argument("--rescue-suffix", default="")
    args = parser.parse_args()
    OUT = DOC / args.out
    OUT.mkdir(parents=True, exist_ok=True)
    metrics = json.loads((DOC / "slides_metrics.json").read_text())
    numbers = q1_numbers(metrics, args.clips)
    q1_charts(metrics, args.clips, numbers)
    kalman = q2_charts(read(f"rescue_report{args.rescue_suffix}"), metrics, args.clips)
    rescue_example(args.clips, args.rescue_suffix)
    shift = dataset_shift(args.clips)
    copy_media(Path(args.media), args.clips)
    summary = dict(clips=args.clips, q1=numbers, kalman_pooled=kalman, dataset_shift_above_val_p95=shift)
    (OUT / "numbers.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=1))
