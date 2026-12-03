"""Export slide-ready plots, CSV tables, and a short side-by-side detection demo."""
import csv
import json
from os.path import relpath
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from detect import INPUT, OUT, ROOT, TEST_NAMES, VIDEOS, open_video
from score import ARMS, METHODS, read
from track import analyze, replay, top

DEST = ROOT / "Documentation/PR_Course/final_1120"
METHOD_LABELS = dict(traditional="HOG / LDA / PCA / Bayes", yolo="YOLOv8s")
ARM_LABELS = dict(latest="Latest YOLO box", fixed="Fixed Q and R", learned="MLE-calibrated Q and R")
ORANGE, BLUE, GREEN, SLATE = "#d95a26", "#2763b2", "#14805e", "#788394"


def style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#e5e9ed")
    ax.tick_params(length=0, pad=6)


def bars(ax, groups, series, colors, tick_labels, label_pad=3):
    x = np.arange(len(groups))
    width = .75 / len(series)
    for i, (label, values) in enumerate(series.items()):
        entries = ax.bar(x + (i-(len(series)-1)/2)*width, values, width*.9,
                         color=colors[i], label=label)
        ax.bar_label(entries, fmt="%.1f", padding=label_pad, fontsize=9)
    ax.set_xticks(x, tick_labels)
    ax.legend(loc="upper center", bbox_to_anchor=(.5, -.13), ncol=len(series),
              frameon=False, fontsize=9)
    style(ax)


def export_figures(report):
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.labelcolor": "#1a2b3d", "text.color": "#1a2b3d"})
    fig, axes = plt.subplots(1, 2, figsize=(11.4, 4.5), layout="constrained")
    for ax, key, label in zip(axes, ("success50", "ap50"), ("Top-box success (%)", "AP50 (%)")):
        series = {METHOD_LABELS[m]: [100*report["videos"][v]["detection"][m][key] for v in VIDEOS]
                  for m in METHODS}
        bars(ax, VIDEOS, series, (ORANGE, BLUE), [TEST_NAMES[v] for v in VIDEOS])
        ax.set_ylim(0, 106)
        ax.set_ylabel(label)
    fig.suptitle("Same-frame drone detection", fontsize=16, fontweight="bold")
    fig.savefig(DEST / "detection.png", dpi=190)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11.4, 4.6), layout="constrained")
    for ax, delay in zip(axes, (1, 3)):
        series = {ARM_LABELS[a]: [100*report["tracking"][f"{v}:{delay}"]["arms"][a]["success50"]
                                 for v in VIDEOS] for a in ARMS}
        bars(ax, VIDEOS, series, (BLUE, SLATE, GREEN), [TEST_NAMES[v] for v in VIDEOS])
        ax.set_title(f"{delay}-frame delay • {1000*delay/30:.0f} ms simulated", fontsize=12)
        ax.set_ylim(0, 106)
    axes[0].set_ylabel("Tracking success (%)")
    fig.suptitle("YOLOv8s with delayed detections", fontsize=16, fontweight="bold")
    fig.savefig(DEST / "tracking.png", dpi=190)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.4, 4.4), layout="constrained")
    labels = [METHOD_LABELS[m] for m in METHODS]
    stats = report["latency"]["stats"]
    series = {k: [stats[m]["wall"][field] for m in METHODS]
              for k, field in (("Median", "p50_ms"), ("95th percentile", "p95_ms"))}
    bars(ax, METHODS, series, (BLUE, "#92a7c2"), labels, label_pad=7)
    ax.axhline(1000/30, color=ORANGE, linestyle="--", linewidth=1)
    ax.text(.96, (1000/30)*1.04, "30 fps frame budget", color=ORANGE,
            transform=ax.get_yaxis_transform(), ha="right", va="bottom", fontsize=10,
            bbox=dict(facecolor="white", alpha=.94, edgecolor="none", pad=2))
    ax.set_ylim(0, max(44, max(series["95th percentile"])*1.18))
    ax.set_ylabel("Decoded frame to boxes (ms)")
    cpu = report["latency"]["cpu"].replace("(R)", "").replace("(TM)", "")
    ax.set_title(f"Batch-one detector latency • {cpu}", fontsize=14, fontweight="bold")
    fig.savefig(DEST / "latency.png", dpi=190)
    plt.close(fig)


def csv_table(filename, rows):
    with (DEST / filename).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def export_tables(report):
    fields = ("tp", "fp", "fn", "precision", "recall", "success50", "f1", "mean_iou", "ap50")
    csv_table("detection.csv", [dict(video=TEST_NAMES[v], method=m, annotated=row["scored"],
                                     **{k: row["detection"][m][k] for k in fields})
                                  for v, row in report["videos"].items() for m in METHODS])
    csv_table("tracking.csv", [dict(video=TEST_NAMES[row["video"]], delay_frames=row["delay"], arm=a,
                                     simulated_ms=row["simulated_ms"],
                                     score=row["arms"][a]["success50"], mean_iou=row["arms"][a]["mean_iou"],
                                     q_scale=(row["q_scale"] if a == "learned" else 1. if a == "fixed" else ""),
                                     r_scale=(row["r_scale"] if a == "learned" else 1. if a == "fixed" else ""))
                                 for row in report["tracking"].values() for a in ARMS])


