import numpy as np
import pytest
import scipy.linalg

from cprd.boxes import iou_matrix, nms, xyxy_to_yolo, yolo_to_xyxy
from cprd.data import _split_video_frames
from cprd.detector import window_mask
from cprd.features import HogParams, Level, hog_blocks, hog_vector, level_windows, make_levels, patch_feature
from cprd.metrics import ap_from_ranked, evaluate_detections
from cprd.models import FisherLD, GaussianBayes, Pipeline

RNG = np.random.default_rng(0)


# ---------------------------------------------------------------- coordinates
def test_yolo_xyxy_roundtrip():
    b = yolo_to_xyxy(0.5, 0.25, 0.2, 0.1, 1920, 1080)
    np.testing.assert_allclose(b, [768, 216, 1152, 324])
    np.testing.assert_allclose(xyxy_to_yolo(b, 1920, 1080)[0], [0.5, 0.25, 0.2, 0.1])
    boxes = RNG.uniform(0, 1, (50, 4))
    back = yolo_to_xyxy(*boxes.T, 640, 480)
    np.testing.assert_allclose(xyxy_to_yolo(back, 640, 480), boxes, atol=1e-12)


def test_iou_known_values():
    a = np.array([[0, 0, 10, 10]])
    b = np.array([[0, 0, 10, 10], [5, 0, 15, 10], [20, 20, 30, 30]])
    np.testing.assert_allclose(iou_matrix(a, b)[0], [1.0, 50 / 150, 0.0])


# ---------------------------------------------------------------- NMS
def test_nms_basic():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60], [0, 0, 10, 9]])
    scores = np.array([0.9, 0.8, 0.7, 0.95])
    keep = nms(boxes, scores, 0.5)
    assert list(keep) == [3, 2]
    assert list(nms(boxes, scores, 0.99)) == [3, 0, 1, 2]
    assert list(nms(boxes, scores, 0.5, max_det=1)) == [3]


def test_nms_matches_torchvision():
    tv = pytest.importorskip("torchvision")
    import torch
    xy = RNG.uniform(0, 100, (300, 2)); wh = RNG.uniform(5, 40, (300, 2))
    boxes = np.concatenate([xy, xy + wh], 1); scores = RNG.uniform(0, 1, 300)
    ref = tv.ops.nms(torch.tensor(boxes), torch.tensor(scores), 0.4).numpy()
    np.testing.assert_array_equal(nms(boxes, scores, 0.4), ref)


# ---------------------------------------------------------------- features
def test_hog_dimension():
    p = HogParams(96, 48, 8, 2, 9)
    assert p.blocks_per_win == (5, 11)
    assert p.dim == 5 * 11 * 2 * 2 * 9 == 1980
    v = hog_vector(RNG.uniform(0, 1, (48, 96)).astype(np.float32), p)
    assert v.shape == (1980,)


