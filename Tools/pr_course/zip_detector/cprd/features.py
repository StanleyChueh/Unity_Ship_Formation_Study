"""HOG feature extraction for single patches and dense multi-scale sliding windows.

Design: HOG is computed ONCE per pyramid level on the whole (resized) image with
``feature_vector=False``; every window feature is then a slice of the block grid.
This is the classic Dalal-Triggs trick and gives exactly the same descriptor as
computing HOG on a cell-aligned crop (up to image-border effects), which is
verified in ``tests/test_features.py``.

Training patches are extracted with a one-cell margin so that their gradients at
the window border are computed from real image content, matching dense windows.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from skimage.feature import hog


@dataclass(frozen=True)
class HogParams:
    win_w: int = 96
    win_h: int = 48
    cell: int = 8
    block: int = 2
    orientations: int = 9
    block_norm: str = "L2-Hys"
    context_pad: float = 0.125

    @classmethod
    def from_cfg(cls, c):
        return cls(**{k: c[k] for k in cls.__dataclass_fields__ if k in c})

    @property
    def blocks_per_win(self):
        return (self.win_h // self.cell - self.block + 1, self.win_w // self.cell - self.block + 1)

    @property
    def dim(self):
        by, bx = self.blocks_per_win
        return by * bx * self.block * self.block * self.orientations

    @property
    def obj_w(self):  # object width inside window (pixels at level)
        return self.win_w * (1 - 2 * self.context_pad)

    @property
    def obj_h(self):
        return self.win_h * (1 - 2 * self.context_pad)


def to_gray(img):
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img.astype(np.float32) / 255.0


def hog_blocks(gray, p: HogParams):
    """Dense HOG block grid of shape (n_blocks_y, n_blocks_x, block, block, orientations)."""
    return hog(gray, orientations=p.orientations, pixels_per_cell=(p.cell, p.cell),
               cells_per_block=(p.block, p.block), block_norm=p.block_norm,
               feature_vector=False).astype(np.float32)


def hog_vector(gray_patch, p: HogParams):
    """Plain HOG vector of a patch exactly of size (win_h, win_w)."""
    assert gray_patch.shape == (p.win_h, p.win_w), gray_patch.shape
    return hog_blocks(gray_patch, p).ravel()


def object_box_to_region(box, p: HogParams, margin_cells=1):
    """GT object box -> image region that maps onto window (+margin) after warping."""
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    rw, rh = bw / (1 - 2 * p.context_pad), bh / (1 - 2 * p.context_pad)  # window size in orig px
    mx, my = rw * margin_cells * p.cell / p.win_w, rh * margin_cells * p.cell / p.win_h
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    return np.array([cx - rw / 2 - mx, cy - rh / 2 - my, cx + rw / 2 + mx, cy + rh / 2 + my])


def crop_warp(gray, region, out_w, out_h):
    """Crop a (possibly out-of-image) float region and resize to (out_h, out_w), reflect padding."""
    H, W = gray.shape
    x1, y1, x2, y2 = region
    sx, sy = out_w / (x2 - x1), out_h / (y2 - y1)
    # affine map: out = s * (in - origin)
    M = np.array([[sx, 0, -x1 * sx], [0, sy, -y1 * sy]], dtype=np.float64)
    interp = cv2.INTER_AREA if (sx < 1 and sy < 1) else cv2.INTER_LINEAR
    if interp == cv2.INTER_AREA:  # warpAffine does not support INTER_AREA: crop then resize
        ix1, iy1 = int(np.floor(x1)), int(np.floor(y1))
        ix2, iy2 = int(np.ceil(x2)), int(np.ceil(y2))
        pad = max(0, -ix1, -iy1, ix2 - W, iy2 - H)
        g = cv2.copyMakeBorder(gray, pad, pad, pad, pad, cv2.BORDER_REFLECT) if pad else gray
        crop = g[iy1 + pad:iy2 + pad, ix1 + pad:ix2 + pad]
        # sub-pixel offset is < 1 original pixel, negligible after downscaling
        return cv2.resize(crop, (out_w, out_h), interpolation=cv2.INTER_AREA)
    return cv2.warpAffine(gray, M, (out_w, out_h), flags=interp, borderMode=cv2.BORDER_REFLECT)


def patch_feature(gray, box, p: HogParams, flip=False):
    """HOG feature of a GT-like object box (window = box + context, + 1 cell margin)."""
    region = object_box_to_region(box, p, margin_cells=1)
    patch = crop_warp(gray, region, p.win_w + 2 * p.cell, p.win_h + 2 * p.cell)
    if flip:
        patch = patch[:, ::-1].copy()
    blocks = hog_blocks(patch, p)
    by, bx = p.blocks_per_win
    return blocks[1:1 + by, 1:1 + bx].ravel()


# ----------------------------------------------------------------------------- pyramid
@dataclass(frozen=True)
class Level:
    sx: float
    sy: float
    obj_w: float   # object width in original pixels that this level targets
    aspect: float


def make_levels(img_w, img_h, p: HogParams, obj_w_min, obj_w_max, step, aspects):
    """Anisotropic image pyramid. For target object width w and aspect a=w/h, the image is
    resized by (sx, sy) so the object fills the central (1-2*pad) part of the HOG window."""
    widths = []
    w = obj_w_min
    while w <= obj_w_max * 1.0001:
        widths.append(w)
        w *= step
    levels = []
    for w in widths:
        for a in aspects:
            sx = p.obj_w / w
            sy = p.obj_h / (w / a)
            if img_w * sx >= p.win_w and img_h * sy >= p.win_h:
                levels.append(Level(sx, sy, w, a))
    return levels


def level_windows(gray, level: Level, p: HogParams):
    """All stride-1-cell windows of one level.

    Returns feats (N, D) float32, rows (N,), cols (N,) in cell units, and object boxes (N, 4)
    in ORIGINAL image coordinates."""
    H, W = gray.shape
    lw, lh = max(p.win_w, int(round(W * level.sx))), max(p.win_h, int(round(H * level.sy)))
    interp = cv2.INTER_AREA if (level.sx < 1 and level.sy < 1) else cv2.INTER_LINEAR
    img = cv2.resize(gray, (lw, lh), interpolation=interp)
    sx, sy = lw / W, lh / H   # actual scale after rounding
    blocks = hog_blocks(img, p)
    by, bx = p.blocks_per_win
    if blocks.shape[0] < by or blocks.shape[1] < bx:
        return np.zeros((0, p.dim), np.float32), np.zeros(0, int), np.zeros(0, int), np.zeros((0, 4))
    v = sliding_window_view(blocks, (by, bx), axis=(0, 1))  # (ny, nx, b, b, o, by, bx)
    ny, nx = v.shape[:2]
    # reorder to (ny, nx, by, bx, b, b, o) so ravel order equals hog(feature_vector=True)
    feats = np.ascontiguousarray(v.transpose(0, 1, 5, 6, 2, 3, 4)).reshape(ny * nx, -1)
    rr, cc = np.meshgrid(np.arange(ny), np.arange(nx), indexing="ij")
    rows, cols = rr.ravel(), cc.ravel()
    pad_x, pad_y = p.context_pad * p.win_w, p.context_pad * p.win_h
    x1 = (cols * p.cell + pad_x) / sx
    y1 = (rows * p.cell + pad_y) / sy
    x2 = (cols * p.cell + p.win_w - pad_x) / sx
    y2 = (rows * p.cell + p.win_h - pad_y) / sy
    return feats, rows, cols, np.stack([x1, y1, x2, y2], 1)
