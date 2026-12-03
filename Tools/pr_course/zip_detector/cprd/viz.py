"""Publication figures (Matplotlib). All figures are drawn from saved, measured outputs."""
from __future__ import annotations

import json
import logging
import pickle

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from skimage.feature import hog  # noqa: E402

from . import stages as S  # noqa: E402
from .boxes import iou_matrix  # noqa: E402
from .config import results_dir  # noqa: E402
from .detector import postprocess  # noqa: E402
from .features import HogParams, crop_warp, object_box_to_region, to_gray  # noqa: E402
from .models import METHODS  # noqa: E402

log = logging.getLogger("cprd")

# Fixed categorical order (validated reference palette); colour follows the entity, never its rank.
COLORS = {"YOLOv8n": "#2a78d6", "HOG+SVM": "#eb6834", "HOG+PCA+SVM": "#1baf7a", "HOG+FLD+SVM": "#eda100",
          "HOG+PCA+Bayes": "#e87ba4", "HOG+FLD+Bayes": "#008300",
          "HOG+PCA+KNN": "#6250d6", "HOG+FLD+KNN": "#e34948"}
DRONE, BG = "#2a78d6", "#eb6834"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
ORDER = ["YOLOv8n"] + list(METHODS)

plt.rcParams.update({
    "figure.dpi": 150, "savefig.dpi": 200, "savefig.bbox": "tight", "font.size": 9, "axes.titlesize": 10,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2, "text.color": INK,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "axes.axisbelow": True, "legend.frameon": False, "lines.linewidth": 2.0, "figure.facecolor": "white",
})


def short(m):
    return "YOLOv8n" if str(m).startswith("YOLOv8") else m


def _draw(ax, img, gt=None, preds=None, color="#2a78d6", title=None, scores=None):
    ax.imshow(img[..., ::-1])
    if gt is not None:
        for b in gt:
            ax.add_patch(plt.Rectangle((b[0], b[1]), b[2] - b[0], b[3] - b[1], fill=False, ec="#e34948", lw=2, ls="--"))
    if preds is not None:
        for i, b in enumerate(preds):
            ax.add_patch(plt.Rectangle((b[0], b[1]), b[2] - b[0], b[3] - b[1], fill=False, ec=color, lw=2))
            if scores is not None:
                ax.text(b[0], b[1] - 8, f"{scores[i]:.2f}", color="white", fontsize=6,
                        bbox=dict(fc=color, ec="none", pad=1))
    ax.set_xticks([]); ax.set_yticks([]); ax.grid(False)
    if title:
        ax.set_title(title, fontsize=8)


