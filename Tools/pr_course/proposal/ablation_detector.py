"""Ablation of the Q1 traditional detector on test1 and test2.

Arms (same HOG window, scales, aspects, stride, NMS and validation-selected threshold):
  full       HOG -> Fisher LDA scan proposes 24 windows per scale -> PCA(24) -> Gaussian Bayes score
             (the existing traditional.npz detector and its saved predictions)
  no_flda    HOG -> PCA(24) -> Gaussian Bayes scores EVERY window; the 24 best per scale are kept.
             Trained without LDA: hard negatives are mined by the Bayes model, and the final model keeps
             all negatives (random + both mining passes). A strict copy of traditional.fit, whose final
             model sees only second-pass negatives, collapsed without the LDA gate (kept as *_mirror_recipe).
  dense_orig the original traditional.npz Bayes model, but scanning every window (LDA removed at test only)
  flda_only  HOG -> Fisher LDA scan; the LDA score itself is the detector confidence (no PCA, no Bayes)
  pca_flda_bayes  HOG -> PCA(24) -> Fisher LDA (1-D) -> 1-D Gaussian Bayes (Fisherfaces order). The score is a
             linear projection of HOG, so every window is scanned with OpenCV's linear HOG scanner and the
             24 windows per scale with the highest Bayes log-odds are kept.
  flda_bayes HOG -> Fisher LDA (1-D, the full detector's own direction) -> 1-D Gaussian Bayes, no PCA; scanned
             the same way. Both 1-D arms are fitted on exactly the training windows of the full detector
             (reproduced by `collect`), with all negatives (random + both mining passes).

    python ablation_detector.py fit        # train the no-FLDA model
    python ablation_detector.py collect    # reproduce the full detector's training windows, fit the 1-D arms
    python ablation_detector.py predict    # validation + test1/test2 predictions for no_flda and flda_only
    python ablation_detector.py time       # CPU time of all arms on the same frames, one process
    python ablation_detector.py score      # thresholds on validation, metrics on test1/test2
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from time import perf_counter
import sys

import cv2
import numpy as np

from detect import DATA, OUT, open_video, sha, write_json
from score import analyze, average_precision, block_delta, raw_stats, read, replay, top
from traditional import (CONTEXT, HOG_ARGS, MAX_DETECTIONS, PROPOSALS_PER_LEVEL, STRIDE, WIN_H, WIN_W,
                         Scanner, prepare, read_item, seed_samples, load_detector)
from traditional import mine as flda_mine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from classic_detector import GaussBayes, fisher, iou

CLIPS = {"testv4": "test1", "img7888": "test2"}
ARMS = ("full", "pca_flda_bayes", "no_flda", "flda_bayes", "flda_only", "dense_orig")
ONE_D = OUT / "ablation_1d.npz"
MODEL = OUT / "traditional_noflda.npz"
INPUT = Path(__file__).resolve().parents[3] / "Experiments/PR_Course/drone"


def levels(gray, widths, aspects):
    """Yield (scaled image, explicit window locations, box mapper) for every scale and aspect."""
    height, width = gray.shape
    for bw in widths:
        for aspect in aspects:
            sx = WIN_W * (1 - 2 * CONTEXT) / bw
            sy = WIN_H * (1 - 2 * CONTEXT) / (bw / aspect)
            lw, lh = round(width * sx), round(height * sy)
            if lw < WIN_W or lh < WIN_H:
                continue
            scaled = cv2.resize(gray, (lw, lh), interpolation=cv2.INTER_LINEAR)
            xs = np.arange(0, lw - WIN_W + 1, STRIDE)
            ys = np.arange(0, lh - WIN_H + 1, STRIDE)
            grid = np.array([(x, y) for y in ys for x in xs])
            boxes = np.column_stack(((grid[:, 0] + CONTEXT * WIN_W) * width / lw, (grid[:, 1] + CONTEXT * WIN_H) * height / lh,
                                     (grid[:, 0] + (1 - CONTEXT) * WIN_W) * width / lw, (grid[:, 1] + (1 - CONTEXT) * WIN_H) * height / lh))
            yield scaled, grid, boxes


class DenseBayes:
    """Score every HOG window with the PCA + Gaussian Bayes log-likelihood ratio."""

    def __init__(self, params, widths, aspects):
        self.p, self.widths, self.aspects = params, widths, aspects
        self.hog = cv2.HOGDescriptor(*HOG_ARGS)

    def llr(self, features):
        z = (features - self.p["center"]) @ self.p["projection"]
        d = z[:, None, :] - self.p["means"]
        logp = -.5 * (np.einsum("nci,cij,ncj->nc", d, self.p["inverses"], d) + self.p["logdets"]) + self.p["priors"]
        return logp[:, 1] - logp[:, 0]

    def scan(self, gray, per_level=None, keep_features=False):
        out = []
        for scaled, grid, boxes in levels(gray, self.widths, self.aspects):
            locations = [tuple(map(int, g)) for g in grid]
            feats = self.hog.compute(scaled, winStride=(STRIDE, STRIDE), locations=locations)
            feats = feats.reshape(len(locations), self.hog.getDescriptorSize())
            scores = self.llr(feats)
            if per_level:
                k = min(per_level, len(scores))
                chosen = np.argpartition(-scores, k - 1)[:k]
                boxes, feats, scores = boxes[chosen], feats[chosen], scores[chosen]
            out.append((boxes, feats if keep_features else None, scores))
        return out


def bayes_params(bayes):
    means, inverses, logdets, priors = map(np.asarray, zip(*bayes.cls))
    return dict(center=bayes.mu, projection=bayes.P, means=means, inverses=inverses, logdets=logdets, priors=priors)


def mine(path, params, widths, aspects):
    """Hard-negative mining with the Bayes model ranking all windows (mirrors traditional.mine)."""
    image, truth = read_item(path)
    gray, factors = prepare(image)
    truth = None if truth is None else truth * factors
    groups = DenseBayes(params, widths, aspects).scan(gray, per_level=PROPOSALS_PER_LEVEL, keep_features=True)
    boxes, feats, scores = (np.concatenate(x) for x in zip(*groups))
    order = np.argsort(-scores, kind="stable")
    overlaps = np.array([0. if truth is None else iou(b, truth) for b in boxes[order]])
    return list(feats[order[overlaps >= .50][:12]]), list(feats[order[overlaps < .25][:18]])


def fit(workers):
    reference = np.load(OUT / "traditional.npz")
    widths, aspects = reference["widths"], reference["aspects"]
    train = sorted((DATA / "images/train").glob("*.jpg"))
    if len(train) != 1004:
        raise ValueError("Expected the 1,004 released training images")
    cv2.setNumThreads(1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        seed = list(pool.map(seed_samples, train, chunksize=8))
        p = np.asarray([x for positive, _, _ in seed for x in positive])
        n = np.asarray([x for _, negative, _ in seed for x in negative])
        label = lambda neg, pos: np.arange(len(neg) + len(pos)) >= len(neg)
        first_model = bayes_params(GaussBayes(np.vstack((n, p)), label(n, p), d=24, reg=.03))
        print(f"Bayes-ranked mining, first pass: {len(train[::3])} images", flush=True)
        first = list(pool.map(partial(mine, params=first_model, widths=widths, aspects=aspects), train[::3], chunksize=3))
        hard = np.asarray([x for _, negative in first for x in negative])
        neg = np.vstack((n, hard))
        second_model = bayes_params(GaussBayes(np.vstack((neg, p)), label(neg, p), d=24, reg=.03))
        print(f"Bayes-ranked mining, second pass: {len(train[1::2])} images", flush=True)
        second = list(pool.map(partial(mine, params=second_model, widths=widths, aspects=aspects), train[1::2], chunksize=3))
    positives = np.asarray([x for positive, _ in second for x in positive])
    negatives = np.asarray([x for _, negative in second for x in negative])
    pos = np.vstack((p, positives)) if len(positives) else p
    every = np.vstack((neg, negatives))
    final = GaussBayes(np.vstack((every, pos)), label(every, pos), d=24, reg=.03)
    np.savez_compressed(MODEL, widths=widths, aspects=aspects, **bayes_params(final))
    write_json(OUT / "training_noflda.json", dict(random_negatives=len(n), hard_negatives=len(hard),
                                                  second_pass_positives=len(positives), second_pass_negatives=len(negatives),
                                                  model_sha256=sha(MODEL)))
    print(f"Saved {MODEL}", flush=True)


def collect(workers):
    """Re-run the full detector's training-window collection, then fit the two 1-D Bayes arms on it."""
    ref = dict(np.load(OUT / "traditional.npz"))
    widths, aspects = ref["widths"], ref["aspects"]
    train = sorted((DATA / "images/train").glob("*.jpg"))
    cv2.setNumThreads(1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        seed = list(pool.map(seed_samples, train, chunksize=8))
        p = np.asarray([x for positive, _, _ in seed for x in positive])
        n = np.asarray([x for _, negative, _ in seed for x in negative])
        direction = fisher(p, n)["w"]
        floor = np.quantile(n @ direction, .90)
        first = list(pool.map(partial(flda_mine, settings=(direction, floor, widths, aspects)), train[::3], chunksize=3))
        hard = np.asarray([x for _, negative in first for x in negative])
        direction = fisher(p, np.vstack((n, hard)))["w"]
        floor = np.quantile(n @ direction, .90)
        if not np.allclose(direction, ref["direction"], atol=1e-5):
            raise ValueError("Could not reproduce the full detector's Fisher direction")
        second = list(pool.map(partial(flda_mine, settings=(direction, floor, widths, aspects)), train[1::2], chunksize=3))
    pos = np.vstack([p] + [np.asarray(x) for x, _ in second if len(x)])
    neg = np.vstack([n, hard] + [np.asarray(x) for _, x in second if len(x)])

    def gauss1d(sp, sn):
        return dict(m1=sp.mean(), v1=sp.var(), m0=sn.mean(), v0=sn.var(),
                    lp1=np.log(len(sp) / (len(sp) + len(sn))), lp0=np.log(len(sn) / (len(sp) + len(sn))))

    # HOG -> FLDA -> Bayes: the full detector's own direction, 1-D Gaussians on its scores.
    w_fb = ref["direction"].astype(np.float64)
    fb = gauss1d(pos @ w_fb, neg @ w_fb)
    # HOG -> PCA -> FLDA -> Bayes: PCA(24) on all training windows, FLDA inside PCA space.
    X = np.vstack((neg, pos))
    mu = X.mean(0)
    _, _, Vt = np.linalg.svd(X - mu, full_matrices=False)
    P = Vt[:24].T
    w_z = fisher((pos - mu) @ P, (neg - mu) @ P)["w"].astype(np.float64)
    w_pf = P @ w_z
    b_pf = -float(mu @ w_pf)
    pf = gauss1d(pos @ w_pf + b_pf, neg @ w_pf + b_pf)
    np.savez_compressed(ONE_D, widths=widths, aspects=aspects, flda_bayes_w=w_fb, flda_bayes_b=0.,
                        pca_flda_bayes_w=w_pf, pca_flda_bayes_b=b_pf,
                        **{f"flda_bayes_{k}": v for k, v in fb.items()}, **{f"pca_flda_bayes_{k}": v for k, v in pf.items()})
    write_json(OUT / "ablation_1d_training.json", dict(positives=len(pos), negatives=len(neg),
                                                       flda_bayes={k: float(v) for k, v in fb.items()},
                                                       pca_flda_bayes={k: float(v) for k, v in pf.items()},
                                                       pca_variance_kept=float((Vt[:24] @ (X - mu).T).var(axis=1).sum() / (X - mu).var(axis=0).sum())))
    print(f"Saved {ONE_D}: {len(pos)} positive and {len(neg)} negative training windows", flush=True)


class LinearBayes1D:
    """Scan every window with a linear HOG score s = w.x + b, rank by 1-D Gaussian Bayes log-odds."""

    def __init__(self, arm):
        with np.load(ONE_D) as stored:
            q = {k[len(arm) + 1:]: stored[k] for k in stored.files if k.startswith(arm + "_")}
            self.widths, self.aspects = stored["widths"], stored["aspects"]
        self.b = float(q["b"])
        self.g = {k: float(q[k]) for k in ("m1", "v1", "m0", "v0", "lp1", "lp0")}
        self.hog = cv2.HOGDescriptor(*HOG_ARGS)
        self.hog.setSVMDetector(np.r_[q["w"], 0].astype(np.float32))

    def llr(self, s):
        g = self.g
        return (-.5 * ((s - g["m1"]) ** 2 / g["v1"] + np.log(g["v1"])) + g["lp1"]
                + .5 * ((s - g["m0"]) ** 2 / g["v0"] + np.log(g["v0"])) - g["lp0"])

    def __call__(self, image):
        gray, factors = prepare(image)
        height, width = gray.shape
        boxes_all, scores_all = [], []
        for bw in self.widths:
            for aspect in self.aspects:
                sx = WIN_W * (1 - 2 * CONTEXT) / bw
                sy = WIN_H * (1 - 2 * CONTEXT) / (bw / aspect)
                lw, lh = round(width * sx), round(height * sy)
                if lw < WIN_W or lh < WIN_H:
                    continue
                scaled = cv2.resize(gray, (lw, lh), interpolation=cv2.INTER_LINEAR)
                points, weights = self.hog.detect(scaled, hitThreshold=-1e9, winStride=(STRIDE, STRIDE))
                if not len(points):
                    continue
                score = self.llr(np.asarray(weights, dtype=np.float64).ravel() + self.b)
                k = min(PROPOSALS_PER_LEVEL, len(score))
                chosen = np.argpartition(-score, k - 1)[:k]
                x, y = np.asarray(points)[chosen].T
                boxes_all.append(np.column_stack(((x + CONTEXT * WIN_W) * width / lw, (y + CONTEXT * WIN_H) * height / lh,
                                                  (x + (1 - CONTEXT) * WIN_W) * width / lw, (y + (1 - CONTEXT) * WIN_H) * height / lh)))
                scores_all.append(score[chosen])
        if not boxes_all:
            return [], {}
        boxes, scores = np.concatenate(boxes_all), np.concatenate(scores_all)
        keep = nms(boxes, scores)
        return np.column_stack((boxes[keep] / factors, scores[keep]))[:MAX_DETECTIONS].tolist(), {}


def nms(boxes, scores):
    xywh = np.column_stack((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]))
    weights = (scores - scores.min() + 1.).tolist()
    keep = np.asarray(cv2.dnn.NMSBoxes(xywh.tolist(), weights, 0., .45, top_k=600), dtype=int).ravel()
    return keep


