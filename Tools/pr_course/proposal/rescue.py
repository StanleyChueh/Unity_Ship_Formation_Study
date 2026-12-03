"""Traditional rescue of low-confidence YOLO candidates (detection add-on), then tracking replay.

When the frozen YOLOv8s has no box at the 0.22 operating point, its own sub-threshold candidates are
rescored by a two-class Gaussian Bayes classifier (Ch. 2, Ch. 3-1). Its pattern vector combines
  * YOLO confidence (log),
  * HOG appearance: the proposal detector's HOG -> PCA -> Gaussian log-likelihood ratio (Ch. 1, 3-2),
  * a temporal position prior: distance and size change from the last accepted YOLO box (causal).
The classifier and its acceptance threshold are fitted leave-one-clip-out, so each clip is scored by
a model that never saw its frames. Ablations fit the same classifier on feature subsets; the
"confidence only" subset is equivalent to choosing a lower YOLO threshold.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import math
from time import perf_counter

import cv2
import numpy as np

from detect import INPUT, MODEL_SHA256, OUT, TEST_NAMES, VIDEOS, open_video, sha, write_json
from score import analyze, block_delta, raw_stats, read, replay, top
from traditional import HOG_ARGS, patch, prepare

CUTOFF = .22
FLOOR = .005          # lowest YOLO confidence considered for rescue
POOL = 20             # candidates per frame, by confidence
NO_HISTORY = 30       # frames; used as the gap when no box has been accepted yet
DELAYS = (1, 3)
FEATURES = ("log_conf", "hog_llr", "distance", "size_change", "gap")
SUBSETS = {
    "conf": ("log_conf",),
    "conf+temporal": ("log_conf", "distance", "size_change", "gap"),
    "conf+hog": ("log_conf", "hog_llr"),
    "full": FEATURES,
}
CHOSEN = "full"
FOLDS = {v: tuple(u for u in VIDEOS if u != v) for v in VIDEOS}
SUFFIX = ""


def configure(clips, suffix):
    """Restrict every stage to a subset of clips (leave-one-clip-out within that subset)."""
    global VIDEOS, FOLDS, SUFFIX
    VIDEOS = tuple(clips)
    FOLDS = {v: tuple(u for u in VIDEOS if u != v) for v in VIDEOS}
    SUFFIX = suffix


class HogBayes:
    """HOG -> PCA -> two-class Gaussian log-likelihood ratio from the Q1 proposal detector."""

    def __init__(self):
        with np.load(OUT / "traditional.npz") as stored:
            self.p = dict(stored)
        self.hog = cv2.HOGDescriptor(*HOG_ARGS)

    def __call__(self, gray, factors, boxes):
        if not boxes:
            return np.zeros(0)
        h = np.array([patch(self.hog, gray, np.asarray(b[:4]) * factors) for b in boxes])
        z = (h - self.p["center"]) @ self.p["projection"]
        d = z[:, None, :] - self.p["means"]
        logp = -.5 * (np.einsum("nci,cij,ncj->nc", d, self.p["inverses"], d) + self.p["logdets"])
        return logp[:, 1] - logp[:, 0]


def temporal(box, last, gap):
    if last is None:
        return 3., 0., math.log1p(NO_HISTORY)
    c, r = replay.to_cxcywh(box), replay.to_cxcywh(last)
    size = max(r[2], r[3], 1.)
    distance = math.log1p(math.hypot(c[0]-r[0], c[1]-r[1]) / size)
    change = abs(math.log(max(c[2]*c[3], 1.) / max(r[2]*r[3], 1.)))
    return distance, change, math.log1p(min(gap, NO_HISTORY))


def candidates(video):
    """Per rescue frame: candidate boxes, pattern vectors and labels. Uses only past YOLO boxes."""
    data = read(f"yolo_{video}")
    gt = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))[0]
    scorer = HogBayes()
    W, H = data["W"], data["H"]
    rows, last, last_frame, millis = [], None, None, []
    with open_video(video) as cap:
        for i, boxes in enumerate(data["frames"]):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Missing {video} frame {i}")
            best = top(boxes)
            if best is not None and best[4] >= CUTOFF:
                last, last_frame = best, i
                continue
            start = perf_counter()
            pool = sorted((b for b in replay.det_filter(boxes, W, H, FLOOR)), key=lambda b: -b[4])[:POOL]
            gray, factors = prepare(frame)
            llr = scorer(gray, factors, pool)
            gap = NO_HISTORY if last is None else i - last_frame
            x = [[math.log(b[4]), float(s), *temporal(b, last, gap)] for b, s in zip(pool, llr)]
            millis.append(1000 * (perf_counter() - start))
            truth = gt[i]
            y = [None if truth is None else int(replay.iou(truth, b) >= .5) for b in pool]
            rows.append(dict(frame=i, boxes=pool, x=x, y=y))
    return dict(video=video, rows=rows, frames=len(data["frames"]), rescue_ms=millis)


class GaussBayes:
    """Two-class Gaussian classifier with MLE mean/covariance per class; returns log-likelihood ratio."""

    def __init__(self, X, y):
        self.params = []
        for k in (1, 0):
            Z = X[y == k]
            S = np.cov(Z.T, bias=True).reshape(X.shape[1], X.shape[1]) + 1e-4 * np.eye(X.shape[1])
            self.params.append((Z.mean(0), np.linalg.inv(S), np.linalg.slogdet(S)[1]))

    def llr(self, X):
        g = [-.5 * (np.einsum("ni,ij,nj->n", X - mu, Si, X - mu) + ld) for mu, Si, ld in self.params]
        return g[0] - g[1]


def columns(subset):
    return [FEATURES.index(name) for name in subset]


def labelled(rows, subset):
    X = np.array([x for row in rows for x, y in zip(row["x"], row["y"]) if y is not None])
    y = np.array([y for row in rows for y in row["y"] if y is not None])
    return X[:, columns(subset)], y


def decide(model, rows, subset, threshold):
    """Index of the accepted candidate per rescue frame, or None."""
    picks = []
    for row in rows:
        if not row["x"]:
            picks.append(None)
            continue
        score = model.llr(np.array(row["x"])[:, columns(subset)])
        k = int(np.argmax(score))
        picks.append(k if score[k] > threshold else None)
    return picks


def pick_threshold(model, rows, subset, base_tp, base_fp, base_fn):
    """Maximize training-fold F1 of the whole stream (baseline frames plus rescues)."""
    best = None
    scored = []
    for row in rows:
        if row["x"]:
            s = model.llr(np.array(row["x"])[:, columns(subset)])
            k = int(np.argmax(s))
            scored.append((float(s[k]), row["y"][k]))
    for threshold in sorted({s for s, _ in scored}) + [np.inf]:
        tp = base_tp + sum(1 for s, y in scored if s >= threshold and y == 1)
        fp = base_fp + sum(1 for s, y in scored if s >= threshold and y == 0)
        fn = base_fn - sum(1 for s, y in scored if s >= threshold and y == 1)
        f1 = 2*tp / (2*tp + fp + fn)
        if best is None or f1 > best[0] + 1e-12:
            best = (f1, threshold)
    # Accept strictly above the boundary score: use the midpoint just below the chosen value.
    return best[1] - 1e-9 if np.isfinite(best[1]) else np.inf


def baseline_counts(video):
    data = read(f"yolo_{video}")
    gt = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))[0]
    stats, _ = raw_stats(gt, [top(b) for b in data["frames"]], CUTOFF)
    return stats


def stream(video, pool, picks, rescue_score):
    data = read(f"yolo_{video}")
    frames = [list(b) for b in data["frames"]]
    for row, k in zip(pool["rows"], picks):
        if k is not None:
            box = row["boxes"][k]
            frames[row["frame"]] = [[*box[:4], rescue_score]]
    return frames


def fit_and_apply():
    pools = {v: read(f"rescue_pool_{v}") for v in VIDEOS}
    base = {v: baseline_counts(v) for v in VIDEOS}
    fits, streams = {}, {}
    for subset_name, subset in SUBSETS.items():
        for video, training in FOLDS.items():
            rows = [row for v in training for row in pools[v]["rows"]]
            X, y = labelled(rows, subset)
            model = GaussBayes(X, y)
            bt = {k: sum(base[v][k] for v in training) for k in ("tp", "fp", "fn")}
            threshold = pick_threshold(model, rows, subset, bt["tp"], bt["fp"], bt["fn"])
            picks = decide(model, pools[video]["rows"], subset, threshold)
            fits[f"{subset_name}:{TEST_NAMES[video]}"] = dict(
                train=[TEST_NAMES[v] for v in training], positives=int(y.sum()), negatives=int((1-y).sum()),
                threshold=float(threshold), rescued=sum(k is not None for k in picks))
            streams[(subset_name, video)] = stream(video, pools[video], picks, CUTOFF)
    return fits, streams


def same_frame(gt, frames):
    leaders = [top(b) for b in frames]
    stats, hits = raw_stats(gt, leaders, CUTOFF)
    strict = [None if t is None else float(b is not None and b[4] >= CUTOFF and replay.iou(t, b) >= .75)
              for t, b in zip(gt, leaders)]
    known = [s for s in strict if s is not None]
    stats["success75"] = sum(known) / len(known)
    return stats, hits


def pooled(rows):
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    return dict(tp=tp, fp=fp, fn=fn, success50=tp/(tp+fn), precision=tp/(tp+fp), f1=2*tp/(2*tp+fp+fn))


def pooled_delta(per_clip_hits_a, per_clip_hits_b):
    """Block bootstrap over all clips jointly (30-frame blocks within each clip)."""
    a = [x for hits in per_clip_hits_a for x in hits]
    b = [x for hits in per_clip_hits_b for x in hits]
    return block_delta(a, b)


def simulate(job):
    video, delay, arm, detections = job
    cv2.setNumThreads(1)
    data = read(f"yolo_{video}")
    payload = {"W": data["W"], "H": data["H"], "frames": detections}
    outs = replay.run(str(INPUT / "videos" / f"{video}.mp4"), payload, L=delay, arm=arm)["outs"]
    return [None if box is None else [float(value) for value in box] for box in outs]


def track_scores(gt, outs):
    return raw_stats(gt, [None if b is None else [*map(float, replay.xyxy(b)), 1.] for b in outs], .5)


def evaluate(workers):
    fits, streams = fit_and_apply()
    truth = {v: analyze.fuse_gt(str(INPUT / f"gt_dino_{v}.json"))[0] for v in VIDEOS}
    mirror = {v: read(f"mirror_{v}") for v in VIDEOS}
    report = dict(operating_point=CUTOFF, floor=FLOOR, pool=POOL, features=FEATURES,
                  subsets={k: list(v) for k, v in SUBSETS.items()}, chosen=CHOSEN, fits=fits,
                  detection={}, pooled_detection={}, tracking={}, pooled_tracking={},
                  provenance=dict(model_sha256=MODEL_SHA256,
                                  pools={v: sha(OUT / f"rescue_pool_{v}.json") for v in VIDEOS}))
    arms = {"yolo": {v: read(f"yolo_{v}")["frames"] for v in VIDEOS}}
    for name in SUBSETS:
        arms[f"rescue_{name}"] = {v: streams[(name, v)] for v in VIDEOS}
    # Mirror retry (a second YOLO pass on a flipped frame) for reference; not a traditional method.
    arms["mirror"] = {}
    for v in VIDEOS:
        base = read(f"yolo_{v}")["frames"]
        arms["mirror"][v] = [r if r and top(r)[4] >= CUTOFF else b for b, r in zip(base, mirror[v]["frames"])]
    hits = {}
    for arm, per_video in arms.items():
        report["detection"][arm] = {}
        hits[arm] = []
        for v in VIDEOS:
            stats, h = same_frame(truth[v], per_video[v])
            report["detection"][arm][TEST_NAMES[v]] = stats
            hits[arm].append(h)
        rows = list(report["detection"][arm].values())
        p = pooled(rows)
        p["success75"] = sum(r["success75"] * (r["tp"] + r["fn"]) for r in rows) / sum(r["tp"] + r["fn"] for r in rows)
        if arm != "yolo":
            p["vs_yolo"] = pooled_delta(hits[arm], hits["yolo"])
        report["pooled_detection"][arm] = p
    pools = {v: read(f"rescue_pool_{v}") for v in VIDEOS}
    all_ms = [t for v in VIDEOS for t in pools[v]["rescue_ms"]]
    report["timing"] = dict(rescue_frames=len(all_ms), frames=sum(pools[v]["frames"] for v in VIDEOS),
                            rescue_median_ms=float(np.median(all_ms)), rescue_p95_ms=float(np.percentile(all_ms, 95)),
                            rescue_mean_ms_over_all_frames=float(np.sum(all_ms) / sum(pools[v]["frames"] for v in VIDEOS)),
                            mirror_mean_ms_over_all_frames=float(np.mean([t for v in VIDEOS for t in mirror[v]["extra_ms"]])))

    # Tracking: 2 x 2 of detection stream (YOLO / YOLO + rescue) and tracker (latest box / fixed tracker).
    tracks = read("tracks")
    jobs, labels = [], []
    for v in VIDEOS:
        for delay in DELAYS:
            for key, mode in (("rescue_latest", "yolo_only"), ("rescue_fixed", "his")):
                jobs.append((v, delay, mode, arms[f"rescue_{CHOSEN}"][v]))
                labels.append((v, delay, key))
    outputs = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for (v, delay, key), boxes in zip(labels, pool.map(simulate, jobs)):
            outputs.setdefault((v, delay), {})[key] = boxes
            print(f"{TEST_NAMES[v]} / {delay}: {key}", flush=True)
    track_hits = {}
    for (v, delay), extra in outputs.items():
        original = tracks[f"{v}:{delay}"]
        series = {"yolo_latest": original["latest"], "yolo_fixed": original["fixed"], **extra}
        metrics = {}
        for key, boxes in series.items():
            metrics[key], h = track_scores(truth[v], boxes)
            track_hits.setdefault((delay, key), []).append(h)
        report["tracking"][f"{TEST_NAMES[v]}:{delay}"] = metrics
    for delay in DELAYS:
        entry = {}
        for key in ("yolo_latest", "rescue_latest", "yolo_fixed", "rescue_fixed"):
            entry[key] = pooled([report["tracking"][f"{TEST_NAMES[v]}:{delay}"][key] for v in VIDEOS])
            if key != "yolo_latest":
                entry[key]["vs_yolo_latest"] = pooled_delta(track_hits[(delay, key)], track_hits[(delay, "yolo_latest")])
        entry["rescue_fixed"]["vs_yolo_fixed"] = pooled_delta(track_hits[(delay, "rescue_fixed")],
                                                              track_hits[(delay, "yolo_fixed")])
        report["pooled_tracking"][str(delay)] = entry
    write_json(OUT / f"rescue_report{SUFFIX}.json", report)
    write_json(OUT / f"rescue_tracks{SUFFIX}.json", {f"{v}:{d}": boxes for (v, d), boxes in outputs.items()})
    for arm, p in report["pooled_detection"].items():
        print(f"{arm:24s} success {p['success50']:.3f} precision {p['precision']:.3f} f1 {p['f1']:.3f} "
              f"s75 {p['success75']:.3f} {p.get('vs_yolo', '')}")
    for delay, entry in report["pooled_tracking"].items():
        for key, p in entry.items():
            print(f"delay {delay} {key:14s} success {p['success50']:.3f} precision {p['precision']:.3f} "
                  f"f1 {p['f1']:.3f} {p.get('vs_yolo_latest', '')}")


def build_pools(workers):
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(candidates, VIDEOS):
            v = result["video"]
            if read(f"yolo_{v}")["model_sha256"] != MODEL_SHA256:
                raise ValueError("Unexpected YOLO stream")
            write_json(OUT / f"rescue_pool_{v}.json", result)
            n = sum(1 for r in result["rows"] if any(y == 1 for y in r["y"]))
            print(f"{TEST_NAMES[v]}: {len(result['rows'])} rescue frames, {n} with a correct candidate", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("pool", "evaluate"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--clips", nargs="+", choices=VIDEOS, default=VIDEOS)
    parser.add_argument("--suffix", default="", help="appended to the report and track file names")
    options = parser.parse_args()
    configure(options.clips, options.suffix)
    cv2.setNumThreads(1)
    if options.stage == "pool":
        build_pools(options.workers)
    else:
        evaluate(options.workers)