# ------------------------------------------------------------------------- 1. dataset
def fig_dataset(cfg, records, out):
    proto = next(iter(cfg["protocols"]))
    picks = []
    for split in ("train", "val", "test"):
        for vid in sorted({r.video for r in records}):
            rs = [r for r in records if r.split.get(proto) == split and r.video == vid]
            if rs:
                picks.append(rs[len(rs) // 2])
    fig, axes = plt.subplots(2, 3, figsize=(12, 4.6))
    for ax, r in zip(axes.ravel(), picks):
        _draw(ax, cv2.imread(r.image_path), gt=r.boxes, title=f"{r.stem} [{r.split[proto]}, label={r.label_status}]")
    for ax in axes.ravel()[len(picks):]:
        ax.axis("off")
    fig.suptitle("Dataset samples with (pseudo-)ground-truth boxes (red dashed)", fontsize=10)
    fig.savefig(out / "fig01_dataset_samples.png"); plt.close(fig)


# ------------------------------------------------------------------------- 2. HOG
def fig_hog(cfg, records, protocol, out):
    p = HogParams.from_cfg(cfg["hog"])
    rs = S.split_recs(cfg, records, protocol, "train")
    rng = np.random.default_rng(cfg["seed"])
    pick = [rs[i] for i in rng.choice(len(rs), 3, replace=False)]
    fig, axes = plt.subplots(4, 3, figsize=(9, 4.6))
    for j, r in enumerate(pick):
        g = to_gray(cv2.imread(r.image_path))
        H, W = g.shape
        pos = crop_warp(g, object_box_to_region(r.boxes[0], p, 0), p.win_w, p.win_h)
        # a background window of the same size as the drone box with minimal IoU (bounded search:
        # for very large boxes a non-overlapping window may not exist)
        bw, bh = (r.boxes[0, 2] - r.boxes[0, 0]), (r.boxes[0, 3] - r.boxes[0, 1])
        xs, ys = rng.uniform(0, W - bw, 500), rng.uniform(0, H - bh, 500)
        cands = np.stack([xs, ys, xs + bw, ys + bh], 1)
        nb = cands[int(np.argmin(iou_matrix(cands, r.boxes).max(1)))]
        neg = crop_warp(g, object_box_to_region(nb, p, 0), p.win_w, p.win_h)
        for i, (patch, lab) in enumerate(((pos, "drone"), (neg, "background"))):
            _, vis = hog(patch, orientations=p.orientations, pixels_per_cell=(p.cell, p.cell),
                         cells_per_block=(p.block, p.block), block_norm=p.block_norm, visualize=True)
            axes[2 * i, j].imshow(patch, cmap="gray"); axes[2 * i + 1, j].imshow(vis, cmap="magma")
            axes[2 * i, j].set_title(f"{lab} window ({p.win_w}x{p.win_h})", fontsize=8)
            axes[2 * i + 1, j].set_title(f"{lab} HOG", fontsize=8)
    for ax in axes.ravel():
        ax.set_xticks([]); ax.set_yticks([]); ax.grid(False)
    fig.suptitle(f"HOG: {p.orientations} orientations, {p.cell}px cells, {p.block}x{p.block} blocks -> {p.dim}-D", fontsize=10)
    fig.savefig(out / "fig02_hog_examples.png"); plt.close(fig)


# ------------------------------------------------------------------------- 3-5. PCA / FLD
def fig_projections(cfg, protocol, out):
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import StandardScaler
    fdir = S.pdir(cfg, protocol, "features")
    Xtr, ytr = S._load_xy(fdir, "train")
    Xte, yte = S._load_xy(fdir, "test")
    sc = StandardScaler().fit(Xtr)
    pca = PCA(svd_solver="covariance_eigh").fit(sc.transform(Xtr))
    cum = np.cumsum(pca.explained_variance_ratio_)
    fig, ax = plt.subplots(figsize=(5, 3.2))
    ax.plot(np.arange(1, len(cum) + 1), cum, color=DRONE)
    for k in cfg["classifiers"]["pca_dims"]:
        if k <= len(cum):
            ax.plot([k], [cum[k - 1]], "o", ms=5, color=DRONE, mec="white", mew=1)
            ax.annotate(f"{k}: {cum[k-1]:.2f}", (k, cum[k - 1]), xytext=(4, -10), textcoords="offset points", fontsize=7, color=INK2)
    for v in (0.9, 0.95):
        ax.axhline(v, color=INK2, lw=0.8, ls=":")
        ax.text(len(cum), v, f"{int(v*100)}% @ {int(np.searchsorted(cum, v)) + 1} PCs", ha="right", va="bottom", fontsize=7, color=INK2)
    ax.set_xscale("log"); ax.set_xlabel("number of principal components (log)"); ax.set_ylabel("cumulative explained variance")
    ax.set_title(f"PCA on standardised HOG ({Xtr.shape[1]}-D), training set only")
    fig.savefig(out / "fig03_pca_explained_variance.png"); plt.close(fig)
    pd.DataFrame({"k": np.arange(1, len(cum) + 1), "cumulative_explained_variance": cum}).to_csv(out / "pca_explained_variance.csv", index=False)

    pipes = S.load_pipelines(cfg, protocol)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharex=True, sharey=True)
    for ax, (X, y, nm) in zip(axes, ((Xtr, ytr, "train"), (Xte, yte, "test"))):
        Z = pca.transform(sc.transform(X))[:, :2]
        for lab, c, txt in ((0, BG, "background"), (1, DRONE, "drone")):
            ax.scatter(Z[y == lab, 0], Z[y == lab, 1], s=8, c=c, alpha=0.45, lw=0, label=f"{txt} (n={int((y == lab).sum())})")
        ax.set_title(f"{nm} samples projected on PC1/PC2 (fit on train)")
        ax.set_xlabel("PC1"); ax.set_ylabel("PC2"); ax.legend(loc="upper right", markerscale=2)
    fig.savefig(out / "fig04_pca_2d_scatter.png"); plt.close(fig)

    fld = pipes["HOG+FLD+SVM"]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    sep = {}
    for ax, (X, y, nm) in zip(axes, ((Xtr, ytr, "train"), (Xte, yte, "test"))):
        z = fld.project(X).ravel()
        bins = np.linspace(np.percentile(z, 0.5), np.percentile(z, 99.5), 60)
        for lab, c, txt in ((0, BG, "background"), (1, DRONE, "drone")):
            ax.hist(z[y == lab], bins=bins, density=True, color=c, alpha=0.55, label=txt)
        J = (z[y == 1].mean() - z[y == 0].mean()) ** 2 / (z[y == 1].var() + z[y == 0].var())
        sep[f"FLD_{nm}"] = J
        ax.set_title(f"FLD projection w^T z ({nm}); Fisher ratio = {J:.2f}")
        ax.set_xlabel("w^T z"); ax.set_ylabel("density"); ax.legend()
    fig.savefig(out / "fig05_fld_distribution.png"); plt.close(fig)
    # separability comparison: Fisher ratio of the best single PCA direction vs FLD
    for X, y, nm in ((Xtr, ytr, "train"), (Xte, yte, "test")):
        Z = pca.transform(sc.transform(X))[:, :256]
        r = (Z[y == 1].mean(0) - Z[y == 0].mean(0)) ** 2 / (Z[y == 1].var(0) + Z[y == 0].var(0))
        sep[f"PC1_{nm}"] = float(r[0]); sep[f"best_single_PC_{nm}"] = float(r.max()); sep[f"best_PC_index_{nm}"] = int(r.argmax()) + 1
    (out / "separability.json").write_text(json.dumps({k: float(v) for k, v in sep.items()}, indent=1))


# ------------------------------------------------------------------------- 6. confusion matrices + ROC
def fig_classification(cfg, protocol, out):
    with open(S.pdir(cfg, protocol) / "classification_curves.pkl", "rb") as f:
        cur = pickle.load(f)
    ms = list(METHODS)
    fig, axes = plt.subplots(1, len(ms), figsize=(2.4 * len(ms), 2.6))
    for ax, m in zip(axes, ms):
        cm = cur[(m, "test")]["confusion"]
        ax.imshow(cm, cmap="Blues", vmin=0)
        for (i, j), v in np.ndenumerate(cm):
            ax.text(j, i, str(v), ha="center", va="center", color="white" if v > cm.max() / 2 else INK, fontsize=9)
        ax.set_xticks([0, 1], ["bg", "drone"]); ax.set_yticks([0, 1], ["bg", "drone"]); ax.grid(False)
        ax.set_title(m, fontsize=8); ax.set_xlabel("predicted")
    axes[0].set_ylabel("true")
    fig.suptitle("Window classification confusion matrices (test windows; threshold chosen on val)", fontsize=10)
    fig.savefig(out / "fig06_confusion_matrices.png"); plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for m in ms:
        fpr, tpr = cur[(m, "test")]["roc"]; p, r = cur[(m, "test")]["pr"]
        axes[0].plot(fpr, tpr, color=COLORS[m], label=m); axes[1].plot(r, p, color=COLORS[m], label=m)
    axes[0].set_xscale("log"); axes[0].set_xlim(1e-4, 1); axes[0].set_xlabel("false positive rate (log)"); axes[0].set_ylabel("true positive rate")
    axes[0].set_title("ROC (test windows)"); axes[1].set_title("Precision-recall (test windows)")
    axes[1].set_xlabel("recall"); axes[1].set_ylabel("precision"); axes[1].legend(loc="lower left", fontsize=7)
    fig.savefig(out / "fig06b_classification_roc_pr.png"); plt.close(fig)


# ------------------------------------------------------------------------- 7-9 detection summary
def fig_detection_summary(cfg, protocol, out):
    det = pd.concat([pd.read_csv(S.pdir(cfg, protocol) / f) for f in
                     ("detection_results_classical.csv", "detection_results_yolo.csv")])
    det["m"] = det.method.map(short)
    det = det.set_index("m").loc[[m for m in ORDER if m in set(det.m)]]
    fig, ax = plt.subplots(figsize=(5.2, 4))
    for m in det.index:
        f = S.pdir(cfg, protocol, "pr_curves") / f"{det.loc[m, 'method'].replace('+', '_')}.pkl"
        with open(f, "rb") as fh:
            prec, rec, sc = pickle.load(fh)
        env = np.maximum.accumulate(prec[::-1])[::-1]
        ax.plot(rec, env, color=COLORS[m], label=f"{m} (AP50={det.loc[m, 'AP50']:.3f})")
        ax.plot([det.loc[m, "recall"]], [det.loc[m, "precision"]], "o", color=COLORS[m], ms=7, mec="white", mew=1.5)
    ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.02); ax.set_xlabel("recall"); ax.set_ylabel("precision (interpolated)")
    ax.set_title(f"Full-image detection PR @ IoU 0.5 — test, {protocol}\n(dots: val-selected operating point)")
    ax.legend(loc="lower left", fontsize=7)
    fig.savefig(out / "fig07_detection_pr_curves.png"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 3.4))
    x = np.arange(len(det)); w = 0.38
    for k, (col, lab, alpha) in enumerate((("AP50", "AP@0.5", 1.0), ("mAP50_95", "mAP@0.5:0.95", 0.55))):
        bars = ax.bar(x + (k - 0.5) * w, det[col], w - 0.03, color=[COLORS[m] for m in det.index], alpha=alpha,
                      label=lab, edgecolor="white", linewidth=1)
        for b, v in zip(bars, det[col]):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.01, f"{v:.3f}", ha="center", fontsize=6.5, color=INK2)
    ax.set_xticks(x, det.index, rotation=15); ax.set_ylim(0, 1.08); ax.set_ylabel("average precision (test)")
    ax.set_title(f"Detection AP — {protocol} (solid: AP@0.5, faded: mAP@0.5:0.95)")
    fig.savefig(out / "fig08_detection_ap_bars.png"); plt.close(fig)

    tim = pd.read_csv(S.pdir(cfg, protocol) / "timing_results.csv")
    tim["label"] = [f"{m}\n{'GPU' if d.startswith('GPU') else 'CPU 1 core'}" for m, d in zip(tim.method, tim.device)]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    y = np.arange(len(tim))
    ax.barh(y, tim.total_ms, color=[COLORS[short(m)] for m in tim.method], height=0.6, edgecolor="white")
    for i, (v, fps) in enumerate(zip(tim.total_ms, tim.fps)):
        ax.text(v * 1.05, i, f"{v:.1f} ms  ({fps:.1f} FPS)", va="center", fontsize=7, color=INK2)
    ax.set_yticks(y, tim.label, fontsize=7); ax.set_xscale("log"); ax.invert_yaxis()
    ax.set_xlim(tim.total_ms.min() / 2, tim.total_ms.max() * 6)
    ax.set_xlabel("end-to-end latency per 1920x1080 image (ms, log scale)")
    ax.set_title("Inference latency (same machine; includes decode, pyramid/sliding window or letterbox, NMS)")
    fig.savefig(out / "fig09_latency_fps.png"); plt.close(fig)


