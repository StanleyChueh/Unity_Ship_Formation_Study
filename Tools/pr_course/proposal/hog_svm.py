"""Train a multiscale HOG–SVM drone detector on the pinned release's train split."""
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import cv2
import numpy as np
from scipy.optimize import minimize

from detect import DATA, DATA_REV, OUT, sha, write_json
from traditional import prepare, read_item, sha_name
from classic_detector import GaussBayes

WINDOW = 64, 40
HOG_ARGS = (WINDOW, (16, 16), (8, 8), (8, 8), 9)
CORE = np.array(WINDOW) * .8
MARGIN = (np.array(WINDOW) - CORE) / 2
STRIDE = 8


def warp(gray, box):
    x1, y1, x2, y2 = box
    sx, sy = CORE / (np.array([x2, y2]) - [x1, y1])
    matrix = np.array([[sx, 0, MARGIN[0] - sx*x1], [0, sy, MARGIN[1] - sy*y1]])
    return cv2.warpAffine(gray, matrix, WINDOW, borderMode=cv2.BORDER_REFLECT_101)


def overlaps(boxes, truth):
    if truth is None:
        return np.zeros(len(boxes))
    lo = np.maximum(boxes[:, :2], truth[:2])
    hi = np.minimum(boxes[:, 2:], truth[2:])
    intersection = np.prod(np.maximum(hi - lo, 0), axis=1)
    areas = np.prod(boxes[:, 2:] - boxes[:, :2], axis=1)
    return intersection / (areas + np.prod(truth[2:] - truth[:2]) - intersection)


def seed(path):
    image, truth = read_item(path)
    gray, factors = prepare(image)
    truth = None if truth is None else truth * factors
    hog = cv2.HOGDescriptor(*HOG_ARGS)
    rng = np.random.default_rng(int(sha_name(path)[:8], 16))
    pos, neg = [], []
    if truth is not None:
        size = truth[2:] - truth[:2]
        center = (truth[:2] + truth[2:]) / 2
        for i in range(5):
            offset = np.zeros(2) if i == 0 else rng.uniform(-.10, .10, 2)
            scale = np.ones(2) if i == 0 else np.exp(rng.uniform(-.17, .17, 2))
            middle = center + offset * size
            crop = warp(gray, np.r_[middle - size*scale/2, middle + size*scale/2])
            pos.extend(hog.compute(chip).ravel() for chip in (crop, cv2.flip(crop, 1)))
    h, w = gray.shape
    for _ in range(12):
        bw = np.exp(rng.uniform(np.log(30), np.log(min(.8*w, 700))))
        bh = min(.8*h, bw/rng.uniform(1.15, 3.9))
        x, y = rng.uniform([0, 0], [w-bw, h-bh])
        box = np.array([[x, y, x+bw, y+bh]])
        if overlaps(box, truth)[0] < .25:
            neg.append(hog.compute(warp(gray, box[0])).ravel())
    return pos, neg, truth


def svm(positive, negative):
    features = np.asarray([*positive, *negative], dtype=np.float32)
    labels = np.r_[np.ones(len(positive)), -np.ones(len(negative))].astype(np.float32)
    weights = np.r_[np.full(len(positive), .5/len(positive)),
                    np.full(len(negative), .5/len(negative))].astype(np.float32)
    penalty = .012

    def objective(theta):
        coefficients = theta[:-1].astype(np.float32)
        residual = np.maximum(0, 1 - labels * (features @ coefficients + theta[-1]))
        weighted = residual * weights
        slope = -2 * weighted * labels
        loss = residual @ weighted + penalty * (theta[:-1] @ theta[:-1])
        gradient = np.r_[features.T @ slope + 2*penalty*theta[:-1], slope.sum()]
        return loss, gradient

    fit = minimize(objective, np.zeros(features.shape[1] + 1), jac=True, method="L-BFGS-B",
                   options=dict(maxiter=300, gtol=1e-5))
    if not fit.success:
        raise RuntimeError(f"SVM optimization failed: {fit.message}")
    return fit.x.astype(np.float32)


class Pyramid:
    def __init__(self, coefficients, widths, aspects):
        self.hog = cv2.HOGDescriptor(*HOG_ARGS)
        self.hog.setSVMDetector(coefficients)
        self.geometry = [(np.array([bw, bw/ratio])) for bw in widths for ratio in aspects]

    def candidates(self, gray, *, floor, limit, describe):
        height, width = gray.shape
        for target in self.geometry:
            lw, lh = np.rint([width, height] * CORE / target).astype(int)
            if lw < WINDOW[0] or lh < WINDOW[1]:
                continue
            scaled = cv2.resize(gray, (lw, lh), interpolation=cv2.INTER_LINEAR)
            points, scores = self.hog.detect(scaled, hitThreshold=floor, winStride=(STRIDE, STRIDE))
            if not len(points):
                continue
            n = min(limit, len(scores))
            indices = np.argpartition(-scores, n-1)[:n]
            points, scores = points[indices], scores[indices]
            factor = np.array([width/lw, height/lh])
            boxes = np.column_stack(((points + MARGIN) * factor, (points + MARGIN + CORE) * factor))
            features = None
            if describe:
                locations = [tuple(map(int, xy)) for xy in points]
                features = self.hog.compute(scaled, winStride=(STRIDE, STRIDE), locations=locations)
                features = features.reshape(n, self.hog.getDescriptorSize())
            yield boxes, scores, features


