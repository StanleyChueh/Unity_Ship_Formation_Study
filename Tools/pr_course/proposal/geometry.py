"""Rerank traditional candidates using a box geometry prior fitted to release labels."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from detect import DATA, INPUT, OUT, sha, write_json
from extension import MODEL, VALIDATION, init_worker, motion_groups, predict
from score import analyze, average_precision, block_delta, raw_stats, read, strata, top
from traditional import read_item

NAME = "geometry_validation"
ARMS = ("traditional", "hog_svm")
WEIGHTS = (0., 1., 3., 6., 12., 24.)


def fit_prior():
    rows = []
    for path in sorted((DATA / "labels/train").glob("*.txt")):
        text = path.read_text().strip()
        if text:
            _, x, y, width, height = map(float, text.split())
            rows.append((x, y, np.log(width), np.log(height)))
    if len(rows) != 955:
        raise ValueError(f"Expected 955 training box labels, found {len(rows)}")
    cov = np.cov(rows, rowvar=False, bias=True)
    regularization = np.diag([.06**2, .06**2, .20**2, .20**2])
    return np.mean(rows, axis=0), np.linalg.inv(cov + regularization)


def rerank(boxes, width, height, mean, inverse, weight):
    if not boxes or weight == 0:
        return boxes
    rows = np.asarray(boxes)
    lo, hi = rows[:, :2], rows[:, 2:4]
    normalized_size = (hi - lo) / [width, height]
    features = np.column_stack(((hi + lo) / [2*width, 2*height],
                                np.log(np.maximum(normalized_size, 1e-6))))
    delta = features - mean
    rows[:, 4] -= .5 * weight * np.einsum("ij,jk,ik->i", delta, inverse, delta)
    return rows.tolist()


def apply(detector, calibration, arm):
    mean, inverse = (np.asarray(calibration[key]) for key in ("mean", "inverse"))
    weight = calibration["selected"][arm]["weight"]

    def detect(frame):
        boxes, stages = detector(frame)
        h, w = frame.shape[:2]
        return rerank(boxes, w, h, mean, inverse, weight), stages

    return detect


def select(workers):
    cv2.setNumThreads(1)
    svm = read(VALIDATION)
    source = dict(traditional=sha(OUT/"traditional.npz"), hog_svm=sha(MODEL))
    base_rows = read("validation_traditional")
    if source != {"traditional": base_rows["model_sha256"], "hog_svm": svm["model_sha256"]}:
        raise ValueError("Validation predictions must use the fitted detector files")
    config = svm["selected"]
    validation_rows = base_rows["rows"]
    if len(validation_rows) != 222:
        raise ValueError(f"Expected 222 validation rows, found {len(validation_rows)}")
    images = (read_item(DATA / "images/val" / row["image"])[0] for row in validation_rows)
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker,
                             initargs=(config["step"], config["refine"], config["rerank"])) as pool:
        svm_boxes = list(pool.map(predict, images))
    mean, inverse = fit_prior()
    validation, selected = {}, {}
    truth = [row["truth"] for row in validation_rows]
    for arm, candidates in zip(ARMS, ([row["boxes"] for row in validation_rows], svm_boxes)):
        variants = []
        for weight in WEIGHTS:
            boxes = [top(rerank(b, row["W"], row["H"], mean, inverse, weight))
                     for b, row in zip(candidates, validation_rows)]
            thresholds = sorted({b[4] for b in boxes if b is not None})
            stats, threshold = max(
                ((raw_stats(truth, boxes, t, known_negatives=True)[0], t) for t in thresholds),
                key=lambda item: (item[0]["f1"], item[1]),
            )
            variants.append(dict(weight=weight, threshold=threshold, **stats))
        validation[arm] = variants
        selected[arm] = max(variants, key=lambda r: (r["f1"], -r["weight"]))
        print(arm, selected[arm], flush=True)
    write_json(OUT / f"{NAME}.json", dict(mean=mean.tolist(), inverse=inverse.tolist(),
               validation=validation, selected=selected, source=source, svm_config=config))


def evaluate():
    report, prior = read("extension_report"), read(NAME)
    latency = read("latency_geometry")
    model_hashes = {"traditional": sha(OUT/"traditional.npz"), "hog_svm": sha(MODEL)}
    if (report["validation"]["selected"] != prior["svm_config"]
            or model_hashes != prior["source"]
            or latency["source"]["geometry"] != sha(OUT / f"{NAME}.json")):
        raise ValueError("Stale geometry or detector evaluation artifacts")
    mean, inverse = (np.asarray(prior[key]) for key in ("mean", "inverse"))
    counts = {method: Counter() for method in ARMS}
    for row in report["videos"].values():
        video = row["original"]
        gt, _ = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))
        annotated = [i for i, box in enumerate(gt) if box is not None]
        base = read(f"traditional_{video}")
        baseline = [top(boxes) for boxes in base["frames"]]
        _, baseline_hits = raw_stats(gt, baseline, report["thresholds"]["traditional"])
        yolo = read(f"yolo_{video}")
        _, yolo_hits = raw_stats(gt, [top(b) for b in yolo["frames"]], report["thresholds"]["yolo"])
        subgroup = {}
        for arm, stream in (("traditional", base), ("hog_svm", read(f"hog_svm_{video}"))):
            if stream["model_sha256"] != model_hashes[arm]:
                raise ValueError(f"Model mismatch for {video}/{arm}")
            mode = prior["selected"][arm]
            frames = [rerank(boxes, base["W"], base["H"], mean, inverse, mode["weight"])
                      for boxes in stream["frames"]]
            method = arm + "_geo"
            stats, hits = raw_stats(gt, [top(boxes) for boxes in frames], mode["threshold"])
            counts[arm].update({k: stats[k] for k in ("tp", "fp", "fn")})
            counts[arm]["only_vs_yolo"] += sum(hits[i] and not yolo_hits[i] for i in annotated)
            row["methods"][method] = dict(
                **stats, ap50=average_precision([frames[i] for i in annotated], [gt[i] for i in annotated]),
                strata=strata(gt, hits), delta_from_proposal=block_delta(hits, baseline_hits))
            subgroup[method] = hits
            write_json(OUT / f"{method}_{video}.json", dict(
                frames=frames, model_sha256=model_hashes[arm], geometry_sha256=latency["source"]["geometry"],
                video_sha256=base["video_sha256"]))
        for key, group in motion_groups(gt, subgroup).items():
            row["vertical"][key]["correct"].update(group["correct"])
    report["geometry"] = prior
    report["latency_pre_geometry"] = report["latency"]
    report["latency"] = {k: v for k, v in latency.items() if k != "samples"}
    for arm, total in counts.items():
        method = arm + "_geo"
        tp, fp, fn = total["tp"], total["fp"], total["fn"]
        report["pooled"][method] = dict(**total, success50=tp/(tp+fn),
                                       precision=tp/(tp+fp) if tp+fp else 0.,
                                       f1=2*tp/(2*tp+fp+fn))
        report["thresholds"][method] = prior["selected"][arm]["threshold"]
        report["model_bytes"][method] = report["model_bytes"][arm] + (OUT / f"{NAME}.json").stat().st_size
    write_json(OUT / "geometry_report.json", report)
    print({arm: report["pooled"][arm] for arm in ("traditional_geo", "hog_svm_geo")}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", nargs="?", choices=("select", "evaluate"), default="select")
    parser.add_argument("--workers", default=8, type=int)
    args = parser.parse_args()
    if args.stage == "select":
        select(args.workers)
    else:
        evaluate()
