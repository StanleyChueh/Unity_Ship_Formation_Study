"""Bounding-box utilities. Internal representation: float xyxy in original-image pixels."""
from __future__ import annotations

import numpy as np


def yolo_to_xyxy(cx, cy, w, h, img_w, img_h):
    """Normalised YOLO (cx, cy, w, h) -> absolute pixel (x1, y1, x2, y2)."""
    cx, cy, w, h = (np.asarray(v, dtype=np.float64) for v in (cx, cy, w, h))
    x1 = (cx - w / 2.0) * img_w
    y1 = (cy - h / 2.0) * img_h
    x2 = (cx + w / 2.0) * img_w
    y2 = (cy + h / 2.0) * img_h
    return np.stack([x1, y1, x2, y2], axis=-1)


def xyxy_to_yolo(boxes, img_w, img_h):
    """Absolute pixel (x1, y1, x2, y2) -> normalised YOLO (cx, cy, w, h)."""
    b = np.asarray(boxes, dtype=np.float64).reshape(-1, 4)
    cx = (b[:, 0] + b[:, 2]) / 2.0 / img_w
    cy = (b[:, 1] + b[:, 3]) / 2.0 / img_h
    w = (b[:, 2] - b[:, 0]) / img_w
    h = (b[:, 3] - b[:, 1]) / img_h
    return np.stack([cx, cy, w, h], axis=-1)


def clip_boxes(boxes, img_w, img_h):
    b = np.asarray(boxes, dtype=np.float64).copy().reshape(-1, 4)
    b[:, [0, 2]] = b[:, [0, 2]].clip(0, img_w)
    b[:, [1, 3]] = b[:, [1, 3]].clip(0, img_h)
    return b


def box_area(boxes):
    b = np.asarray(boxes, dtype=np.float64).reshape(-1, 4)
    return np.clip(b[:, 2] - b[:, 0], 0, None) * np.clip(b[:, 3] - b[:, 1], 0, None)


def iou_matrix(a, b):
    """Pairwise IoU between boxes a (N,4) and b (M,4) -> (N,M)."""
    a = np.asarray(a, dtype=np.float64).reshape(-1, 4)
    b = np.asarray(b, dtype=np.float64).reshape(-1, 4)
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    ix1 = np.maximum(a[:, None, 0], b[None, :, 0])
    iy1 = np.maximum(a[:, None, 1], b[None, :, 1])
    ix2 = np.minimum(a[:, None, 2], b[None, :, 2])
    iy2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
    union = box_area(a)[:, None] + box_area(b)[None, :] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-12), 0.0)


def nms(boxes, scores, iou_thr=0.5, max_det=None):
    """Greedy non-maximum suppression. Returns kept indices sorted by descending score."""
    boxes = np.asarray(boxes, dtype=np.float64).reshape(-1, 4)
    scores = np.asarray(scores, dtype=np.float64).reshape(-1)
    order = np.argsort(-scores, kind="stable")
    areas = box_area(boxes)
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        if max_det is not None and len(keep) >= max_det:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / np.maximum(areas[i] + areas[rest] - inter, 1e-12)
        order = rest[iou <= iou_thr]
    return np.asarray(keep, dtype=np.int64)