def mine(path, coefficients, widths, aspects):
    image, truth = read_item(path)
    gray, factor = prepare(image)
    truth = None if truth is None else truth * factor
    scanner = Pyramid(coefficients, widths, aspects)
    groups = list(scanner.candidates(gray, floor=-.7, limit=8, describe=True))
    if not groups:
        return [], [], []
    boxes, scores, features = map(np.concatenate, zip(*groups))
    order = np.argsort(-scores, kind="stable")
    boxes, features = boxes[order], features[order]
    iou = overlaps(boxes, truth)
    negatives = features[iou < .3][:16]
    if truth is None:
        return [], negatives, []
    positives = features[iou >= .50][:12]
    matches = boxes[iou >= .50][:12]
    size = matches[:, 2:] - matches[:, :2]
    target = (truth - matches) / np.tile(size, (1, 2))
    return positives, negatives, target


def fit(workers):
    cv2.setNumThreads(1)
    paths = sorted((DATA / "images/train").glob("*.jpg"))
    if len(paths) != 1004:
        raise ValueError(f"Expected 1,004 train images, found {len(paths)}")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(seed, paths, chunksize=8))
        pos = [x for p, _, _ in rows for x in p]
        neg = [x for _, n, _ in rows for x in n]
        sizes = np.asarray([b[2:] - b[:2] for _, _, b in rows if b is not None])
        upper = min(680, np.percentile(sizes[:, 0], 99) * 1.30)
        widths = np.geomspace(32, upper, int(np.ceil(np.log(upper/32)/np.log(1.22))) + 1)
        aspects = np.clip(np.quantile(sizes[:, 0]/sizes[:, 1], [.15, .50, .85]), 1.1, 4.0)
        coefficients = svm(pos, neg)
        mining = partial(mine, coefficients=coefficients, widths=widths, aspects=aspects)
        print(f"Mining {len(paths[::2])} training images", flush=True)
        mined = list(pool.map(mining, paths[::2], chunksize=4))
    hard = [x for _, n, _ in mined for x in n]
    matched = [x for p, _, _ in mined for x in p]
    coefficients = svm(pos + matched, neg + hard)

    features = np.asarray(matched, dtype=np.float64)
    target = np.asarray([x for _, _, t in mined for x in t])
    center = features.mean(axis=0)
    centered = features - center
    ridge = np.linalg.solve(centered.T @ centered + 10*np.eye(centered.shape[1]),
                            centered.T @ (target - target.mean(axis=0)))
    target_mean = target.mean(axis=0)
    # Match the reranker's training samples to the windows proposed at inference.
    negative = np.asarray(hard)
    bayes = GaussBayes(np.vstack((negative, features)),
                      np.arange(len(negative) + len(features)) >= len(negative), d=32, reg=.03)
    means, inverses, logdets, priors = map(np.asarray, zip(*bayes.cls))
    OUT.mkdir(parents=True, exist_ok=True)
    model = OUT / "hog_svm.npz"
    temp = model.with_suffix(".tmp.npz")
    np.savez_compressed(temp, coefficients=coefficients, widths=widths, aspects=aspects,
                        center=center, ridge=ridge, target_mean=target_mean,
                        bayes_center=bayes.mu, projection=bayes.P, means=means,
                        inverses=inverses, logdets=logdets, priors=priors)
    temp.replace(model)
    write_json(OUT / "training_hog_svm.json",
               dict(dataset_revision=DATA_REV, manifest_sha256=sha(DATA/"SOURCES.csv"),
                    images=len(paths), labeled_images=len(sizes), positive_patches=len(pos),
                    negative_patches=len(neg), hard_negatives=len(hard), matched_windows=len(matched),
                    widths=widths.tolist(), aspects=aspects.tolist(), model_sha256=sha(model)))
    print(f"Saved {model} with {len(hard)} hard negatives and {len(matched)} matched windows", flush=True)


def load_detector(path, *, stride_levels=1, refine=False, rerank=False):
    with np.load(path) as model:
        scanner = Pyramid(model["coefficients"], model["widths"][::stride_levels], model["aspects"])
        center, ridge, mean = (model[key].astype(np.float32) for key in ("center", "ridge", "target_mean"))
        bayes_center, projection, means, inverses, logdets, priors = (
            model[key].astype(np.float32) for key in
            ("bayes_center", "projection", "means", "inverses", "logdets", "priors"))

    def detect(image):
        gray, factors = prepare(image)
        groups = list(scanner.candidates(gray, floor=-.8, limit=12, describe=refine or rerank))
        if not groups:
            return [], {}
        boxes = np.concatenate([r[0] for r in groups])
        scores = np.concatenate([r[1] for r in groups])
        order = np.argsort(-scores, kind="stable")[:400]
        boxes, scores = boxes[order], scores[order]
        if refine or rerank:
            features = np.concatenate([r[2] for r in groups])[order]
        if rerank:
            projected = (features - bayes_center) @ projection
            delta = projected[:, None, :] - means
            logp = -.5 * (np.einsum("nci,cij,ncj->nc", delta, inverses, delta) + logdets) + priors
            scores = logp[:, 1] - logp[:, 0]
        if refine:
            adjustment = np.clip((features - center) @ ridge + mean, -.30, .30)
            boxes += adjustment * np.tile(boxes[:, 2:] - boxes[:, :2], (1, 2))
        height, width = image.shape[:2]
        boxes = np.clip(boxes / factors, 0, [width, height, width, height])
        xywh = np.column_stack((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]))
        weights = scores - scores.min() + 1
        keep = np.asarray(cv2.dnn.NMSBoxes(xywh.tolist(), weights.tolist(), 0., .45), dtype=int)[:100]
        return np.column_stack((boxes[keep], scores[keep])).tolist(), {}

    return detect


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    fit(parser.parse_args().workers)