def make_detector(arm):
    if arm == "full":
        return load_detector(OUT / "traditional.npz")
    if arm in ("no_flda", "dense_orig"):
        with np.load(MODEL if arm == "no_flda" else OUT / "traditional.npz") as stored:
            params = dict(stored)
        scanner = DenseBayes(params, params["widths"], params["aspects"])

        def detect(image):
            gray, factors = prepare(image)
            groups = scanner.scan(gray, per_level=PROPOSALS_PER_LEVEL)
            boxes = np.concatenate([g[0] for g in groups])
            scores = np.concatenate([g[2] for g in groups])
            keep = nms(boxes, scores)
            return np.column_stack((boxes[keep] / factors, scores[keep]))[:MAX_DETECTIONS].tolist(), {}
        return detect
    if arm in ("pca_flda_bayes", "flda_bayes"):
        return LinearBayes1D(arm)
    if arm == "flda_only":
        with np.load(OUT / "traditional.npz") as stored:
            params = dict(stored)
        scanner = Scanner(*(params[k] for k in ("direction", "floor", "widths", "aspects")))

        def detect(image):
            gray, factors = prepare(image)
            groups = list(scanner.proposals(gray))
            if not groups:
                return [], {}
            boxes = np.concatenate([g[0] for g in groups])
            scores = np.concatenate([g[2] for g in groups]).astype(float)
            keep = nms(boxes, scores)
            return np.column_stack((boxes[keep] / factors, scores[keep]))[:MAX_DETECTIONS].tolist(), {}
        return detect
    raise ValueError(arm)


