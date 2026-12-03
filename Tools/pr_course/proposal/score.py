"""Score frame-aligned detection and tracking at IoU ≥ .5."""
import json

import numpy as np

from detect import DATA, INPUT, MODEL_REV, OUT, VIDEOS, sha, write_json
from track import analyze, replay, top

METHODS = ("traditional", "yolo")
ARMS = ("latest", "fixed", "learned")


def read(name):
    return json.loads((OUT / f"{name}.json").read_text())


def raw_stats(gt, boxes, threshold, *, known_negatives=False):
    if len(gt) != len(boxes):
        raise ValueError("Reference and predictions have different frame counts")
    tp = fp = fn = 0
    success, overlaps = [], []
    for truth, box in zip(gt, boxes):
        if truth is None and not known_negatives:
            success.append(None)
            continue
        selected = box is not None and box[4] >= threshold
        overlap = replay.iou(truth, box) if truth and selected else 0.
        hit = overlap >= .5
        tp += hit
        fp += selected and not hit
        fn += truth is not None and not hit
        success.append(float(hit) if truth is not None else None)
        if truth is not None:
            overlaps.append(overlap)
    precision = tp / (tp + fp) if tp + fp else 0.
    recall = tp / (tp + fn) if tp + fn else 0.
    return dict(tp=tp, fp=fp, fn=fn, precision=precision, recall=recall, success50=recall,
                f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0.,
                mean_iou=float(np.mean(overlaps)) if overlaps else None), success


def average_precision(frames, gt):
    records = [(box[4], frame, box) for frame, boxes in enumerate(frames) for box in boxes]
    positive = sum(g is not None for g in gt)
    if not positive or not records:
        return 0.
    records.sort(key=lambda record: -record[0])
    matched = set()
    tp = []
    for _, frame, box in records:
        hit = (frame not in matched and gt[frame] is not None and replay.iou(gt[frame], box) >= .5)
        if hit:
            matched.add(frame)
        tp.append(hit)
    cumulative = np.cumsum(tp)
    recall = cumulative / positive
    precision = cumulative / np.arange(1, len(tp)+1)
    envelope = np.maximum.accumulate(precision[::-1])[::-1]
    sampled = np.r_[envelope, 0.][np.searchsorted(recall, np.linspace(0., 1., 101))]
    return float(sampled.mean())


def validation(method):
    rows = read(f"validation_{method}")["rows"]
    gt = [row["truth"] for row in rows]
    # Q1 evaluates full-frame predictions. Q2 retains the teammate's tracker area gate.
    boxes = [top(row["boxes"]) for row in rows]
    scores = sorted({box[4] for box in boxes if box is not None})
    best_stats, best_threshold = max(
        ((raw_stats(gt, boxes, threshold, known_negatives=True)[0], threshold) for threshold in scores),
        key=lambda entry: (entry[0]["f1"], entry[1]),
    )
    return dict(threshold=best_threshold, frames=len(gt), negatives=gt.count(None), **best_stats)


def block_delta(a, b):
    diff = np.array([None if x is None or y is None else x-y for x, y in zip(a, b)], dtype=float)
    ranges = [diff[i:i+30] for i in range(0, len(diff), 30)]
    sums = np.asarray([np.nansum(block) for block in ranges])
    counts = np.asarray([np.isfinite(block).sum() for block in ranges])
    rng = np.random.default_rng(42)
    picked = rng.integers(len(ranges), size=(2000, len(ranges)))
    denominators = counts[picked].sum(axis=1)
    total = sums[picked].sum(axis=1)
    samples = total[denominators > 0] / denominators[denominators > 0]
    return dict(delta=float(np.nanmean(diff)), ci95=np.percentile(samples, [2.5, 97.5]).tolist())


def strata(gt, success):
    widths = [g[2] - g[0] if g else np.nan for g in gt]
    cy = np.array([(g[1] + g[3])/2 if g else np.nan for g in gt])
    dy = np.r_[np.nan, np.abs(np.diff(cy))]
    s = np.asarray(success, dtype=float)
    selections = {
        "width_under_160_px": np.array(widths) < 160,
        "width_160_px_and_over": np.array(widths) >= 160,
        "vertical_under_8_px": dy < 8,
        "vertical_8_px_and_over": dy >= 8,
    }
    return {key: dict(n=int(mask.sum()), success50=float(s[mask].mean()) if mask.any() else None)
            for key, mask in selections.items()}


def run():
    provenance = read("training")
    fits = read("tracker_fit")
    tracks = read("tracks")
    latency = read("latency")
    validation_data = {m: validation(m) for m in METHODS}
    source = {"yolo": sha(DATA / "1120best.pt"), "traditional": provenance["model_sha256"]}
    if source != latency["source"]:
        raise ValueError("Latency uses different model artifacts")
    for method in METHODS:
        if read(f"validation_{method}")["model_sha256"] != source[method]:
            raise ValueError(f"Validation uses different {method} artifact")
    report = dict(training=provenance, validation=validation_data, videos={}, tracking={}, yolo_revision=MODEL_REV,
                  detector_sha256=source, detector_bytes={
                      "yolo": (DATA / "1120best.pt").stat().st_size,
                      "traditional": (OUT / "traditional.npz").stat().st_size,
                  }, latency={k: v for k, v in latency.items() if k != "samples"})
    for v in VIDEOS:
        gt, states = analyze.fuse_gt(str(INPUT / f"gt_dino_{v}.json"))
        file_hash = sha(INPUT / "videos" / f"{v}.mp4")
        detection = {}
        series = {}
        for m in METHODS:
            stream = read(f"{m}_{v}")
            frames = stream["frames"]
            if len(frames) != len(gt) or stream["model_sha256"] != source[m] or stream["video_sha256"] != file_hash:
                raise ValueError(f"Stale or misaligned predictions for {m}, {v}")
            scores, success = raw_stats(gt, [top(boxes) for boxes in frames], validation_data[m]["threshold"])
            series[m] = success
            annotated = [i for i, g in enumerate(gt) if g is not None]
            ap50 = average_precision([frames[i] for i in annotated], [gt[i] for i in annotated])
            detection[m] = dict(**scores, ap50=ap50, strata=strata(gt, success))
            if m == "yolo":
                detection[m]["model_card_threshold"] = raw_stats(gt, [top(boxes) for boxes in frames], .22)[0]
        for key, fit in fits["fits"].items():
            if fit["video"] != v:
                continue
            results, hits = {}, {}
            for arm in ARMS:
                boxes = tracks[key][arm]
                if len(boxes) != len(gt):
                    raise ValueError(f"Misaligned tracker output {key} {arm}")
                scores, success = raw_stats(gt, [None if b is None else [*replay.xyxy(b), 1.] for b in boxes], .5)
                results[arm], hits[arm] = scores, success
            report["tracking"][key] = dict(
                **fit, simulated_ms=1000*fit["delay"]/stream["fps"], arms=results,
                learned_minus_fixed=block_delta(hits["learned"], hits["fixed"]),
                learned_minus_latest=block_delta(hits["learned"], hits["latest"]),
            )
        report["videos"][v] = dict(frames=len(gt), scored=sum(x is not None for x in gt), rescued=states.count("rescued"),
            fps=stream["fps"], detection=detection, yolo_minus_traditional=block_delta(series["yolo"], series["traditional"]),
            video_sha256=file_hash, reference_sha256=sha(INPUT / f"gt_dino_{v}.json"))
    report["r_samples"] = fits["r_samples"]
    write_json(OUT / "report.json", report)


if __name__ == "__main__":
    run()
