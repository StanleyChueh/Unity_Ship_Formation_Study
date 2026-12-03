"""Dataset loading, validation, reproducible splitting, manifest and audit report.

Internal representation: one ``Record`` per image with GT boxes as float xyxy pixels.
"""
from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from PIL import Image

from .boxes import yolo_to_xyxy

IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp")


@dataclass
class Record:
    stem: str
    video: str
    frame: int
    hf_split: str
    image_path: str
    label_path: str | None
    width: int
    height: int
    boxes: np.ndarray = field(default_factory=lambda: np.zeros((0, 4)))
    label_status: str = "unknown"        # from labels_summary.csv (ok / weak / rescued)
    fused_conf: float = float("nan")
    support: int = -1
    issues: list = field(default_factory=list)
    split: dict = field(default_factory=dict)  # protocol -> train/val/test/excluded


def _parse_stem(stem):
    video, frame = stem.rsplit("_", 1)
    return video, int(frame)


def load_dataset(root):
    """Scan the YOLO-format dataset and return (records, info dict)."""
    root = Path(root)
    data_yaml = yaml.safe_load((root / "data.yaml").read_text())
    names = data_yaml["names"]
    names = names if isinstance(names, dict) else dict(enumerate(names))

    summary = {}
    summary_path = root / "labels_summary.csv"
    if summary_path.exists():
        for r in csv.DictReader(open(summary_path)):
            summary[(r["video"], int(r["frame"]))] = r

    records, info = [], {"names": names, "orphan_labels": [], "summary_rows": len(summary)}
    for hf_split in ("train", "val", "test"):
        img_dir = root / "images" / hf_split
        lab_dir = root / "labels" / hf_split
        if not img_dir.exists():
            continue
        img_files = sorted(p for p in img_dir.iterdir() if p.suffix.lower() in IMG_EXTS)
        img_stems = {p.stem for p in img_files}
        if lab_dir.exists():
            info["orphan_labels"] += [str(p) for p in lab_dir.glob("*.txt") if p.stem not in img_stems]
        for p in img_files:
            video, frame = _parse_stem(p.stem)
            with Image.open(p) as im:
                w, h = im.size
            lab = lab_dir / f"{p.stem}.txt"
            rec = Record(p.stem, video, frame, hf_split, str(p), str(lab) if lab.exists() else None, w, h)
            if rec.label_path is None:
                rec.issues.append("missing_label_file")
            else:
                boxes = []
                for ln, line in enumerate(open(lab).read().splitlines()):
                    if not line.strip():
                        continue
                    parts = line.split()
                    if len(parts) != 5:
                        rec.issues.append(f"malformed_line_{ln}")
                        continue
                    c, cx, cy, bw, bh = int(float(parts[0])), *map(float, parts[1:])
                    if c not in names:
                        rec.issues.append(f"unknown_class_{c}")
                        continue
                    if bw <= 0 or bh <= 0:
                        rec.issues.append(f"nonpositive_size_line_{ln}")
                        continue
                    if not (0 <= cx - bw / 2 + 1e-6 and cx + bw / 2 <= 1 + 1e-6 and 0 <= cy - bh / 2 + 1e-6 and cy + bh / 2 <= 1 + 1e-6):
                        rec.issues.append(f"out_of_bounds_line_{ln}")
                    boxes.append(yolo_to_xyxy(cx, cy, bw, bh, w, h))
                rec.boxes = np.array(boxes, dtype=np.float64).reshape(-1, 4)
                rec.boxes[:, [0, 2]] = rec.boxes[:, [0, 2]].clip(0, w)
                rec.boxes[:, [1, 3]] = rec.boxes[:, [1, 3]].clip(0, h)
                if len(rec.boxes) == 0:
                    rec.issues.append("empty_label")
            s = summary.get((video, frame))
            if s is not None:
                rec.label_status = s["status"]
                rec.fused_conf = float(s["fused_conf"]) if s["fused_conf"] else float("nan")
                rec.support = int(s["support"]) if s["support"] else -1
            else:
                rec.issues.append("not_in_labels_summary")
            records.append(rec)
    info["summary_frames_without_image"] = sorted(
        f"{v}_{f:05d}" for (v, f) in summary if f"{v}_{f:05d}" not in {r.stem for r in records})
    info["summary_status_of_missing"] = Counter(summary[_parse_stem(s)]["status"] for s in info["summary_frames_without_image"])
    return records, info