_DETECTOR = {}


def _run(job):
    arm, image = job
    if arm not in _DETECTOR:
        cv2.setNumThreads(1)
        _DETECTOR[arm] = make_detector(arm)
    return _DETECTOR[arm](image)[0]


def predict(workers, options_arms=("no_flda", "dense_orig", "flda_only")):
    val = sorted((DATA / "images/val").glob("*.jpg"))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for arm in options_arms:
            images = [read_item(path)[0] for path in val]
            boxes = list(pool.map(_run, [(arm, im) for im in images], chunksize=4))
            rows = [dict(image=path.name, truth=None if (t := read_item(path)[1]) is None else t.tolist(), boxes=b)
                    for path, b in zip(val, boxes)]
            write_json(OUT / f"validation_ablation_{arm}.json", dict(rows=rows))
            print(f"{arm}: validation done", flush=True)
            for video, alias in CLIPS.items():
                frames = []
                with open_video(video) as cap:
                    while True:
                        ok, frame = cap.read()
                        if not ok:
                            break
                        frames.append(frame)
                result = list(pool.map(_run, [(arm, f) for f in frames], chunksize=8))
                write_json(OUT / f"ablation_{arm}_{video}.json", dict(frames=result))
                print(f"{arm}: {alias} done ({len(result)} frames)", flush=True)


