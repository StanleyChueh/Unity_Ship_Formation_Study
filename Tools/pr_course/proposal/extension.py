"""Select the traditional extension on release validation, then evaluate held-out videos."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from detect import DATA, INPUT, OUT, TEST_NAMES, VIDEOS, open_video, sha, write_json
from hog_svm import load_detector
from score import ARMS, average_precision, block_delta, raw_stats, read, strata
from track import analyze, replay, top

MODES = ((2, False, False), (2, True, True), (1, True, False), (1, True, True))
MODEL = OUT / "hog_svm.npz"
VALIDATION = "extension_validation"
DETECTOR = None


def select(workers):
    cv2.setNumThreads(1)
    paths = sorted((DATA / "images/val").glob("*.jpg"))
    if len(paths) != 222:
        raise ValueError(f"Expected 222 validation images, found {len(paths)}")
    from traditional import read_item

    rows = [read_item(path) for path in paths]
    gt = [None if box is None else box.tolist() for _, box in rows]
    modes = []
    for step, refine, rerank in MODES:
        with ProcessPoolExecutor(max_workers=workers, initializer=init_worker,
                                 initargs=(step, refine, rerank)) as pool:
            boxes = [top(boxes) for boxes in pool.map(predict, (frame for frame, _ in rows))]
        thresholds = sorted({box[4] for box in boxes if box is not None})
        stats, threshold = max(
            ((raw_stats(gt, boxes, threshold, known_negatives=True)[0], threshold)
             for threshold in thresholds),
            key=lambda entry: (entry[0]["f1"], entry[1]),
        )
        row = dict(step=step, refine=refine, rerank=rerank, threshold=threshold, **stats)
        modes.append(row)
        print(row, flush=True)
    best = max(modes, key=lambda row: (row["f1"], -row["step"], row["refine"]))
    write_json(OUT / f"{VALIDATION}.json", dict(
        model_sha256=sha(MODEL), validation_images=len(gt), selected=best, modes=modes,
        selection_rule="Maximum validation top-box F1, then full pyramid, then refinement"))


def init_worker(step, refine, rerank):
    global DETECTOR
    cv2.setNumThreads(1)
    DETECTOR = load_detector(MODEL, stride_levels=step, refine=refine, rerank=rerank)


def predict(frame):
    return DETECTOR(frame)[0]


def stream_predictions(pool, cap):
    while True:
        batch = []
        for _ in range(24):
            ok, frame = cap.read()
            if not ok:
                break
            batch.append(frame)
        if not batch:
            return
        yield from pool.map(predict, batch)


def evaluate(workers):
    selection = read(VALIDATION)
    model_hash = sha(MODEL)
    if selection["model_sha256"] != model_hash:
        raise ValueError("Selection does not match the fitted detector")
    selected = selection["selected"]
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker,
                             initargs=(selected["step"], selected["refine"], selected["rerank"])) as pool:
        for name in VIDEOS:
            with open_video(name) as cap:
                fps = cap.get(cv2.CAP_PROP_FPS)
                frames = []
                for boxes in stream_predictions(pool, cap):
                    frames.append(boxes)
                    if len(frames) % 150 == 0:
                        print(f"{TEST_NAMES[name]}: {len(frames)} decoded frames", flush=True)
            expected = len(read(f"yolo_{name}")["frames"])
            if len(frames) != expected:
                raise ValueError(f"{name}: decoded {len(frames)} frames, expected {expected}")
            write_json(OUT / f"hog_svm_{name}.json", dict(
                fps=fps, frames=frames, selection=selected, model_sha256=model_hash,
                video_sha256=sha(INPUT / "videos" / f"{name}.mp4")))
            print(f"{TEST_NAMES[name]}: saved {len(frames)} frames", flush=True)


def motion_groups(gt, hits):
    """Report success by absolute vertical reference-box center travel per frame."""
    centers = [(box[1] + box[3])/2 if box is not None else np.nan for box in gt]
    travel = np.r_[np.nan, np.abs(np.diff(centers))]
    return {
        key: dict(n=int(mask.sum()), correct={
            arm: int(np.asarray(values, dtype=float)[mask].sum()) for arm, values in hits.items()
        })
        for key, mask in (("under_8", travel < 8), ("at_least_8", travel >= 8))
    }


def report():
    original, selection, tracks = read("report"), read(VALIDATION), read("tracks")
    model_hash = sha(MODEL)
    selected = selection["selected"]
    latency = read("latency_extension")
    if selection["model_sha256"] != model_hash or latency["source"]["hog_svm"] != model_hash:
        raise ValueError("Selection or latency comes from another model")
    if latency["source"]["hog_svm_config"] != selected:
        raise ValueError("Latency used a different traditional extension configuration")
    if any(latency["source"][arm] != original["detector_sha256"][arm] for arm in ("yolo", "traditional")):
        raise ValueError("Paired timing used different baseline weights")
    arms = "traditional", "hog_svm", "yolo"
    thresholds = {arm: (selected if arm == "hog_svm" else original["validation"][arm])["threshold"]
                  for arm in arms}
    grouped = {name: Counter() for name in arms}
    paired = Counter()
    outcomes = {(True, True): "both", (True, False): "hog_svm_only",
                (False, True): "yolo_only", (False, False): "neither"}
    videos, motion_track = {}, {}
    for name in VIDEOS:
        gt, _ = analyze.fuse_gt(str(INPUT / f"gt_dino_{name}.json"))
        annotated = [i for i, box in enumerate(gt) if box is not None]
        scores, hits = {}, {}
        for arm in arms:
            stream = read(f"{arm}_{name}")
            expected = model_hash if arm == "hog_svm" else original["detector_sha256"][arm]
            if (stream["model_sha256"] != expected
                    or stream["video_sha256"] != original["videos"][name]["video_sha256"]
                    or (arm == "hog_svm" and stream["selection"] != selected)):
                raise ValueError(f"Stale predictions for {arm}/{name}")
            frames = stream["frames"]
            stats, hits[arm] = raw_stats(gt, [top(boxes) for boxes in frames], thresholds[arm])
            grouped[arm].update({key: stats[key] for key in ("tp", "fp", "fn")})
            candidates_hit = sum(any(replay.iou(gt[i], box) >= .5 for box in frames[i])
                                 for i in annotated)
            grouped[arm]["candidate_hits"] += candidates_hit
            scores[arm] = dict(**stats,
                               ap50=average_precision([frames[i] for i in annotated], [gt[i] for i in annotated]),
                               candidate_recall50=candidates_hit / len(annotated),
                               strata=strata(gt, hits[arm]))
        for index in annotated:
            svm_hit = bool(hits["hog_svm"][index])
            yolo_hit = bool(hits["yolo"][index])
            paired[outcomes[svm_hit, yolo_hit]] += 1
        for key, info in original["tracking"].items():
            if info["video"] == name:
                tracker_hits = {}
                for arm in ARMS:
                    boxes = [None if b is None else [*replay.xyxy(b), 1.] for b in tracks[key][arm]]
                    _, tracker_hits[arm] = raw_stats(gt, boxes, .5)
                motion_track[key] = dict(alias=TEST_NAMES[name], delay=info["delay"],
                                         groups=motion_groups(gt, tracker_hits))
        videos[TEST_NAMES[name]] = dict(original=name, scored=len(annotated), frames=len(gt), methods=scores,
                                        vertical=motion_groups(gt, hits),
                                        svm_minus_baseline=block_delta(hits["hog_svm"], hits["traditional"]),
                                        svm_minus_yolo=block_delta(hits["hog_svm"], hits["yolo"]))
    pooled = {}
    for arm, counts in grouped.items():
        tp, fp, fn = (counts[key] for key in ("tp", "fp", "fn"))
        pooled[arm] = dict(**counts, precision=tp/(tp+fp) if tp+fp else 0,
                           success50=tp/(tp+fn), f1=2*tp/(2*tp+fp+fn),
                           candidate_recall50=counts["candidate_hits"]/(tp+fn))
    summary = dict(train=read("training_hog_svm"), validation=selection, thresholds=thresholds, videos=videos,
                   pooled=pooled, paired_localization=dict(paired), motion_tracking=motion_track,
                   latency={k: v for k, v in latency.items() if k != "samples"},
                   model_bytes={**original["detector_bytes"], "hog_svm": MODEL.stat().st_size})
    write_json(OUT / "extension_report.json", summary)
    print(pooled, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("select", "evaluate", "report"))
    parser.add_argument("--workers", default=6, type=int)
    args = parser.parse_args()
    if args.stage == "select":
        select(args.workers)
    elif args.stage == "evaluate":
        evaluate(args.workers)
    else:
        report()
