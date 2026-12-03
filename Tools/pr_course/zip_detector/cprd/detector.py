"""Full-image sliding-window detector and training-sample extraction.

Pipeline:  full image -> anisotropic multi-scale pyramid -> dense HOG per level ->
window features (block-grid slices) -> pipeline score (PCA/FLD + SVM/Bayes) ->
candidate boxes in original coordinates -> NMS -> detections.
"""
from __future__ import annotations

import time
import zlib

import cv2
import numpy as np

from .boxes import iou_matrix, nms
from .features import HogParams, Level, level_windows, make_levels, patch_feature, to_gray


def levels_for(det_cfg, p: HogParams, w, h):
    return make_levels(w, h, p, det_cfg["obj_w_min"], det_cfg["obj_w_max"], det_cfg["scale_step"], det_cfg["aspects"])


def window_mask(rows, cols, level_idx, stride, level_sub):
    """Which stride-1 windows survive a coarser stride / level subsampling (exact subset)."""
    return (rows % stride == 0) & (cols % stride == 0) & (level_idx % level_sub == 0)


def dense_candidates(gray, levels, p, pipelines, topk):
    """Score every stride-1 window at every level with every pipeline.

    Returns {name: dict(boxes, scores, rows, cols, level)} with the top-k windows per pipeline,
    plus timing info. Feature extraction is shared across pipelines; its time is reported
    separately from per-pipeline scoring time."""
    t_feat, t_score = 0.0, {n: 0.0 for n in pipelines}
    acc = {n: [] for n in pipelines}
    for li, lev in enumerate(levels):
        t0 = time.perf_counter()
        F, r, c, B = level_windows(gray, lev, p)
        t_feat += time.perf_counter() - t0
        if len(F) == 0:
            continue
        for n, pipe in pipelines.items():
            t0 = time.perf_counter()
            s = pipe.score(F)
            k = min(topk, len(s))
            idx = np.argpartition(-s, k - 1)[:k] if k < len(s) else np.arange(len(s))
            t_score[n] += time.perf_counter() - t0
            acc[n].append((B[idx], s[idx], r[idx], c[idx], np.full(len(idx), li)))
    out = {}
    for n, parts in acc.items():
        B = np.concatenate([a[0] for a in parts]); S = np.concatenate([a[1] for a in parts])
        R = np.concatenate([a[2] for a in parts]); C = np.concatenate([a[3] for a in parts])
        L = np.concatenate([a[4] for a in parts])
        k = min(topk, len(S))
        idx = np.argpartition(-S, k - 1)[:k] if k < len(S) else np.arange(len(S))
        out[n] = dict(boxes=B[idx].astype(np.float32), scores=S[idx].astype(np.float32),
                      rows=R[idx].astype(np.int16), cols=C[idx].astype(np.int16), level=L[idx].astype(np.int16))
    return out, {"t_feat": t_feat, "t_score": t_score}


def postprocess(cand, stride, level_sub, nms_iou, max_det):
    m = window_mask(cand["rows"], cand["cols"], cand["level"], stride, level_sub)
    b, s = cand["boxes"][m], cand["scores"][m]
    keep = nms(b, s, nms_iou, max_det)
    return b[keep], s[keep]


def detect(img_bgr, pipe, p, det_cfg, stride, level_sub, nms_iou, max_det):
    """Standalone single-pipeline detector (used for honest per-method latency timing).
    Only the levels / positions selected by (stride, level_sub) are computed."""
    t0 = time.perf_counter()
    gray = to_gray(img_bgr)
    H, W = gray.shape
    levels = levels_for(det_cfg, p, W, H)
    boxes, scores = [], []
    for li, lev in enumerate(levels):
        if li % level_sub:
            continue
        F, r, c, B = level_windows(gray, lev, p)
        if len(F) == 0:
            continue
        m = (r % stride == 0) & (c % stride == 0)
        boxes.append(B[m]); scores.append(pipe.score(F[m]))
    t1 = time.perf_counter()
    B, S = np.concatenate(boxes), np.concatenate(scores)
    k = min(det_cfg["pre_nms_topk"], len(S))
    idx = np.argpartition(-S, k - 1)[:k]
    keep = nms(B[idx], S[idx], nms_iou, max_det)
    t2 = time.perf_counter()
    return B[idx][keep], S[idx][keep], {"t_features_and_scoring": t1 - t0, "t_nms": t2 - t1}


