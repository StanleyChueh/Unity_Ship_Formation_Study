"""Train and run the proposal's HOG → Fisher LDA → PCA → Gaussian Bayes detector."""
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
import sys

import cv2
import numpy as np

from detect import DATA, DATA_REV, OUT, sha, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from classic_detector import GaussBayes, fisher, iou

WIN_W, WIN_H = 48, 32
STRIDE, CONTEXT = 8, 0.125
HOG_ARGS = ((WIN_W, WIN_H), (16, 16), (8, 8), (8, 8), 9)
MAX_SIDE = 960
PROPOSALS_PER_LEVEL = 24
MAX_DETECTIONS = 100


def prepare(image):
    height, width = image.shape[:2]
    scale = min(1., MAX_SIDE / max(height, width))
    size = round(width * scale), round(height * scale)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if scale < 1:
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    return gray, np.array([size[0] / width, size[1] / height] * 2)


def read_item(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Unreadable image {path}")
    height, width = image.shape[:2]
    text = (DATA / "labels" / path.parent.name / f"{path.stem}.txt").read_text().strip()
    if not text:
        return image, None
    cls, cx, cy, bw, bh = map(float, text.split())
    if cls != 0 or min(bw, bh) <= 0:
        raise ValueError(f"Invalid drone label for {path}")
    box = np.array([(cx-bw/2)*width, (cy-bh/2)*height, (cx+bw/2)*width, (cy+bh/2)*height])
    return image, box


def patch(hog, gray, box, flip=False):
    x1, y1, x2, y2 = box
    sx = WIN_W * (1 - 2 * CONTEXT) / (x2 - x1)
    sy = WIN_H * (1 - 2 * CONTEXT) / (y2 - y1)
    transform = np.array([[sx, 0, CONTEXT*WIN_W-sx*x1], [0, sy, CONTEXT*WIN_H-sy*y1]])
    chip = cv2.warpAffine(gray, transform, (WIN_W, WIN_H), borderMode=cv2.BORDER_REFLECT)
    return hog.compute(cv2.flip(chip, 1) if flip else chip).ravel()


def seed_samples(path):
    image, truth = read_item(path)
    gray, factors = prepare(image)
    truth = None if truth is None else truth * factors
    height, width = gray.shape
    rng = np.random.default_rng(int(sha_name(path)[:8], 16))
    hog = cv2.HOGDescriptor(*HOG_ARGS)
    positive = [] if truth is None else [patch(hog, gray, truth, flip) for flip in (False, True)]
    negative = []
    for _ in range(14):
        bw = np.exp(rng.uniform(np.log(20), np.log(min(width*.7, 550))))
        bh = bw / rng.uniform(1.2, 3.5)
        x, y = rng.uniform(0, width-bw), rng.uniform(0, height-bh)
        box = x, y, x+bw, y+bh
        if truth is None or iou(box, truth) < 0.15:
            negative.append(patch(hog, gray, box))
    return positive, negative, truth


def sha_name(path):
    from hashlib import sha256

    return sha256(path.name.encode()).hexdigest()


class Scanner:
    """Use OpenCV's dense linear HOG scan, then compute descriptors only at retained peaks."""

    def __init__(self, direction, floor, widths, aspects):
        self.hog = cv2.HOGDescriptor(*HOG_ARGS)
        self.hog.setSVMDetector(np.r_[direction, 0].astype(np.float32))
        self.floor = float(floor)
        self.widths, self.aspects = widths, aspects

    def proposals(self, gray):
        height, width = gray.shape
        for bw in self.widths:
            for aspect in self.aspects:
                sx = WIN_W * (1 - 2 * CONTEXT) / bw
                sy = WIN_H * (1 - 2 * CONTEXT) / (bw / aspect)
                lw, lh = round(width*sx), round(height*sy)
                if lw < WIN_W or lh < WIN_H:
                    continue
                scaled = cv2.resize(gray, (lw, lh), interpolation=cv2.INTER_LINEAR)
                points, scores = self.hog.detect(scaled, hitThreshold=self.floor, winStride=(STRIDE, STRIDE))
                if not len(points):
                    continue
                k = min(PROPOSALS_PER_LEVEL, len(scores))
                chosen = np.argpartition(-scores, k - 1)[:k]
                locations = [tuple(map(int, point)) for point in points[chosen]]
                desc = self.hog.compute(scaled, winStride=(STRIDE, STRIDE), locations=locations)
                features = desc.reshape(k, self.hog.getDescriptorSize())
                x, y = points[chosen].T
                boxes = np.column_stack((
                    (x + CONTEXT*WIN_W)*width/lw, (y + CONTEXT*WIN_H)*height/lh,
                    (x + (1-CONTEXT)*WIN_W)*width/lw, (y + (1-CONTEXT)*WIN_H)*height/lh,
                ))
                yield boxes, features, scores[chosen]


def mine(path, settings):
    image, truth = read_item(path)
    gray, factors = prepare(image)
    truth = None if truth is None else truth * factors
    scanner = Scanner(*settings)
    candidates = list(scanner.proposals(gray))
    if not candidates:
        return [], []
    boxes, features, scores = map(np.concatenate, zip(*candidates))
    order = np.argsort(-scores, kind="stable")
    overlaps = [0. if truth is None else iou(b, truth) for b in boxes[order]]
    return (list(features[order[np.asarray(overlaps) >= .50][:12]]),
            list(features[order[np.asarray(overlaps) < .25][:18]]))


def fit(workers):
    manifest = DATA / "SOURCES.csv"
    import csv

    with manifest.open(newline="") as stream:
        records = list(csv.DictReader(stream))
    train = sorted((DATA / "images/train").glob("*.jpg"))
    if len(train) != 1004:
        raise ValueError(f"Expected 1004 training images, found {len(train)}")
    cv2.setNumThreads(1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        seed = list(pool.map(seed_samples, train, chunksize=8))
        p = np.asarray([x for positive, _, _ in seed for x in positive])
        n = np.asarray([x for _, negative, _ in seed for x in negative])
        boxes = np.asarray([box for _, _, box in seed if box is not None])
        if len(boxes) != 955:
            raise ValueError(f"Expected 955 training boxes, found {len(boxes)}")
        widths = boxes[:, 2] - boxes[:, 0]
        ratios = widths / (boxes[:, 3] - boxes[:, 1])
        lower = max(20, float(np.percentile(widths, 1)) * .8)
        upper = min(600, float(np.percentile(widths, 99)) * 1.25)
        scales = np.geomspace(lower, upper, int(np.ceil(np.log(upper/lower)/np.log(1.24))) + 1)
        aspects = np.clip(np.quantile(ratios, [.3, .7]), 1., 4.)
        direction = fisher(p, n)["w"]
        floor = np.quantile(n @ direction, .90)
        print(f"Mining first pass for {len(train[::3])} training images", flush=True)
        first = list(pool.map(partial(mine, settings=(direction, floor, scales, aspects)), train[::3], chunksize=3))
        hard = np.asarray([x for _, negative in first for x in negative])
        direction = fisher(p, np.vstack((n, hard)))["w"]
        floor = np.quantile(n @ direction, .90)
        print(f"Collecting second-pass candidates for {len(train[1::2])} training images", flush=True)
        second = list(pool.map(partial(mine, settings=(direction, floor, scales, aspects)), train[1::2], chunksize=3))
    positives = np.asarray([x for positive, _ in second for x in positive])
    negatives = np.asarray([x for _, negative in second for x in negative])
    pos = np.vstack((p, positives)) if len(positives) else p
    X = np.vstack((negatives, pos))
    y = np.arange(len(X)) >= len(negatives)
    bayes = GaussBayes(X, y, d=24, reg=.03)
    means, inverses, logdets, priors = map(np.asarray, zip(*bayes.cls))
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "traditional.npz"
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, direction=direction, floor=floor, widths=scales, aspects=aspects,
                        center=bayes.mu, projection=bayes.P, means=means, inverses=inverses,
                        logdets=logdets, priors=priors)
    temp.replace(target)
    write_json(OUT / "training.json", dict(dataset_revision=DATA_REV, source_manifest_sha256=sha(manifest),
                                          manifest_rows=len(records), images=len(train), train_boxes=len(boxes),
                                          random_negatives=len(n), hard_negatives=len(hard),
                                          bayes_proposal_positives=len(positives),
                                          bayes_proposal_negatives=len(negatives), widths=scales.tolist(),
                                          aspects=aspects.tolist(), model_sha256=sha(target)))
    print(f"Saved {target}", flush=True)


def load_detector(path):
    with np.load(path) as stored:
        params = dict(stored)
    scanner = Scanner(*(params[k] for k in ("direction", "floor", "widths", "aspects")))
    center, projection = params["center"], params["projection"]

    def detect(image):
        gray, factors = prepare(image)
        candidates = list(scanner.proposals(gray))
        if not candidates:
            return [], {}
        boxes, features, _ = map(np.concatenate, zip(*candidates))
        z = (features - center) @ projection
        d = z[:, None, :] - params["means"]
        logp = -.5 * (np.einsum("nci,cij,ncj->nc", d, params["inverses"], d)
                      + params["logdets"]) + params["priors"]
        odds = logp[:, 1] - logp[:, 0]
        # NMSBoxes expects nonnegative scores. A shift preserves log-odds ranking.
        weights = (odds - odds.min() + 1.).tolist()
        boxes_xywh = np.column_stack((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]))
        keep = cv2.dnn.NMSBoxes(boxes_xywh.tolist(), weights, 0., .45, top_k=600)
        return np.column_stack((boxes[keep] / factors, odds[keep]))[:MAX_DETECTIONS].tolist(), {}

    return detect


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    fit(parser.parse_args().workers)