# --------------------------------------------------------------------------- splits
def _block_assign(blocks, val_ratio, test_ratio, rng):
    nb = len(blocks)
    n_val = max(1, int(round(nb * val_ratio))) if val_ratio > 0 else 0
    n_test = max(1, int(round(nb * test_ratio))) if test_ratio > 0 else 0
    perm = list(rng.permutation(blocks))
    assign = {}
    for b in perm[:n_test]:
        assign[b] = "test"
    for b in perm[n_test:n_test + n_val]:
        assign[b] = "val"
    for b in perm[n_test + n_val:]:
        assign[b] = "train"
    return assign


def _split_video_frames(frames, block_size, guard, val_ratio, test_ratio, rng):
    """Assign each frame of one video to train/val/test/excluded using contiguous
    blocks and a guard band of ``guard`` frames on each side of every boundary
    between blocks of *different* splits (prevents adjacent-frame leakage)."""
    fmin, fmax = min(frames), max(frames)
    blocks = sorted({f // block_size for f in range(fmin, fmax + 1)})
    assign = _block_assign(blocks, val_ratio, test_ratio, rng)

    def split_of(f):
        return assign[f // block_size]

    out = {}
    for f in frames:
        s = split_of(f)
        lo, hi = max(fmin, f - guard), min(fmax, f + guard)
        if any(split_of(g) != s for g in range(lo, hi + 1)):
            out[f] = "excluded_guard"
        else:
            out[f] = s
    return out, assign


def make_splits(records, protocols, seed):
    """Fill ``rec.split[protocol]`` for every protocol. Returns split description dict."""
    by_video = defaultdict(list)
    for r in records:
        by_video[r.video].append(r)
    desc = {}
    for pname, p in protocols.items():
        rng = np.random.default_rng(seed)
        desc[pname] = {"type": p["type"], "blocks": {}}
        for video in sorted(by_video):
            recs = by_video[video]
            frames = [r.frame for r in recs]
            if p["type"] == "temporal_blocks":
                fs, assign = _split_video_frames(frames, p["block_size"], p["guard"],
                                                 p["val_ratio"], p["test_ratio"], rng)
            elif p["type"] == "cross_video":
                if video in p["test_videos"]:
                    fs, assign = {f: "test" for f in frames}, {"all": "test"}
                elif video in p["train_videos"]:
                    fs, assign = _split_video_frames(frames, p["block_size"], p["guard"],
                                                     p["val_ratio"], 0.0, rng)
                else:
                    fs, assign = {f: "excluded_video" for f in frames}, {"all": "excluded"}
            else:
                raise ValueError(p["type"])
            desc[pname]["blocks"][video] = {str(k): v for k, v in sorted(assign.items(), key=lambda kv: str(kv[0]))}
            for r in recs:
                r.split[pname] = fs[r.frame]
    return desc


def apply_limits(recs, max_n, seed):
    if not max_n or len(recs) <= max_n:
        return recs
    idx = np.random.default_rng(seed).choice(len(recs), max_n, replace=False)
    return [recs[i] for i in sorted(idx)]


def split_records(records, protocol, split, max_n=None, seed=0):
    recs = [r for r in records if r.split.get(protocol) == split]
    return apply_limits(recs, max_n, seed)


# --------------------------------------------------------------------------- manifest & audit
def size_bucket(sqrt_area, thr):
    return "small" if sqrt_area < thr[0] else ("medium" if sqrt_area < thr[1] else "large")


def compute_size_thresholds(records, protocol):
    """Dataset-specific size thresholds: tertiles of training-split GT sqrt(area), rounded to 10 px."""
    a = np.concatenate([np.sqrt((r.boxes[:, 2] - r.boxes[:, 0]) * (r.boxes[:, 3] - r.boxes[:, 1]))
                        for r in records if r.split.get(protocol) == "train" and len(r.boxes)])
    t1, t2 = np.percentile(a, [100 / 3, 200 / 3])
    return [float(round(t1 / 10) * 10), float(round(t2 / 10) * 10)]


def write_manifest(records, path, size_thr):
    rows = []
    for r in records:
        b = r.boxes
        rows.append({
            "stem": r.stem, "video": r.video, "frame": r.frame, "hf_split": r.hf_split,
            **{f"split_{k}": v for k, v in r.split.items()},
            "width": r.width, "height": r.height, "n_boxes": len(b),
            "box_x1": b[0, 0] if len(b) else "", "box_y1": b[0, 1] if len(b) else "",
            "box_x2": b[0, 2] if len(b) else "", "box_y2": b[0, 3] if len(b) else "",
            "box_w": b[0, 2] - b[0, 0] if len(b) else "", "box_h": b[0, 3] - b[0, 1] if len(b) else "",
            "size_bucket": size_bucket(np.sqrt((b[0, 2] - b[0, 0]) * (b[0, 3] - b[0, 1])), size_thr) if len(b) else "",
            "label_status": r.label_status, "fused_conf": r.fused_conf, "support": r.support,
            "issues": ";".join(r.issues), "image_path": r.image_path,
            "md5": hashlib.md5(open(r.image_path, "rb").read()).hexdigest(),
        })
    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    return df


def write_audit(records, info, split_desc, protocols, size_thr, df, path):
    allb = np.concatenate([r.boxes for r in records if len(r.boxes)])
    bw, bh = allb[:, 2] - allb[:, 0], allb[:, 3] - allb[:, 1]
    sq = np.sqrt(bw * bh)
    res = Counter((r.width, r.height) for r in records)
    exts = Counter(Path(r.image_path).suffix.lower() for r in records)
    issues = Counter(i.split("_line")[0] for r in records for i in r.issues)
    dup = df[df.duplicated("md5", keep=False)]
    L = []
    L.append("# Dataset audit — `Tingwei-0213/drone_dataset_v4`\n")
    L.append("All numbers below are computed by `cprd/data.py` from the downloaded files.\n")
    L.append("## 1. Files and format\n")
    L.append(f"- Images: **{len(records)}** ({dict(exts)}); resolutions: {dict(res)}")
    L.append(f"- HF-provided splits: {dict(Counter(r.hf_split for r in records))} — **no test split is provided**.")
    L.append("- Annotation format: YOLO TXT (`class cx cy w h`, normalised), `data.yaml` names = "
             f"{info['names']}. Converted internally to absolute xyxy pixels.")
    L.append(f"- Annotated drone instances: **{len(allb)}**; boxes per image: "
             f"{dict(sorted(Counter(len(r.boxes) for r in records).items()))}")
    L.append(f"- Source videos (from file names `<video>_<frame>`): "
             f"{dict(sorted(Counter(r.video for r in records).items()))}")
    L.append(f"- Label files without image: {len(info['orphan_labels'])}; images without label file: "
             f"{issues.get('missing_label_file', 0)}; images with empty label file: {issues.get('empty_label', 0)}")
    L.append(f"- Annotation issues: {dict(issues) if issues else 'none'}")
    L.append(f"- Exact duplicate images (md5): {len(dup)}")
    L.append("\n## 2. Annotation provenance (important)\n")
    L.append(f"`labels_summary.csv` ({info['summary_rows']} rows) has columns `status`, `fused_conf`, `support`, "
             "which indicates that **labels were produced automatically by fusing several detectors/trackers "
             "(pseudo-labels), not manually drawn**. There is no evidence in the repository of manual verification.")
    st = Counter(r.label_status for r in records)
    L.append(f"- Status of downloaded images: {dict(st)}")
    L.append(f"- `support` (number of agreeing sources) among images: {dict(sorted(Counter(r.support for r in records).items()))}")
    fc = np.array([r.fused_conf for r in records])
    L.append(f"- `fused_conf`: min {np.nanmin(fc):.3f}, median {np.nanmedian(fc):.3f}, max {np.nanmax(fc):.3f}")
    L.append(f"- Frames listed in summary but absent from images: {len(info['summary_frames_without_image'])} "
             f"(status: {dict(info['summary_status_of_missing'])}) — presumably filtered out by the dataset author.")
    L.append("\n**Consequence:** every metric in this project is measured against these pseudo-labels, "
             "i.e. agreement with the automatic labelling pipeline, *not* against verified ground truth. "
             "A visual spot-check of sample frames (figure `fig01_dataset_samples.png`) shows boxes that are "
             "plausibly placed on the drone, but this is not a substitute for verification.")
    L.append("\n## 3. Bounding-box statistics (original pixels)\n")
    q = lambda a: " / ".join(f"{v:.0f}" for v in np.percentile(a, [0, 10, 50, 90, 100]))
    L.append("| quantity | min / p10 / median / p90 / max |\n|---|---|")
    L.append(f"| width | {q(bw)} |\n| height | {q(bh)} |\n| sqrt(area) | {q(sq)} |\n| aspect w/h | "
             + " / ".join(f"{v:.2f}" for v in np.percentile(bw / bh, [0, 10, 50, 90, 100])) + " |")
    L.append(f"\nCOCO size buckets (small < 32², medium < 96²): all {int((sq >= 96).sum())}/{len(sq)} boxes are "
             "COCO-'large', so COCO buckets are uninformative here. We therefore use **dataset-specific buckets on "
             f"sqrt(area)**: small < {size_thr[0]:.0f} px ≤ medium < {size_thr[1]:.0f} px ≤ large "
             "(tertiles of training GT sqrt(area) of the primary protocol, rounded to 10 px).")
    L.append("\n## 4. HF train/val split leakage check\n")
    L.append("The HF `val` split consists of 30-frame blocks (e.g. frames 120–149) whose neighbours (119, 150) are in "
             "`train`. Adjacent video frames are nearly identical, so the HF split leaks across the boundary. "
             "We do **not** use it; we build our own splits below.")
    L.append("\n## 5. Constructed splits\n")
    for pname, p in protocols.items():
        L.append(f"### Protocol `{pname}` ({p['type']})\n")
        L.append(f"Parameters: `{ {k: v for k, v in p.items() if k != 'type'} }`. Block assignment (block index → split): "
                 f"`{split_desc[pname]['blocks']}`\n")
        L.append("| split | images | boxes | per video | label status |\n|---|---|---|---|---|")
        for s in ["train", "val", "test", "excluded_guard", "excluded_video"]:
            rs = [r for r in records if r.split.get(pname) == s]
            if not rs:
                continue
            L.append(f"| {s} | {len(rs)} | {sum(len(r.boxes) for r in rs)} | "
                     f"{dict(sorted(Counter(r.video for r in rs).items()))} | {dict(Counter(r.label_status for r in rs))} |")
        rs = [r for r in records if r.split.get(pname) in ("train", "val", "test")]
        L.append("\nSize buckets per split: " + "; ".join(
            f"{s}: {dict(Counter(size_bucket(np.sqrt((r.boxes[0,2]-r.boxes[0,0])*(r.boxes[0,3]-r.boxes[0,1])), size_thr) for r in rs if r.split[pname]==s and len(r.boxes)))}"
            for s in ["train", "val", "test"]))
        # min temporal gap between test and train frames within a video
        gaps = []
        for v in sorted({r.video for r in rs}):
            tr = np.array([r.frame for r in rs if r.video == v and r.split[pname] == "train"])
            te = np.array([r.frame for r in rs if r.video == v and r.split[pname] == "test"])
            if len(tr) and len(te):
                gaps.append(f"{v}: {int(np.abs(te[:, None] - tr[None]).min())} frames")
        L.append(f"\nMinimum frame distance between any test and train frame of the same video: {gaps or 'n/a (different videos)'}\n")
    L.append("## 6. Limitations\n")
    L.append("- Only **two** source videos (outdoor scenes with paving/brick backgrounds, one quadcopter visible per "
             "frame); the within-video protocol therefore tests interpolation within a recording, not generalisation.")
    L.append("- The cross-video protocol trains on one recording and tests on another, which is a stronger but still "
             "narrow test (single scene type, single drone model).")
    L.append("- Ground truth = automatic pseudo-labels (see §2). Some test frames carry `rescued` labels; the 29 `weak` "
             "frames are not in the downloaded image set.")
    L.append("- In `cross_video`, the test video is dominated by drones in the *small* bucket while the training video has "
             "almost none (see size buckets above): this protocol mixes a scene shift with a scale shift.")
    Path(path).write_text("\n".join(L) + "\n")
