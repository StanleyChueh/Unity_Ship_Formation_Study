"""Unified detection and classification metrics (one implementation for every detector).

Detection AP follows the COCO protocol: detections are ranked by confidence over the whole
test set, greedily matched (highest-IoU unmatched GT, IoU >= t), and AP is the
101-point interpolated area under the precision envelope. mAP@0.5:0.95 averages
AP over t in {0.50, 0.55, ..., 0.95}. Single class (drone).
"""
from __future__ import annotations

import numpy as np
from sklearn.metrics import (accuracy_score, average_precision_score, confusion_matrix, f1_score,
                             precision_recall_curve, precision_score, recall_score, roc_auc_score, roc_curve)

from .boxes import box_area, iou_matrix


def match_image(pred_boxes, pred_scores, gt_boxes, iou_thr, gt_ignore=None, pred_ignore_fn=None):
    """Greedy COCO matching for one image.

    Returns per-prediction arrays (sorted by score desc): tp (bool), ignored (bool), matched IoU.
    """
    order = np.argsort(-np.asarray(pred_scores), kind="stable")
    pb = np.asarray(pred_boxes).reshape(-1, 4)[order]
    n_gt = len(gt_boxes)
    gt_ignore = np.zeros(n_gt, bool) if gt_ignore is None else np.asarray(gt_ignore, bool)
    ious = iou_matrix(pb, gt_boxes)
    gt_used = np.zeros(n_gt, bool)
    tp = np.zeros(len(pb), bool)
    ign = np.zeros(len(pb), bool)
    miou = np.zeros(len(pb))
    # COCO: try non-ignored GT first, then ignored GT
    gt_rank = np.argsort(gt_ignore, kind="stable")
    for i in range(len(pb)):
        best, best_j = iou_thr - 1e-12, -1
        for j in gt_rank:
            if gt_used[j]:
                continue
            if best_j >= 0 and not gt_ignore[best_j] and gt_ignore[j]:
                break
            if ious[i, j] >= best:
                best, best_j = ious[i, j], j
        if best_j >= 0:
            gt_used[best_j] = True
            if gt_ignore[best_j]:
                ign[i] = True
            else:
                tp[i], miou[i] = True, ious[i, best_j]
        elif pred_ignore_fn is not None and pred_ignore_fn(pb[i]):
            ign[i] = True
    inv = np.empty_like(order)
    inv[order] = np.arange(len(order))
    return tp[inv], ign[inv], miou[inv]


def ap_from_ranked(tp, scores, n_gt):
    """101-point interpolated AP (COCO). Returns ap, precision, recall arrays (ranked)."""
    if n_gt == 0:
        return float("nan"), np.array([]), np.array([])
    order = np.argsort(-scores, kind="stable")
    tp = tp[order].astype(float)
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec = ctp / n_gt
    prec = ctp / np.maximum(ctp + cfp, 1e-12)
    env = np.maximum.accumulate(prec[::-1])[::-1] if len(prec) else prec
    rs = np.linspace(0, 1, 101)
    idx = np.searchsorted(rec, rs, side="left")
    q = np.array([env[i] if i < len(env) else 0.0 for i in idx])
    return float(q.mean()), prec, rec


def evaluate_detections(preds, gts, iou_thrs=(0.5,), area_rng=None, op_threshold=None):
    """preds: {stem: (boxes (N,4), scores (N,))}, gts: {stem: boxes (M,4)}.

    area_rng: (lo, hi) on sqrt(area) — COCO-style: GT outside range ignored, unmatched
    predictions outside range ignored.
    """
    stems = sorted(gts)
    out = {}
    for t in iou_thrs:
        all_tp, all_sc, all_iou, n_gt = [], [], [], 0
        for s in stems:
            g = np.asarray(gts[s]).reshape(-1, 4)
            pb, ps = preds.get(s, (np.zeros((0, 4)), np.zeros(0)))
            pb, ps = np.asarray(pb).reshape(-1, 4), np.asarray(ps).reshape(-1)
            if area_rng is not None:
                sg = np.sqrt(box_area(g))
                g_ign = (sg < area_rng[0]) | (sg >= area_rng[1])
                fn = lambda b: not (area_rng[0] <= np.sqrt(box_area(b[None])[0]) < area_rng[1])
            else:
                g_ign, fn = None, None
            tp, ign, miou = match_image(pb, ps, g, t, g_ign, fn)
            keep = ~ign
            all_tp.append(tp[keep]); all_sc.append(ps[keep]); all_iou.append(miou[keep])
            n_gt += int(len(g) - (g_ign.sum() if g_ign is not None else 0))
        tp = np.concatenate(all_tp) if all_tp else np.zeros(0, bool)
        sc = np.concatenate(all_sc) if all_sc else np.zeros(0)
        ap, prec, rec = ap_from_ranked(tp, sc, n_gt)
        o = {"ap": ap, "n_gt": n_gt, "n_pred": len(sc)}
        if abs(t - 0.5) < 1e-9:
            order = np.argsort(-sc, kind="stable")
            o["pr_curve"] = (prec, rec, sc[order])
            iou_all = np.concatenate(all_iou) if all_iou else np.zeros(0)
            if op_threshold is not None:
                m = sc >= op_threshold
                ntp, nfp = int(tp[m].sum()), int((~tp[m]).sum())
                P = ntp / max(ntp + nfp, 1)
                R = ntp / max(n_gt, 1)
                o.update(op_threshold=float(op_threshold), tp=ntp, fp=nfp, fn=n_gt - ntp, precision=P, recall=R,
                         f1=2 * P * R / max(P + R, 1e-12), fp_per_image=nfp / len(stems),
                         mean_iou=float(iou_all[m & tp].mean()) if (m & tp).any() else float("nan"))
        out[t] = o
    res = {"ap50": out[0.5]["ap"] if 0.5 in out else float("nan"),
           "map50_95": float(np.nanmean([out[t]["ap"] for t in iou_thrs])) if len(iou_thrs) > 1 else float("nan"),
           "per_iou": {t: out[t]["ap"] for t in iou_thrs}}
    res.update({k: v for k, v in out.get(0.5, {}).items() if k != "ap"})
    return res


def best_f1_threshold(preds, gts, iou_thr=0.5):
    """Confidence threshold that maximises F1 at IoU 0.5 (used on VALIDATION only)."""
    r = evaluate_detections(preds, gts, (iou_thr,))
    prec, rec, sc = r["pr_curve"]
    if len(sc) == 0:
        return float("inf"), 0.0
    f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-12)
    i = int(np.argmax(f1))
    return float(sc[i]), float(f1[i])


def classification_metrics(y, s, thr):
    pred = (s >= thr).astype(int)
    fpr, tpr, _ = roc_curve(y, s)
    p, r, _ = precision_recall_curve(y, s)
    return {
        "accuracy": accuracy_score(y, pred), "precision": precision_score(y, pred, zero_division=0),
        "recall": recall_score(y, pred), "f1": f1_score(y, pred), "roc_auc": roc_auc_score(y, s),
        "average_precision": average_precision_score(y, s), "threshold": thr,
        "confusion": confusion_matrix(y, pred, labels=[0, 1]), "roc": (fpr, tpr), "pr": (p, r),
        "n_pos": int((y == 1).sum()), "n_neg": int((y == 0).sum()),
    }


def best_f1_cls_threshold(y, s):
    p, r, t = precision_recall_curve(y, s)
    f1 = 2 * p[:-1] * r[:-1] / np.maximum(p[:-1] + r[:-1], 1e-12)
    return float(t[int(np.argmax(f1))])
