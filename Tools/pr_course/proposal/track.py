"""Fit Kalman noise on separate videos and replay the common YOLO detection stream."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np

from detect import INPUT, OUT, VIDEOS, sha, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drone"))
import analyze
import replay

DELAYS = (1, 3)
Q_GRID = (.1, .3, 1., 3., 10., 30., 100., 300., 1000., 3000.)
TRAIN = {"testv4": ("img7888",), "img7888": ("testv4",), "img7923": ("testv4", "img7888")}


def inputs(video):
    data = json.loads((OUT / f"yolo_{video}.json").read_text())
    gt, _ = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))
    if len(gt) != len(data["frames"]):
        raise ValueError(f"Misaligned reference/detections for {video}")
    return data, gt


def top(detections):
    return max(detections, key=lambda box: box[4], default=None)


def training_measurements(video):
    data, gt = inputs(video)
    for frame, (detections, truth) in enumerate(zip(data["frames"], gt)):
        box = top(replay.det_filter(detections, data["W"], data["H"], replay.DET_THR))
        if truth is None or box is None or replay.iou(box, truth) < .5:
            continue
        nominal = replay.R_BASE * np.clip((.5 / box[4]) ** 2, .5, 4.)
        yield frame, replay.to_cxcywh(box), replay.to_cxcywh(truth), float(nominal)


def fit_r(video, measurements):
    """Zero-mean Gaussian MLE of a scalar multiplier on the original confidence-dependent R."""
    if not measurements:
        raise ValueError(f"No R calibration pairs in {video}")
    squares = sum(float(np.sum((measured.astype(float) - truth)**2) / nominal)
                  for _, measured, truth, nominal in measurements)
    return dict(frames=len(measurements), sum_scaled_squares=squares, dimensions=4*len(measurements))


def innovation_loglik(measurements, delay, q, r):
    """Score the same trusted source measurements for every Q, with per-frame state prediction."""
    eligible = [(frame, z, nominal) for frame, z, _, nominal in measurements if frame % delay == 0]
    if len(eligible) < 2:
        raise ValueError("Need multiple calibration measurements")
    previous, initial, _ = eligible[0]
    kf = replay.make_kf(initial, q)
    ll = 0.
    eye = np.eye(4, dtype=np.float32)
    for frame, z, nominal in eligible[1:]:
        for _ in range(previous, frame):
            kf.predict()
        covariance = eye * float(r * nominal)
        kf.measurementNoiseCov = covariance
        innovation = z.astype(float) - kf.statePre[:4, 0]
        cov = kf.errorCovPre[:4, :4].astype(float) + covariance
        ll -= .5 * (innovation @ np.linalg.solve(cov, innovation) +
                    np.linalg.slogdet(cov)[1] + 4*math.log(2*math.pi))
        kf.correct(z.reshape(4, 1))
        previous = frame
    return ll, len(eligible)-1


def run_job(job):
    video, delay, arm, q, r, destination = job
    data, gt = inputs(video)
    if destination.exists():
        return json.loads(destination.read_text())
    cv2.setNumThreads(1)
    result = replay.run(str(INPUT / "videos" / f"{video}.mp4"), data,
                        L=delay, arm=arm, q_scale=q, r_scale=r)
    if len(result["outs"]) != len(gt):
        raise ValueError(f"Misaligned tracking replay for {video}")
    boxes = [None if box is None else [float(value) for value in box] for box in result["outs"]]
    write_json(destination, boxes)
    return boxes


def run(args):
    if args.stage == "fit":
        measurements = {v: list(training_measurements(v)) for v in VIDEOS[:2]}
        stats = {v: fit_r(v, points) for v, points in measurements.items()}
        scales = {}
        for video, training in TRAIN.items():
            scales[video] = (sum(stats[v]["sum_scaled_squares"] for v in training) /
                             sum(stats[v]["dimensions"] for v in training))
        fits = {}
        for video, training in TRAIN.items():
            for delay in DELAYS:
                scale = scales[video]
                rows = [[innovation_loglik(measurements[v], delay, q, scale) for q in Q_GRID]
                        for v in training]
                supports = [row[0][1] for row in rows]
                loglik = [sum(row[i][0] for row in rows) / sum(supports) for i in range(len(Q_GRID))]
                best = int(np.argmax(loglik))
                fits[f"{video}:{delay}"] = dict(video=video, delay=delay, train=list(training),
                    r_scale=scale, q_scale=Q_GRID[best], q_grid=Q_GRID, grid_mean_loglik=loglik,
                    common_support=dict(zip(training, supports)),
                    grid_boundary=best in (0, len(Q_GRID)-1))
        write_json(OUT / "tracker_fit.json", dict(fits=fits, r_samples=stats))
        print("Saved cross-video tracker fits", flush=True)
        return

    fit_file = OUT / "tracker_fit.json"
    fits = json.loads(fit_file.read_text())["fits"]
    cache = OUT / "replays" / sha(fit_file)
    yolo_hashes = {v: sha(OUT / f"yolo_{v}.json") for v in VIDEOS}
    jobs = []
    labels = []
    for key, fit in fits.items():
        v, delay = fit["video"], fit["delay"]
        for label, arm, q, r in (
            ("latest", "yolo_only", 1., 1.),
            ("fixed", "his", 1., 1.),
            ("learned", "his", fit["q_scale"], fit["r_scale"]),
        ):
            destination = cache / yolo_hashes[v] / f"L{delay}_{label}.json"
            jobs.append((v, delay, arm, q, r, destination))
            labels.append((key, label))
    outputs = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for (key, label), boxes in zip(labels, pool.map(run_job, jobs)):
            outputs.setdefault(key, {})[label] = boxes
            print(f"Test {key} {label}", flush=True)
    write_json(OUT / "tracks.json", outputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("fit", "evaluate"))
    parser.add_argument("--workers", type=int, default=4)
    run(parser.parse_args())