# ------------------------------------------------------------------------- 10. qualitative
def fig_examples(cfg, records, protocol, out):
    det = cfg["detector"]
    with open(S.pdir(cfg, protocol, "candidates") / "test.pkl", "rb") as f:
        cands, gts, _ = pickle.load(f)
    chosen = json.loads((S.pdir(cfg, protocol) / "detector_selected.json").read_text())
    yolo_thr = list(json.loads((S.pdir(cfg, protocol) / "yolo_selected.json").read_text()).values())[0]["score_threshold"]
    yjs = json.loads((S.pdir(cfg, protocol, "predictions", "YOLOv8") / "predictions.json").read_text())
    dres = pd.read_csv(S.pdir(cfg, protocol) / "detection_results_classical.csv").sort_values("AP50", ascending=False)
    best_c, second = dres.method.iloc[0], dres.method.iloc[1]
    by = {r.stem: r for r in records}

    def final(m, s):
        c = chosen[m]
        b, sc = postprocess(cands[s][m], c["stride_cells"], c["level_subsample"], c["nms_iou"], det["max_det"])
        k = sc >= c["score_threshold"]
        return b[k], sc[k]

    def yolo(s):
        b, sc = np.array(yjs[s]["boxes_xyxy"]).reshape(-1, 4), np.array(yjs[s]["scores"])
        k = sc >= yolo_thr
        return b[k], sc[k]

    def best_iou(b, g):
        return iou_matrix(b, g).max() if len(b) and len(g) else 0.0

    stems = sorted(gts)
    q = {s: best_iou(final(best_c, s)[0][:1], gts[s]) for s in stems}  # top-1 IoU of best classical detector
    srt = sorted(stems, key=lambda s: q[s])
    picks = [("success", s) for s in srt[::-1][:2]] + [("failure", s) for s in srt[:2]]
    # add a YOLO failure if one exists
    yf = [s for s in stems if best_iou(yolo(s)[0][:1], gts[s]) < 0.5 and s not in [x[1] for x in picks]]
    if yf:
        picks.append(("YOLO top-1 box wrong", yf[0]))
    fig, axes = plt.subplots(len(picks), 4, figsize=(14, 2.25 * len(picks)))
    axes = np.atleast_2d(axes)
    for row, (kind, s) in zip(axes, picks):
        img = cv2.imread(by[s].image_path)
        _draw(row[0], img, gt=gts[s], title=f"{kind}: {s} — ground truth")
        b, sc = yolo(s); _draw(row[1], img, gt=gts[s], preds=b, scores=sc, color=COLORS["YOLOv8n"], title=f"YOLOv8n ({len(b)} det)")
        for ax, m in zip(row[2:], (best_c, second)):
            b, sc = final(m, s)
            _draw(ax, img, gt=gts[s], preds=b[:10], scores=sc[:10], color=COLORS[m], title=f"{m} ({len(b)} det, showing ≤10)")
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.suptitle(f"Full-image detections at val-selected thresholds — {protocol} test (red dashed = GT)", fontsize=10, y=0.995)
    fig.savefig(out / "fig10_detection_examples.png"); plt.close(fig)