def link_test_videos():
    folder = OUT / "test_videos"
    folder.mkdir(parents=True, exist_ok=True)
    for source_name, label in TEST_NAMES.items():
        source = INPUT / "videos" / f"{source_name}.mp4"
        link = folder / f"{label}.mp4"
        if not source.is_file():
            raise FileNotFoundError(source)
        if not (link.exists() or link.is_symlink()):
            link.symlink_to(relpath(source, folder))
        if not link.samefile(source):
            raise ValueError(f"{link} does not refer to {source}")


def draw_box(image, box, color, thickness, scale):
    if box is not None:
        x1, y1, x2, y2 = np.rint(np.asarray(box[:4]) * scale).astype(int)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)


def panel(frame, title, gt, output, scale):
    img = frame.copy()
    draw_box(img, gt, (104, 225, 123), 3, scale)
    draw_box(img, output, (255, 174, 57), 2, scale)
    canvas = cv2.copyMakeBorder(img, 46, 0, 0, 0, cv2.BORDER_CONSTANT, value=(248, 246, 240))
    ov = replay.iou(gt, output) if gt is not None and output is not None else 0.
    status = f"IoU {ov:.2f}" if gt is not None else "no reference box"
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, title, (12, 29), font, .65, (54, 39, 22), 1, cv2.LINE_AA)
    text_size = cv2.getTextSize(status, font, .55, 1)[0][0]
    cv2.putText(canvas, status, (frame.shape[1] - text_size - 12, 29),
                font, .55, (54, 39, 22), 1, cv2.LINE_AA)
    return canvas


def write_demo(thresholds, path, *, poster=None):
    name, start, end = "testv4", 92, 332
    gt, _ = analyze.fuse_gt(str(INPUT / f"gt_dino_{name}.json"))
    labels = {**METHOD_LABELS, "hog_svm_geo": "HOG-SVM + geometry"}
    detections = {m: read(f"{m}_{name}")["frames"] for m in thresholds}
    width = 480 if len(thresholds) == 3 else 640
    height = width * 9 // 16
    canvas_width = width * len(thresholds)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (canvas_width, height + 84))
    if not writer.isOpened():
        raise OSError(f"Cannot write {path}")
    try:
        with open_video(name) as cap:
            for frame_number in range(end):
                ok, image = cap.read()
                if not ok:
                    raise OSError(f"Cannot read frame {frame_number}")
                if frame_number < start:
                    continue
                frame = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
                tiles = []
                for m in thresholds:
                    box = top(detections[m][frame_number])
                    selected = box if box is not None and box[4] >= thresholds[m] else None
                    tiles.append(panel(frame, labels[m], gt[frame_number], selected, width / image.shape[1]))
                combined = np.hstack(tiles)
                canvas = cv2.copyMakeBorder(combined, 0, 38, 0, 0, cv2.BORDER_CONSTANT, value=(248, 246, 240))
                font = cv2.FONT_HERSHEY_SIMPLEX
                descriptions = (
                    ("DINO reference", 12, (65, 109, 31)),
                    ("Detector output", 190, (149, 79, 10)),
                    (f"{TEST_NAMES[name]}  |  frame {frame_number}  |  same-frame detection",
                     canvas_width - 460, (54, 39, 22)),
                )
                for label, x, color in descriptions:
                    cv2.putText(canvas, label, (x, height + 70), font, .53, color, 1, cv2.LINE_AA)
                if poster is not None and frame_number == 182 and not cv2.imwrite(str(poster), canvas):
                    raise OSError(f"Cannot write {poster}")
                writer.write(canvas)
    finally:
        writer.release()


def demo(thresholds, *, extended=False):
    with TemporaryDirectory() as temp:
        output = OUT / ("demo_extension.mp4" if extended else "demo_comparison.mp4")
        intermediate = Path(temp) / "panels.mp4"
        write_demo(thresholds, intermediate, poster=DEST / "detector_comparison.jpg" if extended else None)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(intermediate),
                        "-an", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(output)], check=True)
    print(output)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension-demo", action="store_true")
    args = parser.parse_args()
    if args.extension_demo:
        thresholds = read("geometry_report")["thresholds"]
        demo({method: thresholds[method] for method in ("traditional", "hog_svm_geo", "yolo")},
             extended=True)
        raise SystemExit
    results = json.loads((OUT / "report.json").read_text())
    DEST.mkdir(parents=True, exist_ok=True)
    export_figures(results)
    export_tables(results)
    link_test_videos()
    demo({method: results["validation"][method]["threshold"] for method in METHODS})