def time_arms(threads):
    """All arms on the same frames used by the deck's CPU timing (test1/test2 rows), interleaved."""
    cv2.setNumThreads(threads)
    samples = [s for s in read("latency_geometry")["samples"] if s["method"] == "traditional" and s["video"] in CLIPS]
    wanted = sorted({(s["video"], s["frame"]) for s in samples})
    frames = []
    for video in CLIPS:
        indices = {f for v, f in wanted if v == video}
        with open_video(video) as cap:
            i = 0
            while indices:
                ok, frame = cap.read()
                if not ok:
                    break
                if i in indices:
                    frames.append(frame)
                    indices.discard(i)
                i += 1
    detectors = {arm: make_detector(arm) for arm in ARMS}
    for arm in ARMS:
        for frame in frames[:5]:
            detectors[arm](frame)
    times = {arm: [] for arm in ARMS}
    for repeat in range(2):
        for k, frame in enumerate(frames):
            for j in range(len(ARMS)):
                arm = ARMS[(k + j + repeat) % len(ARMS)]
                start = perf_counter()
                detectors[arm](frame)
                times[arm].append(1000 * (perf_counter() - start))
    stats = {arm: dict(n=len(t), p50_ms=float(np.median(t)), p95_ms=float(np.percentile(t, 95)),
                       within_30fps=float(np.mean(np.array(t) <= 1000 / 30))) for arm, t in times.items()}
    write_json(OUT / "ablation_latency.json", dict(threads=threads, frames=len(frames), stats=stats))
    print(stats)