def fig_size_buckets(cfg, protocol, out):
    det = pd.concat([pd.read_csv(S.pdir(cfg, protocol) / f) for f in
                     ("detection_results_classical.csv", "detection_results_yolo.csv")])
    det["m"] = det.method.map(short)
    det = det.set_index("m").loc[[m for m in ORDER if m in set(det.m)]]
    buckets = [b for b in ("small", "medium", "large") if det[f"n_gt_{b}"].iloc[0] > 0]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    x = np.arange(len(buckets)); w = 0.8 / len(det)
    for i, m in enumerate(det.index):
        v = [det.loc[m, f"recall_{b}"] for b in buckets]
        ax.bar(x + (i - len(det) / 2 + 0.5) * w, v, w - 0.02, color=COLORS[m], label=m, edgecolor="white")
    ax.set_xticks(x, [f"{b}\n(n={int(det[f'n_gt_{b}'].iloc[0])})" for b in buckets])
    ax.set_ylabel("recall @ IoU 0.5, val-selected thr"); ax.set_ylim(0, 1.05)
    ax.legend(fontsize=7, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    ax.set_title(f"Recall by drone size (sqrt(area) buckets) — {protocol} test")
    fig.savefig(out / "fig11_recall_by_size.png"); plt.close(fig)


def fig_dimensionality(cfg, protocol, out):
    """Validation AP vs PCA dimension for each PCA-based classifier (best over its other params)."""
    tune = pd.read_csv(S.pdir(cfg, protocol) / "classifier_tuning.csv")
    tune = tune[tune.method.str.contains("PCA") & tune.pca_dim.notna()]
    fig, ax = plt.subplots(figsize=(5.2, 3.4))
    for m in [m for m in METHODS if "PCA" in m]:
        t = tune[tune.method == m].groupby("pca_dim").val_AP.max()
        ax.plot(t.index, t.values, "o-", color=COLORS[m], label=m, ms=5, mec="white", mew=1)
        ax.annotate(m, (t.index[-1], t.values[-1]), xytext=(4, 0), textcoords="offset points", fontsize=7, color=INK2, va="center")
    ax.set_xscale("log", base=2); ax.set_xlabel("PCA dimension k (log2)"); ax.set_ylabel("validation window AP (best over other params)")
    ax.set_title(f"Feature dimensionality vs accuracy — {protocol}")
    ax.legend(fontsize=7, loc="lower right")
    fig.savefig(out / "fig12_dimensionality_vs_ap.png"); plt.close(fig)


def make_all(cfg, records):
    root = results_dir(cfg) / "figures"
    root.mkdir(exist_ok=True)
    fig_dataset(cfg, records, root)
    for proto in cfg["protocols"]:
        out = root / proto
        out.mkdir(exist_ok=True)
        for fn in (lambda: fig_hog(cfg, records, proto, out), lambda: fig_projections(cfg, proto, out),
                   lambda: fig_classification(cfg, proto, out), lambda: fig_detection_summary(cfg, proto, out),
                   lambda: fig_examples(cfg, records, proto, out), lambda: fig_size_buckets(cfg, proto, out),
                   lambda: fig_dimensionality(cfg, proto, out)):
            fn()
        log.info("figures for %s written to %s", proto, out)