def test_dense_window_equals_crop_hog():
    """A dense window = HOG of the cell-aligned crop with 1-cell margin (patch_feature logic)."""
    p = HogParams(96, 48, 8, 2, 9, context_pad=0.125)
    img = RNG.uniform(0, 1, (160, 240)).astype(np.float32)
    F, rows, cols, B = level_windows(img, Level(1.0, 1.0, 72, 2), p)
    by, bx = p.blocks_per_win
    blocks = hog_blocks(img, p)
    assert F.shape == ((blocks.shape[0] - by + 1) * (blocks.shape[1] - bx + 1), p.dim)
    for k in [0, 7, len(F) // 2, len(F) - 1]:
        r, c = rows[k], cols[k]
        np.testing.assert_allclose(F[k], blocks[r:r + by, c:c + bx].ravel(), rtol=1e-6)
    # interior window: compare against HOG computed on a crop with a 1-cell margin
    k = np.flatnonzero((rows == 3) & (cols == 4))[0]
    y0, x0 = 3 * p.cell - p.cell, 4 * p.cell - p.cell
    crop = img[y0:y0 + p.win_h + 2 * p.cell, x0:x0 + p.win_w + 2 * p.cell]
    np.testing.assert_allclose(F[k], hog_blocks(crop, p)[1:1 + by, 1:1 + bx].ravel(), rtol=1e-5, atol=1e-6)
    # its object box (window minus context) maps back to the right place at scale 1
    np.testing.assert_allclose(B[k], [4 * 8 + 12, 3 * 8 + 6, 4 * 8 + 96 - 12, 3 * 8 + 48 - 6])


def test_patch_feature_matches_dense_window():
    """patch_feature on a window's object box reproduces the dense feature at scale 1."""
    p = HogParams(96, 48, 8, 2, 9, context_pad=0.125)
    img = RNG.uniform(0, 1, (200, 300)).astype(np.float32)
    F, rows, cols, B = level_windows(img, Level(1.0, 1.0, 72, 2), p)
    k = np.flatnonzero((rows == 5) & (cols == 6))[0]
    np.testing.assert_allclose(patch_feature(img, B[k], p), F[k], rtol=1e-4, atol=1e-5)


def test_level_boxes_original_coords():
    p = HogParams()
    img = np.zeros((1080, 1920), np.float32)
    lev = make_levels(1920, 1080, p, 300, 300, 1.2, [2.0])[0]
    F, r, c, B = level_windows(img, lev, p)
    w, h = B[:, 2] - B[:, 0], B[:, 3] - B[:, 1]
    np.testing.assert_allclose(w, 300, rtol=0.01)      # targets 300-px wide objects
    np.testing.assert_allclose(w / h, 2.0, rtol=0.01)  # aspect 2
    assert B[:, 0].min() >= 0 and B[:, 2].max() <= 1920 and B[:, 3].max() <= 1080


def test_sliding_window_subsampling_is_subset():
    rows, cols = np.meshgrid(np.arange(6), np.arange(5), indexing="ij")
    lev = np.array([0, 1] * 15)
    m = window_mask(rows.ravel(), cols.ravel(), lev, 2, 1)
    assert m.sum() == 3 * 3
    m2 = window_mask(rows.ravel(), cols.ravel(), lev, 1, 2)
    assert m2.sum() == 15


# ---------------------------------------------------------------- FLD / Bayes
def _two_gaussians(n=400, d=6):
    A = RNG.normal(size=(d, d)); S = A @ A.T + np.eye(d)
    X0 = RNG.multivariate_normal(np.zeros(d), S, n)
    X1 = RNG.multivariate_normal(np.r_[2, -1, np.zeros(d - 2)], S, n)
    return np.vstack([X0, X1]), np.r_[np.zeros(n), np.ones(n)].astype(int)


def test_fld_matches_generalized_eigenvector_and_maximises_J():
    X, y = _two_gaussians()
    f = FisherLD(reg=0.0).fit(X, y)
    m = f.m1_ - f.m0_
    Sb = np.outer(m, m)
    evals, evecs = scipy.linalg.eigh(Sb, f.Sw_)
    w_eig = evecs[:, -1] / np.linalg.norm(evecs[:, -1])
    assert abs(abs(w_eig @ f.w_) - 1) < 1e-6
    J = f.fisher_criterion()
    np.testing.assert_allclose(J, evals[-1], rtol=1e-6)
    for _ in range(200):
        assert f.fisher_criterion(RNG.normal(size=X.shape[1])) <= J + 1e-9
    assert (f.transform(X[y == 1]).mean() > f.transform(X[y == 0]).mean())


def test_fld_regularised_singular():
    X = RNG.normal(size=(20, 50)); y = np.r_[np.zeros(10), np.ones(10)].astype(int)
    f = FisherLD(reg=1e-2).fit(X, y)  # S_W singular (n < d) -> must still work
    assert np.isfinite(f.w_).all()


def test_gaussian_bayes_matches_sklearn_lda_qda():
    from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA, QuadraticDiscriminantAnalysis as QDA
    X, y = _two_gaussians()
    gb = GaussianBayes("shared", 0.0).fit(X, y)
    lda = LDA(solver="lsqr").fit(X, y)
    # sklearn LDA uses the MLE pooled covariance (divide by n), ours the unbiased one (n - 2):
    # the linear log-posterior ratio therefore differs exactly by the factor (n - 2) / n.
    # (equal class priors here, so the prior term is 0)
    n = len(y)
    np.testing.assert_allclose(gb.decision_function(X), lda.decision_function(X) * (n - 2) / n, rtol=1e-6, atol=1e-6)
    # class-specific covariance: compare with explicit Bayes rule using scipy densities
    from scipy.stats import multivariate_normal as mvn
    gq = GaussianBayes("class", 0.0).fit(X, y)
    ref = sum((1 if k else -1) * (mvn(X[y == k].mean(0), np.cov(X[y == k].T)).logpdf(X) + np.log((y == k).mean()))
              for k in (0, 1))
    np.testing.assert_allclose(gq.decision_function(X), ref, rtol=1e-8, atol=1e-8)
    # and agrees with sklearn QDA up to its covariance normalisation (rank correlation 1)
    assert np.corrcoef(gq.decision_function(X), QDA().fit(X, y).decision_function(X))[0, 1] > 0.9999


@pytest.mark.parametrize("proj,clf,params", [
    ("none", "svm", {"C": 0.1}), ("pca", "svm", {"pca_dim": 4, "C": 0.1}), ("fld", "svm", {"fld_reg": 1e-3, "C": 0.1}),
    ("pca", "bayes", {"pca_dim": 4, "cov": "class", "shrinkage": 0.01}), ("fld", "bayes", {"fld_reg": 1e-3, "cov": "shared", "shrinkage": 0.01}),
    ("pca", "knn", {"pca_dim": 4, "k": 5}), ("fld", "knn", {"fld_reg": 1e-3, "k": 15})])
def test_pipeline_fast_score_equals_reference(proj, clf, params):
    X, y = _two_gaussians(d=10)
    scale, shift = RNG.uniform(0.5, 3, X.shape[1]), 5
    X = X * scale + shift
    pipe = Pipeline("t", proj, clf, params).fit(X, y)
    # query with held-out points: a query identical to a training point gives distance 0 (infinite
    # k-NN weight) in float64 but a tiny non-zero distance in the float32 fast path
    Xq, _ = _two_gaussians(n=200, d=10)
    Xq = Xq * scale + shift
    np.testing.assert_allclose(pipe.score(Xq), pipe.score_reference(Xq), rtol=1e-3, atol=1e-3)


# ---------------------------------------------------------------- splits & metrics
def test_temporal_split_guard_band():
    frames = list(range(0, 300))
    out, assign = _split_video_frames(frames, 50, 10, 0.2, 0.2, np.random.default_rng(0))
    kept = {f: s for f, s in out.items() if not s.startswith("excluded")}
    for f, s in kept.items():
        for g, t in kept.items():
            if s != t:
                assert abs(f - g) > 10
    assert {"train", "val", "test"} <= set(kept.values())


def test_ap_perfect_and_half():
    gts = {"a": np.array([[0, 0, 10, 10]]), "b": np.array([[0, 0, 10, 10]])}
    preds = {"a": (np.array([[0, 0, 10, 10]]), np.array([0.9])), "b": (np.array([[0, 0, 10, 10]]), np.array([0.8]))}
    assert evaluate_detections(preds, gts)["ap50"] == pytest.approx(1.0)
    preds["b"] = (np.array([[50, 50, 60, 60]]), np.array([0.8]))
    r = evaluate_detections(preds, gts, op_threshold=0.5)
    assert r["ap50"] == pytest.approx(51 / 101)  # recall 0..0.5 at precision 1
    assert r["tp"] == 1 and r["fp"] == 1 and r["fn"] == 1 and r["fp_per_image"] == 0.5


def test_ap_duplicate_detection_is_fp():
    gts = {"a": np.array([[0, 0, 10, 10]])}
    preds = {"a": (np.array([[0, 0, 10, 10], [0, 0, 10, 10]]), np.array([0.9, 0.8]))}
    r = evaluate_detections(preds, gts, op_threshold=0.0)
    assert r["tp"] == 1 and r["fp"] == 1 and r["ap50"] == pytest.approx(1.0)


def test_knn_posterior_estimate():
    from cprd.models import KNNScorer
    Y = np.array([[0.0], [0.1], [0.2], [5.0], [5.1], [5.2]])
    y = np.array([0, 0, 0, 1, 1, 1])
    knn = KNNScorer(k=3).fit(Y, y)
    s = knn.decision_function(np.array([[0.05], [5.05], [2.6]]))
    assert s[0] == pytest.approx(0.0) and s[1] == pytest.approx(1.0)
    assert 0.0 < s[2] < 1.0                      # between the clusters -> mixed neighbourhood
    s_far = KNNScorer(k=6).fit(Y, y).decision_function(np.array([[2.0], [3.2]]))
    assert s_far[0] < 0.5 < s_far[1]             # distance weighting favours the nearer class