def validation_threshold(rows):
    gt = [row["truth"] for row in rows]
    leaders = [top(row["boxes"]) for row in rows]
    scores = sorted({b[4] for b in leaders if b is not None})
    stats, threshold = max(((raw_stats(gt, leaders, t, known_negatives=True)[0], t) for t in scores),
                           key=lambda e: (e[0]["f1"], e[1]))
    return threshold, stats


def candidate_recall(gt, frames):
    known = [(g, f) for g, f in zip(gt, frames) if g is not None]
    return sum(any(replay.iou(g, b) >= .5 for b in f) for g, f in known) / len(known)


def score():
    report = dict(clips=list(CLIPS.values()), arms={})
    hits = {}
    for arm in ARMS:
        if arm == "full":
            rows = read("validation_traditional")["rows"]
            streams = {v: read(f"traditional_{v}")["frames"] for v in CLIPS}
        else:
            rows = read(f"validation_ablation_{arm}")["rows"]
            streams = {v: read(f"ablation_{arm}_{v}")["frames"] for v in CLIPS}
        threshold, val = validation_threshold(rows)
        per_clip = {}
        tp = fp = fn = 0
        hits[arm] = []
        cand = []
        aps = []
        for video, alias in CLIPS.items():
            gt = analyze.fuse_gt(str(INPUT / f"gt_dino_{video}.json"))[0]
            frames = streams[video]
            stats, h = raw_stats(gt, [top(f) for f in frames], threshold)
            known = [i for i, g in enumerate(gt) if g is not None]
            stats["ap50"] = average_precision([frames[i] for i in known], [gt[i] for i in known])
            stats["candidate_recall50"] = candidate_recall(gt, frames)
            per_clip[alias] = stats
            tp, fp, fn = tp + stats["tp"], fp + stats["fp"], fn + stats["fn"]
            hits[arm] += h
            cand.append((stats["candidate_recall50"], stats["tp"] + stats["fn"]))
            aps.append(stats["ap50"])
        pooled = dict(tp=tp, fp=fp, fn=fn, success50=tp / (tp + fn), precision=tp / (tp + fp) if tp + fp else 0.,
                      f1=2 * tp / (2 * tp + fp + fn), ap50=float(np.mean(aps)),
                      candidate_recall50=sum(c * n for c, n in cand) / sum(n for _, n in cand))
        report["arms"][arm] = dict(threshold=float(threshold), validation=val, clips=per_clip, pooled=pooled)
    for arm in ARMS[1:]:
        report["arms"][arm]["vs_full"] = block_delta(hits[arm], hits["full"])
    latency = OUT / "ablation_latency.json"
    if latency.exists():
        report["latency"] = read("ablation_latency")
    write_json(OUT / "ablation_report.json", report)
    for arm, r in report["arms"].items():
        p = r["pooled"]
        print(f"{arm:10s} val {r['validation']['success50']:.3f} | test success {p['success50']:.3f} precision {p['precision']:.3f} "
              f"f1 {p['f1']:.3f} AP50 {p['ap50']:.3f} cand {p['candidate_recall50']:.3f} {r.get('vs_full', '')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("fit", "collect", "predict", "time", "score"))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--arms", nargs="+", default=["no_flda", "dense_orig", "flda_only"])
    options = parser.parse_args()
    {"fit": lambda: fit(options.workers), "collect": lambda: collect(options.workers), "predict": lambda: predict(options.workers, options.arms),
     "time": lambda: time_arms(options.threads), "score": score}[options.stage]()
