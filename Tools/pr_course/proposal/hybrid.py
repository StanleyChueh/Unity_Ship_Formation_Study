"""Test classical box correction and mirror rescue with the frozen YOLO checkpoint."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from time import perf_counter

import cv2
import numpy as np

from detect import DATA, INPUT, MODEL_SHA256, OUT, TEST_NAMES, VIDEOS, open_video, sha, write_json, yolo_detector
from score import analyze, average_precision, block_delta, raw_stats, read, replay, top
from traditional import HOG_ARGS, patch, read_item

CUTOFF = .22
DELAYS = (1, 3)
STRENGTHS = (0., .25, .5, 1.)
ARMS = ("yolo", "ridge", "mirror", "hybrid")


def detector(threads):
    weights = DATA / "1120best.pt"
    if sha(weights) != MODEL_SHA256:
        raise ValueError("Unexpected YOLO weights")
    cv2.setNumThreads(threads)
    return yolo_detector(weights, threads, "cpu")


def training_predictions(threads):
    detect = detector(threads)
    paths = sorted((DATA / "images/train").glob("*.jpg"))
    if len(paths) != 1004:
        raise ValueError(f"Expected 1004 training images, found {len(paths)}")
    paths = paths[::2]
    rows = []
    for path in paths:
        frame, truth = read_item(path)
        if truth is not None:
            boxes, _ = detect(frame)
            candidate = top(boxes)
            if candidate is not None and replay.iou(truth.tolist(), candidate) >= .5:
                rows.append(dict(name=path.name, box=candidate, truth=truth.tolist()))
        if len(rows) % 100 == 0 and truth is not None:
            print(f"{len(rows)} matching release training boxes", flush=True)
    write_json(OUT / "hybrid_train.json", dict(rows=rows, images=len(paths), model_sha256=MODEL_SHA256))


def mirrored_boxes(detect, frame, baseline):
    """Only ask the frozen detector for a mirrored view when none of its boxes passes."""
    best = top(baseline)
    if best is not None and best[4] >= CUTOFF:
        return None, 0.
    start = perf_counter()
    reflected, _ = detect(cv2.flip(frame, 1))
    width = frame.shape[1]
    boxes = [[width - x2, y1, width - x1, y2, score] for x1, y1, x2, y2, score in reflected]
    return boxes, 1000 * (perf_counter() - start)


def mirror_streams(threads):
    detect = detector(threads)
    for video in VIDEOS:
        original = read(f"yolo_{video}")
        frames, millis = [], []
        with open_video(video) as cap:
            for i, baseline in enumerate(original["frames"]):
                ok, frame = cap.read()
                if not ok:
                    raise ValueError(f"Missing {video} frame {i}")
                new, elapsed = mirrored_boxes(detect, frame, baseline)
                frames.append(new)
                millis.append(elapsed)
        used = sum(row is not None for row in frames)
        write_json(OUT / f"mirror_{video}.json", dict(
            frames=frames, extra_ms=millis, model_sha256=MODEL_SHA256,
            yolo_stream_sha256=sha(OUT / f"yolo_{video}.json"), trigger=CUTOFF))
        print(f"{TEST_NAMES[video]}: mirror used on {used}/{len(frames)} frames", flush=True)


def feature(gray, box, hog=None):
    h, w = gray.shape
    x1, y1, x2, y2 = box[:4]
    bw, bh = x2 - x1, y2 - y1
    geometry = np.array([(x1+x2)/(2*w), (y1+y2)/(2*h), np.log(bw/w), np.log(bh/h),
                         x1/w, y1/h, (w-x2)/w, (h-y2)/h])
    return geometry if hog is None else np.r_[geometry, patch(hog, gray, box[:4])]


def fit_regression(features, targets, penalty):
    center = features.mean(axis=0)
    scale = np.maximum(features.std(axis=0), .04)
    z = (features - center) / scale
    offset = targets.mean(axis=0)
    coef = np.linalg.solve(z.T @ z + penalty * len(z) * np.eye(z.shape[1]),
                           z.T @ (targets - offset))
    return dict(center=center.tolist(), scale=scale.tolist(), offset=offset.tolist(), coef=coef.tolist())


class Refiner:
    def __init__(self, config):
        self.mode = config["mode"]
        self.strength = config["strength"]
        self.hog = cv2.HOGDescriptor(*HOG_ARGS) if self.mode == "hog" and self.strength else None
        self.model = {key: np.asarray(value) for key, value in config["model"].items()}

    def boxes(self, gray, boxes):
        if not self.strength or not boxes:
            return boxes
        h, w = gray.shape
        result = []
        for x1, y1, x2, y2, score in boxes:
            if x2 <= x1 or y2 <= y1:
                continue
            xyxy = np.array([x1, y1, x2, y2])
            z = (feature(gray, xyxy, self.hog) - self.model["center"]) / self.model["scale"]
            delta = self.strength * np.clip(z @ self.model["coef"] + self.model["offset"], -.2, .2)
            size = np.array([x2-x1, y2-y1]*2)
            updated = np.clip(xyxy + delta*size, 0, [w, h, w, h])
            result.append([*updated.tolist(), score])
        return result


def strict_success(gt, boxes, threshold):
    hits, n = 0, 0
    for truth, box in zip(gt, boxes):
        if truth is not None:
            n += 1
            hits += box is not None and box[4] >= threshold and replay.iou(truth, box) >= .75
    return hits/n


def detect_metrics(gt, boxes, threshold=CUTOFF, *, known_negatives=False):
    leaders = [top(proposals) for proposals in boxes]
    stats, hits = raw_stats(gt, leaders, threshold, known_negatives=known_negatives)
    stats["success75"] = strict_success(gt, leaders, threshold)
    return stats, hits


def calibrate():
    cv2.setNumThreads(1)
    training = read("hybrid_train")
    validation = read("validation_yolo")
    if any(row["model_sha256"] != MODEL_SHA256 for row in (training, validation)):
        raise ValueError("Both release streams must come from the frozen checkpoint")
    hog = cv2.HOGDescriptor(*HOG_ARGS)
    features, targets = [], []
    for row in training["rows"]:
        gray = cv2.imread(str(DATA / "images/train" / row["name"]), cv2.IMREAD_GRAYSCALE)
        box = np.array(row["box"][:4])
        target = np.array(row["truth"])
        features.append(feature(gray, box, hog))
        targets.append((target - box) / np.tile(box[2:] - box[:2], 2))
    f, y = np.array(features), np.array(targets)
    models = {"geometry": fit_regression(f[:, :8], y, .02), "hog": fit_regression(f, y, .35)}
    rows = validation["rows"]
    frames = [cv2.imread(str(DATA / "images/val" / row["image"]), cv2.IMREAD_GRAYSCALE) for row in rows]
    if len(rows) != 222 or any(frame is None for frame in frames):
        raise ValueError("Validation requires all 222 published validation images")
    gt = [row["truth"] for row in rows]
    candidates = []
    configurations = (("geometry", 0.), *((k, s) for k in models for s in STRENGTHS[1:]))
    for mode, strength in configurations:
        state = dict(mode=mode, strength=strength, model=models[mode])
        refine = Refiner(state)
        predictions = [refine.boxes(frame, row["boxes"]) for frame, row in zip(frames, rows)]
        stats, _ = detect_metrics(gt, predictions, known_negatives=True)
        candidates.append(dict(mode=mode, strength=strength, **stats))
    # Preserve ordinary localization first. Use stricter overlap to choose among configurations
    # with the same number of ordinary hits, and then prefer a weaker transformation.
    best = max(candidates, key=lambda row: (row["f1"], row["success75"], row["mean_iou"], -row["strength"]))
    write_json(OUT / "hybrid_fit.json", dict(
        model_sha256=MODEL_SHA256, train_count=training["images"], matched_train=len(training["rows"]),
        validation_count=len(gt), selected=best, candidates=candidates, model=models[best["mode"]],
        source=dict(train=sha(OUT/"hybrid_train.json"), validation=sha(OUT/"validation_yolo.json"))))
    print("Validation-selected box correction:", best, flush=True)


def processed_streams(video, original, mirror, refiner):
    streams = {arm: [] for arm in ARMS}
    ridge_ms = []
    with open_video(video) as cap:
        for i, (base, reflect) in enumerate(zip(original["frames"], mirror["frames"], strict=True)):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Missing {video} frame {i}")
            chosen = reflect if reflect and top(reflect)[4] >= CUTOFF else base
            start = perf_counter()
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if refiner.hog else frame[:, :, 0]
            corrected = refiner.boxes(gray, base)
            ridge_ms.append(1000 * (perf_counter() - start))
            streams["yolo"].append(base)
            streams["ridge"].append(corrected)
            streams["mirror"].append(chosen)
            streams["hybrid"].append(corrected if chosen is base else refiner.boxes(gray, chosen))
    return streams, ridge_ms


def simulate(job):
    video, delay, arm, metadata, detections = job
    cv2.setNumThreads(1)
    data = {**metadata, "frames": detections}
    result = replay.run(str(INPUT / "videos" / f"{video}.mp4"), data, L=delay, arm=arm)
    return result["outs"]


def score_outcomes(gt, outs):
    return raw_stats(gt, [None if box is None else [*map(float, replay.xyxy(box)), 1.]
                         for box in outs], .5)


def pooled_stats(rows):
    tp, fp, fn = (sum(row[key] for row in rows) for key in ("tp", "fp", "fn"))
    return dict(tp=tp, fp=fp, fn=fn, success50=tp/(tp+fn),
                precision=tp/(tp+fp) if tp+fp else 0., f1=2*tp/(2*tp+fp+fn))


def evaluate(workers):
    cv2.setNumThreads(1)
    fit = read("hybrid_fit")
    if fit["model_sha256"] != MODEL_SHA256:
        raise ValueError("Refinement model is incompatible with the YOLO checkpoint")
    refine = Refiner({**fit["selected"], "model": fit["model"]})
    original_tracks = read("tracks")
    original_report = read("report")
    report = dict(detection={}, tracking={}, operating_point=CUTOFF,
                  refiner={key: value for key, value in fit.items() if key != "model"},
                  provenance=dict(model_sha256=MODEL_SHA256, fit_sha256=sha(OUT/"hybrid_fit.json"),
                                  benchmark_sha256=sha(OUT/"report.json")), timings={})
    jobs, labels, truth = [], [], {}
    rms, mms = [], []
    for video in VIDEOS:
        alias = TEST_NAMES[video]
        source = OUT / f"yolo_{video}.json"
        original, mirror = read(f"yolo_{video}"), read(f"mirror_{video}")
        if (mirror["trigger"] != CUTOFF or mirror["yolo_stream_sha256"] != sha(source)
                or any(d["model_sha256"] != MODEL_SHA256 for d in (original, mirror))
                or original["video_sha256"] != sha(INPUT / "videos" / f"{video}.mp4")):
            raise ValueError(f"Stale predictions for {video}")
        gt = truth[video] = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))[0]
        streams, elapsed = processed_streams(video, original, mirror, refine)
        known = [i for i, box in enumerate(gt) if box is not None]
        report["detection"][alias] = {}
        hits = {}
        for arm, frames in streams.items():
            stats, hits[arm] = detect_metrics(gt, frames)
            stats["ap50"] = average_precision([frames[i] for i in known], [gt[i] for i in known])
            report["detection"][alias][arm] = stats
        for arm in ARMS[1:]:
            report["detection"][alias][arm]["vs_yolo"] = block_delta(hits[arm], hits["yolo"])
        if report["detection"][alias]["yolo"]["tp"] != original_report["videos"][video]["detection"]["yolo"]["model_card_threshold"]["tp"]:
            raise ValueError(f"Baseline mismatch for {video}")
        metadata = {key: original[key] for key in ("W", "H")}
        for delay in DELAYS:
            for key, mode in (("hybrid_latest", "yolo_only"), ("hybrid_fixed", "his")):
                jobs.append((video, delay, mode, metadata, streams["hybrid"]))
                labels.append((video, delay, key))
        rms.extend(elapsed)
        mms.extend(mirror["extra_ms"])
        print(f"{alias}: completed same-frame scoring", flush=True)

    replay_outputs = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for (video, delay, key), boxes in zip(labels, pool.map(simulate, jobs)):
            replay_outputs.setdefault((video, delay), {})[key] = boxes
            print(f"{TEST_NAMES[video]} / {delay}: {key}", flush=True)
    for (video, delay), augmented in replay_outputs.items():
        original = original_tracks[f"{video}:{delay}"]
        tracks = {"yolo_latest": original["latest"], "yolo_fixed": original["fixed"], **augmented}
        metrics, hits = {}, {}
        for key, boxes in tracks.items():
            metrics[key], hits[key] = score_outcomes(truth[video], boxes)
        alias = TEST_NAMES[video]
        report["tracking"][f"{alias}:{delay}"] = dict(
            delay=delay, clip=alias, arms=metrics,
            hybrid_fixed_vs_yolo_fixed=block_delta(hits["hybrid_fixed"], hits["yolo_fixed"]),
            hybrid_fixed_vs_yolo_latest=block_delta(hits["hybrid_fixed"], hits["yolo_latest"]))
    report["pooled_detection"] = {
        arm: dict(**pooled_stats([data[arm] for data in report["detection"].values()]),
                  success75=float(np.average(
                      [data[arm]["success75"] for data in report["detection"].values()],
                      weights=[data[arm]["tp"] + data[arm]["fn"] for data in report["detection"].values()])))
        for arm in ARMS}
    report["pooled_tracking"] = {
        delay: {arm: pooled_stats([entry["arms"][arm] for entry in report["tracking"].values()
                                  if entry["delay"] == delay])
                for arm in ("yolo_latest", "yolo_fixed", "hybrid_latest", "hybrid_fixed")}
        for delay in DELAYS}
    report["timings"] = dict(extra_mirror_invocations=sum(t > 0 for t in mms), frames=len(mms),
                             mirror_mean_ms_over_all_frames=float(np.mean(mms)),
                             ridge_median_ms=float(np.median(rms)))
    write_json(OUT / "hybrid_report.json", report)
    print(report["pooled_detection"], report["pooled_tracking"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("train-predictions", "mirror", "calibrate", "evaluate"))
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--workers", type=int, default=6)
    options = parser.parse_args()
    if options.stage == "train-predictions":
        training_predictions(options.threads)
    elif options.stage == "mirror":
        mirror_streams(options.threads)
    elif options.stage == "calibrate":
        calibrate()
    else:
        evaluate(options.workers)