# ----------------------------------------------------------------------------- training samples
def jitter_box(box, rng, min_iou, w, h):
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    for _ in range(100):
        s = np.exp(rng.uniform(-0.15, 0.15)); a = np.exp(rng.uniform(-0.15, 0.15))
        nw, nh = bw * s * a, bh * s / a
        cx = (x1 + x2) / 2 + rng.uniform(-0.12, 0.12) * bw
        cy = (y1 + y2) / 2 + rng.uniform(-0.12, 0.12) * bh
        nb = np.array([cx - nw / 2, cy - nh / 2, cx + nw / 2, cy + nh / 2])
        if iou_matrix(nb[None], np.asarray(box)[None])[0, 0] >= min_iou:
            return nb
    return np.asarray(box, float)


def extract_samples(rec_dict, p, det_cfg, scfg, seed, mode, miner=None):
    """Worker: extract training/eval samples from one image.

    mode='train': GT patches (+flip, +jitter) as positives, dense windows with IoU>=pos_iou
                  (cap 10) as positives, random dense windows with IoU<neg_max_iou as negatives,
                  and (if a miner pipeline is given) hard negatives = top-scoring dense windows
                  with IoU<neg_max_iou after NMS.
    mode='eval':  GT patches as positives and random dense negatives (classification val/test).
    """
    rng = np.random.default_rng([seed, rec_dict["frame"], zlib.crc32(rec_dict["video"].encode())])
    img = cv2.imread(rec_dict["image_path"])
    gray = to_gray(img)
    H, W = gray.shape
    gts = rec_dict["boxes"]
    pos, neg, hard = [], [], []
    for b in gts:
        pos.append(patch_feature(gray, b, p))
        if mode == "train":
            if scfg["hflip"]:
                pos.append(patch_feature(gray, b, p, flip=True))
            for _ in range(scfg["pos_jitter_per_box"]):
                pos.append(patch_feature(gray, jitter_box(b, rng, scfg["pos_iou"], W, H), p, flip=bool(rng.integers(2)) and scfg["hflip"]))
    allow_neg = rec_dict["neg_ok"] or mode == "eval"
    n_rand = scfg["neg_random_per_image"] if mode == "train" else scfg["test_neg_per_image"]
    levels = levels_for(det_cfg, p, W, H)
    dense_pos = []
    neg_pool_F, neg_pool_B, hard_F, hard_B, hard_S = [], [], [], [], []
    for lev in levels:
        F, r, c, B = level_windows(gray, lev, p)
        if len(F) == 0:
            continue
        iou = iou_matrix(B, gts).max(1) if len(gts) else np.zeros(len(B))
        if mode == "train":
            pi = np.flatnonzero(iou >= scfg["pos_iou"])
            if len(pi):
                dense_pos.append(F[pi])
        ni = np.flatnonzero(iou < scfg["neg_max_iou"])
        if allow_neg and len(ni):
            take = rng.choice(ni, min(len(ni), max(4, n_rand)), replace=False)
            neg_pool_F.append(F[take]); neg_pool_B.append(B[take])
            if miner is not None:
                s = miner.score(F[ni])
                k = min(200, len(s))
                top = np.argpartition(-s, k - 1)[:k]
                hard_F.append(F[ni[top]]); hard_B.append(B[ni[top]]); hard_S.append(s[top])
    if dense_pos:
        dp = np.concatenate(dense_pos)
        pos += list(dp[rng.choice(len(dp), min(10, len(dp)), replace=False)])
    if neg_pool_F:
        NF = np.concatenate(neg_pool_F)
        neg = list(NF[rng.choice(len(NF), min(n_rand, len(NF)), replace=False)])
    if hard_F:
        HF, HB, HS = np.concatenate(hard_F), np.concatenate(hard_B), np.concatenate(hard_S)
        keep = nms(HB, HS, 0.3, scfg["hard_neg_per_image"])
        hard = list(HF[keep])
    f32 = lambda L: np.asarray(L, np.float32).reshape(-1, p.dim)
    return {"stem": rec_dict["stem"], "pos": f32(pos), "neg": f32(neg), "hard": f32(hard)}
