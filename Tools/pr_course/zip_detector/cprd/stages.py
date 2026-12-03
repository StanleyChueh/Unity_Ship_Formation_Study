"""Experiment stages. Each stage reads/writes files under results/<protocol>/ so it can be re-run."""
from __future__ import annotations

import json
import logging
import os
import sys
import pickle
import platform
import time
from pathlib import Path

import cv2
import joblib
import numpy as np
import pandas as pd

from . import data as D
from . import parallel
from .boxes import xyxy_to_yolo
from .config import resolve, results_dir
from .detector import dense_candidates, detect, extract_samples, levels_for, postprocess
from .features import HogParams, to_gray
from .metrics import (best_f1_cls_threshold, best_f1_threshold, classification_metrics,
                      evaluate_detections)
from .models import METHODS, Pipeline, param_grid

log = logging.getLogger("cprd")


# ============================================================================ helpers
def _rec_dict(r, neg_ok):
    return {"stem": r.stem, "video": r.video, "frame": r.frame, "image_path": r.image_path,
            "boxes": r.boxes, "neg_ok": neg_ok}


def load_records(cfg):
    root = resolve(cfg, cfg["dataset"]["local_dir"])
    records, info = D.load_dataset(root)
    split_desc = D.make_splits(records, cfg["protocols"], cfg["seed"])
    return records, info, split_desc


def size_thresholds(cfg, records):
    t = cfg["eval"].get("size_thresholds")
    if t:
        return list(t)
    first = next(iter(cfg["protocols"]))
    return D.compute_size_thresholds(records, first)


def pdir(cfg, protocol, *sub):
    d = results_dir(cfg) / protocol
    for s in sub:
        d = d / s
    d.mkdir(parents=True, exist_ok=True)
    return d


def split_recs(cfg, records, protocol, split):
    return D.split_records(records, protocol, split, cfg["limits"].get("max_images_per_split"), cfg["seed"])


def device_info():
    import torch
    info = {"platform": platform.platform(), "python": platform.python_version(),
            "cpu": _cpu_name(), "n_cpu": __import__("os").cpu_count(),
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none",
            "torch": torch.__version__}
    return info


def _cpu_name():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


# ============================================================================ stage: audit
def stage_audit(cfg):
    records, info, split_desc = load_records(cfg)
    thr = size_thresholds(cfg, records)
    out = results_dir(cfg)
    df = D.write_manifest(records, out / "dataset_manifest.csv", thr)
    D.write_audit(records, info, split_desc, cfg["protocols"], thr, df, out / "dataset_audit.md")
    (out / "splits.json").write_text(json.dumps({"size_thresholds": thr, "blocks": split_desc}, indent=1, default=str))
    n_issues = sum(bool(r.issues) for r in records)
    log.info("audit: %d images, %d boxes, %d images with issues, size thresholds %s",
             len(records), sum(len(r.boxes) for r in records), n_issues, thr)
    for p in cfg["protocols"]:
        log.info("  %s: %s", p, {s: sum(r.split[p] == s for r in records) for s in ("train", "val", "test")})
    return records


# ============================================================================ stage: samples
def _w_extract(args):
    rd, mode, use_miner = args
    miner = parallel.get("miner") if use_miner else None
    return extract_samples(rd, parallel.get("hog"), parallel.get("det"), parallel.get("samp"), parallel.get("seed"),
                           mode, miner)


def stage_samples(cfg, records, protocol):
    p = HogParams.from_cfg(cfg["hog"])
    sc, det = cfg["sampling"], cfg["detector"]
    W = det["workers"]
    payload = {"hog": p, "det": det, "samp": sc, "seed": cfg["seed"]}
    tr = split_recs(cfg, records, protocol, "train")
    ok = lambda r: (r.label_status == "ok" or not sc["only_ok_frames_for_negatives"]) and len(r.boxes) > 0
    t0 = time.time()
    res = parallel.pmap(_w_extract, [(_rec_dict(r, ok(r)), "train", False) for r in tr], W, payload)
    Xp = np.concatenate([r["pos"] for r in res]); Xn = np.concatenate([r["neg"] for r in res])
    log.info("[%s] train: %d images -> %d positives, %d random negatives (%.0fs)", protocol, len(tr), len(Xp), len(Xn), time.time() - t0)
    hard_all = []
    for rnd in range(sc["hard_neg_rounds"]):
        X = np.concatenate([Xp, Xn] + hard_all); y = np.r_[np.ones(len(Xp)), np.zeros(len(X) - len(Xp))].astype(int)
        miner = Pipeline("miner", "none", "svm", {"C": 0.01}, cfg["seed"]).fit(X, y)
        cand = [r for r in tr if ok(r)]
        cand = D.apply_limits(cand, sc["hard_neg_images"], cfg["seed"] + rnd)
        t0 = time.time()
        res_h = parallel.pmap(_w_extract, [(_rec_dict(r, True), "train", True) for r in cand], W, {**payload, "miner": miner})
        H = np.concatenate([r["hard"] for r in res_h])
        hard_all.append(H)
        log.info("[%s] hard-negative round %d: %d images -> %d hard negatives (%.0fs)", protocol, rnd + 1, len(cand), len(H), time.time() - t0)
    Xh = np.concatenate(hard_all) if hard_all else np.zeros((0, p.dim), np.float32)
    fdir = pdir(cfg, protocol, "features")
    np.savez_compressed(fdir / "train.npz", pos=Xp, neg=Xn, hard=Xh)
    for split in ("val", "test"):
        rs = split_recs(cfg, records, protocol, split)
        res = parallel.pmap(_w_extract, [(_rec_dict(r, True), "eval", False) for r in rs], W, payload)
        P = np.concatenate([r["pos"] for r in res]); N = np.concatenate([r["neg"] for r in res])
        np.savez_compressed(fdir / f"{split}.npz", pos=P, neg=N)
        log.info("[%s] %s classification set: %d positives, %d negatives", protocol, split, len(P), len(N))
    counts = {"train_pos": len(Xp), "train_neg_random": len(Xn), "train_neg_hard": len(Xh), "train_images": len(tr),
              "hog_dim": p.dim}
    (fdir / "sample_counts.json").write_text(json.dumps(counts, indent=1))


def _load_xy(fdir, split):
    z = np.load(fdir / f"{split}.npz")
    negs = [z["neg"]] + ([z["hard"]] if "hard" in z else [])
    X = np.concatenate([z["pos"]] + negs)
    y = np.r_[np.ones(len(z["pos"])), np.zeros(len(X) - len(z["pos"]))].astype(int)
    return X, y


# ============================================================================ stage: train
def stage_train(cfg, protocol):
    fdir = pdir(cfg, protocol, "features")
    mdir = pdir(cfg, protocol, "models")
    Xtr, ytr = _load_xy(fdir, "train")
    Xva, yva = _load_xy(fdir, "val")
    Xte, yte = _load_xy(fdir, "test")
    log.info("[%s] train X %s (pos %d / neg %d), val %s, test %s", protocol, Xtr.shape, ytr.sum(), (ytr == 0).sum(), Xva.shape, Xte.shape)
    tune_rows, cls_rows, cls_detail = [], [], {}
    for method, (proj, clf) in METHODS.items():
        best = None
        for params in param_grid(method, cfg["classifiers"]):
            t0 = time.time()
            try:
                pipe = Pipeline(method, proj, clf, params, cfg["seed"]).fit(Xtr, ytr)
                s = pipe.score(Xva)
                ap = classification_metrics(yva, s, 0.0)["average_precision"]
            except np.linalg.LinAlgError as e:
                log.warning("  %s %s failed: %s", method, params, e)
                ap, pipe = float("nan"), None
            tune_rows.append({"protocol": protocol, "method": method, **params, "val_AP": ap, "fit_s": time.time() - t0})
            log.info("  %-15s %s val AP=%.4f (%.1fs)", method, params, ap, time.time() - t0)
            if pipe is not None and (best is None or ap > best[0]):
                best = (ap, params, pipe)
        ap, params, pipe = best
        thr = best_f1_cls_threshold(yva, pipe.score(Xva))  # threshold chosen on VALIDATION
        joblib.dump(pipe, mdir / f"{method.replace('+', '_')}.joblib")
        for split, X, y in (("val", Xva, yva), ("test", Xte, yte)):
            m = classification_metrics(y, pipe.score(X), thr)
            cls_detail[(method, split)] = m
            cm = m["confusion"]
            cls_rows.append({"protocol": protocol, "method": method, "split": split, "params": json.dumps(params),
                             "threshold": thr, "accuracy": m["accuracy"], "precision": m["precision"], "recall": m["recall"],
                             "f1": m["f1"], "roc_auc": m["roc_auc"], "average_precision": m["average_precision"],
                             "tn": cm[0, 0], "fp": cm[0, 1], "fn": cm[1, 0], "tp": cm[1, 1],
                             "n_pos": m["n_pos"], "n_neg": m["n_neg"],
                             "feature_dim_in": Xtr.shape[1],
                             "feature_dim_out": params.get("pca_dim", 1 if proj == "fld" else Xtr.shape[1])})
        log.info("[%s] selected %s %s (val AP %.4f); test AP %.4f F1 %.4f", protocol, method, params, ap,
                 cls_detail[(method, 'test')]["average_precision"], cls_detail[(method, 'test')]["f1"])
    pd.DataFrame(tune_rows).to_csv(pdir(cfg, protocol) / "classifier_tuning.csv", index=False)
    pd.DataFrame(cls_rows).to_csv(pdir(cfg, protocol) / "classification_results.csv", index=False)
    with open(pdir(cfg, protocol) / "classification_curves.pkl", "wb") as f:
        pickle.dump({k: {kk: v[kk] for kk in ("roc", "pr", "confusion")} for k, v in cls_detail.items()}, f)


def load_pipelines(cfg, protocol):
    mdir = pdir(cfg, protocol, "models")
    return {m: joblib.load(mdir / f"{m.replace('+', '_')}.joblib") for m in METHODS}


# ============================================================================ stage: classical detection
def _w_dense(rd):
    p, det = parallel.get("hog"), parallel.get("det")
    t0 = time.perf_counter()
    img = cv2.imread(rd["image_path"])
    t_load = time.perf_counter() - t0
    gray = to_gray(img)
    levels = levels_for(det, p, gray.shape[1], gray.shape[0])
    cand, t = dense_candidates(gray, levels, p, parallel.get("pipes"), det["pre_nms_topk"])
    return rd["stem"], cand, {"t_load": t_load, **t}


def run_dense(cfg, protocol, split, records, pipes):
    rs = split_recs(cfg, records, protocol, split)
    payload = {"hog": HogParams.from_cfg(cfg["hog"]), "det": cfg["detector"], "pipes": pipes}
    t0 = time.time()
    out = parallel.pmap(_w_dense, [_rec_dict(r, True) for r in rs], cfg["detector"]["workers"], payload)
    log.info("[%s] dense candidates on %d %s images (%.0fs wall)", protocol, len(rs), split, time.time() - t0)
    cands = {s: c for s, c, _ in out}
    times = {s: t for s, _, t in out}
    gts = {r.stem: r.boxes for r in rs}
    return cands, times, gts


def stage_detect(cfg, records, protocol):
    det = cfg["detector"]
    pipes = load_pipelines(cfg, protocol)
    cdir = pdir(cfg, protocol, "candidates")
    # ---- validation: tune stride / level subsampling / NMS IoU (AP50), then F1-optimal threshold
    cands, _, gts = run_dense(cfg, protocol, "val", records, pipes)
    with open(cdir / "val.pkl", "wb") as f:
        pickle.dump((cands, gts), f)
    tune, chosen = [], {}
    for m in pipes:
        best = None
        for st in det["stride_cells"]:
            for ls in det["level_subsample"]:
                for ni in det["nms_iou"]:
                    preds = {s: postprocess(c[m], st, ls, ni, det["max_det"]) for s, c in cands.items()}
                    r = evaluate_detections(preds, gts, cfg["eval"]["iou_thresholds_coco"])
                    tune.append({"protocol": protocol, "method": m, "stride_cells": st, "level_subsample": ls,
                                 "nms_iou": ni, "val_AP50": r["ap50"], "val_mAP50_95": r["map50_95"]})
                    key = (r["ap50"], r["map50_95"], st, ls)  # prefer cheaper config on ties
                    if best is None or key > best[0]:
                        best = (key, {"stride_cells": st, "level_subsample": ls, "nms_iou": ni}, preds)
        thr, f1 = best_f1_threshold(best[2], gts)
        chosen[m] = {**best[1], "score_threshold": thr, "val_AP50": best[0][0], "val_mAP50_95": best[0][1], "val_F1": f1}
        log.info("[%s] %-15s val-selected %s", protocol, m, chosen[m])
    pd.DataFrame(tune).to_csv(pdir(cfg, protocol) / "detector_tuning.csv", index=False)
    (pdir(cfg, protocol) / "detector_selected.json").write_text(json.dumps(chosen, indent=1))
    # ---- test
    cands, times, gts = run_dense(cfg, protocol, "test", records, pipes)
    with open(cdir / "test.pkl", "wb") as f:
        pickle.dump((cands, gts, times), f)
    rows = []
    for m in pipes:
        c = chosen[m]
        preds = {s: postprocess(cd[m], c["stride_cells"], c["level_subsample"], c["nms_iou"], det["max_det"])
                 for s, cd in cands.items()}
        save_predictions(cfg, protocol, m, preds, records)
        rows.append(eval_row(cfg, records, protocol, m, preds, gts, c["score_threshold"]))
    pd.DataFrame(rows).to_csv(pdir(cfg, protocol) / "detection_results_classical.csv", index=False)


def save_predictions(cfg, protocol, method, preds, records):
    """YOLO txt format (`cls cx cy w h conf`, normalised) + one JSON with absolute xyxy."""
    d = pdir(cfg, protocol, "predictions", method.replace("+", "_"))
    by = {r.stem: r for r in records}
    js = {}
    for s, (b, sc) in preds.items():
        r = by[s]
        yb = xyxy_to_yolo(b, r.width, r.height) if len(b) else np.zeros((0, 4))
        (d / f"{s}.txt").write_text("".join(f"0 {x:.6f} {y:.6f} {w:.6f} {h:.6f} {c:.6f}\n" for (x, y, w, h), c in zip(yb, sc)))
        js[s] = {"boxes_xyxy": np.round(b, 2).tolist(), "scores": [float(v) for v in sc]}
    (d / "predictions.json").write_text(json.dumps(js))


def eval_row(cfg, records, protocol, method, preds, gts, thr):
    r = evaluate_detections(preds, gts, cfg["eval"]["iou_thresholds_coco"], op_threshold=thr)
    row = {"protocol": protocol, "method": method, "n_test_images": len(gts), "n_gt": r["n_gt"],
           "AP50": r["ap50"], "mAP50_95": r["map50_95"], "AP75": r["per_iou"].get(0.75, np.nan),
           "op_threshold": thr, "precision": r["precision"], "recall": r["recall"], "f1": r["f1"],
           "tp": r["tp"], "fp": r["fp"], "fn": r["fn"], "fp_per_image": r["fp_per_image"], "mean_matched_iou": r["mean_iou"]}
    thrs = size_thresholds(cfg, records)
    rng = {"small": (0, thrs[0]), "medium": (thrs[0], thrs[1]), "large": (thrs[1], 1e9)}
    for name, ar in rng.items():
        rs = evaluate_detections(preds, gts, (0.5,), area_rng=ar, op_threshold=thr)
        row[f"AP50_{name}"] = rs["ap50"]
        row[f"recall_{name}"] = rs.get("recall", np.nan) if rs["n_gt"] > 0 else np.nan
        row[f"n_gt_{name}"] = rs["n_gt"]
    with open(pdir(cfg, protocol, "pr_curves") / f"{method.replace('+', '_')}.pkl", "wb") as f:
        pickle.dump(r["pr_curve"], f)
    return row


# ============================================================================ stage: YOLO
def _yolo_dataset(cfg, records, protocol):
    d = pdir(cfg, protocol, "yolo_data")
    for split in ("train", "val", "test"):
        (d / "images" / split).mkdir(parents=True, exist_ok=True)
        (d / "labels" / split).mkdir(parents=True, exist_ok=True)
        for r in split_recs(cfg, records, protocol, split):
            li = d / "images" / split / Path(r.image_path).name
            if not li.exists():
                li.symlink_to(r.image_path)
            yb = xyxy_to_yolo(r.boxes, r.width, r.height) if len(r.boxes) else np.zeros((0, 4))
            (d / "labels" / split / f"{r.stem}.txt").write_text(
                "".join(f"0 {x:.6f} {y:.6f} {w:.6f} {h:.6f}\n" for x, y, w, h in yb))
    yml = d / "data.yaml"
    yml.write_text(f"path: {d}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n  0: drone\n")
    return yml


def yolo_predict(model, paths, ycfg, device):
    preds = {}
    for pth in paths:
        r = model.predict(pth, imgsz=ycfg["imgsz"], conf=ycfg["eval_conf"], iou=ycfg["nms_iou"], max_det=100,
                          device=device, verbose=False)[0]
        preds[Path(pth).stem] = (r.boxes.xyxy.cpu().numpy().astype(np.float64), r.boxes.conf.cpu().numpy().astype(np.float64))
    return preds


def stage_yolo(cfg, records, protocol):
    from ultralytics import YOLO
    ycfg = cfg["yolo"]
    yml = _yolo_dataset(cfg, records, protocol)
    runs = pdir(cfg, protocol, "yolo_runs")
    wdir = pdir(cfg, protocol, "models")
    variants = {}
    best = runs / "train" / "weights" / "best.pt"
    if not best.exists():
        from ultralytics.utils.downloads import attempt_download_asset
        cache = resolve(cfg, "models_cache")
        cache.mkdir(exist_ok=True)
        init_w = attempt_download_asset(str(cache / ycfg["model"]))  # COCO-pretrained init weights
        model = YOLO(str(init_w))
        model.train(data=str(yml), imgsz=ycfg["imgsz"], epochs=ycfg["epochs"], batch=ycfg["batch"], patience=ycfg["patience"],
                    seed=cfg["seed"], deterministic=True, device=ycfg["device"], project=str(runs), name="train",
                    exist_ok=True, workers=8, verbose=False, plots=True)
    (wdir / "yolov8_finetuned_best.pt").write_bytes(best.read_bytes())
    variants["YOLOv8n (fine-tuned on train split)"] = str(best)
    if ycfg.get("existing_weights"):
        variants["YOLOv8 (existing team weights, provenance unverified)"] = str(resolve(cfg, ycfg["existing_weights"]))
    rows, chosen = [], {}
    for name, w in variants.items():
        model = YOLO(w)
        vr = split_recs(cfg, records, protocol, "val")
        tr = split_recs(cfg, records, protocol, "test")
        pv = yolo_predict(model, [r.image_path for r in vr], ycfg, ycfg["device"])
        thr, f1 = best_f1_threshold(pv, {r.stem: r.boxes for r in vr})
        rv = evaluate_detections(pv, {r.stem: r.boxes for r in vr}, cfg["eval"]["iou_thresholds_coco"])
        chosen[name] = {"score_threshold": thr, "val_F1": f1, "val_AP50": rv["ap50"], "val_mAP50_95": rv["map50_95"]}
        pt = yolo_predict(model, [r.image_path for r in tr], ycfg, ycfg["device"])
        save_predictions(cfg, protocol, "YOLOv8" if "fine-tuned" in name else "YOLOv8_existing", pt, records)
        rows.append(eval_row(cfg, records, protocol, name, pt, {r.stem: r.boxes for r in tr}, thr))
        # cross-check our evaluator against Ultralytics' own validator on the same test split
        try:
            m = model.val(data=str(yml), split="test", imgsz=ycfg["imgsz"], conf=ycfg["eval_conf"], iou=ycfg["nms_iou"],
                          device=ycfg["device"], verbose=False, plots=False, project=str(runs), name="val_test", exist_ok=True)
            chosen[name]["ultralytics_test_mAP50"] = float(m.box.map50)
            chosen[name]["ultralytics_test_mAP50_95"] = float(m.box.map)
        except Exception as e:  # noqa: BLE001
            log.warning("ultralytics val cross-check failed: %s", e)
        log.info("[%s] %s: val-selected thr %.4f; test %s", protocol, name, thr,
                 {k: round(v, 4) for k, v in rows[-1].items() if k in ("AP50", "mAP50_95", "f1", "precision", "recall")})
        log.info("   ultralytics cross-check: %s", {k: v for k, v in chosen[name].items() if k.startswith("ultra")})
    (pdir(cfg, protocol) / "yolo_selected.json").write_text(json.dumps(chosen, indent=1))
    pd.DataFrame(rows).to_csv(pdir(cfg, protocol) / "detection_results_yolo.csv", index=False)


# ============================================================================ stage: timing
def stage_timing(cfg, records, protocol):
    """Single-image latency on the SAME machine.

    CPU: a subprocess pinned to ONE physical core with `taskset` measures every method
    (classical: decode + grayscale + pyramid + HOG + scoring + NMS with the val-selected
    stride/levels; YOLO: decode + Ultralytics pre/inference/post-processing).
    GPU: YOLO batch-1 latency with CUDA synchronisation (classical methods have no GPU path)."""
    import subprocess

    import torch
    from ultralytics import YOLO
    core = str(cfg["eval"].get("timing_core", 2))
    out_json = pdir(cfg, protocol) / "timing_cpu.json"
    cmd = ["taskset", "-c", core, sys.executable, str(Path(__file__).with_name("timing_cpu.py")),
           cfg["_config_path"], protocol, str(out_json)]
    log.info("[%s] CPU timing: %s", protocol, " ".join(cmd))
    env = {**os.environ, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    pr = subprocess.run(cmd, capture_output=True, text=True, env=env)
    log.info("timing subprocess exit %d\n%s", pr.returncode, pr.stdout[-3000:])
    if pr.returncode:
        log.error(pr.stderr[-3000:])
        raise RuntimeError("CPU timing subprocess failed")
    rows = []
    for r in json.loads(out_json.read_text()):
        rows.append({"protocol": protocol, **r, "device": f"CPU 1 core pinned (taskset -c {core}; {_cpu_name()})",
                     "fps": 1000.0 / r["total_ms"]})
    if torch.cuda.is_available():
        tr = D.apply_limits(split_recs(cfg, records, protocol, "test"), cfg["eval"]["timing_images"], cfg["seed"])
        model = YOLO(str(pdir(cfg, protocol, "models") / "yolov8_finetuned_best.pt"))
        ts, sp = [], []
        for i, r in enumerate([tr[0]] * 5 + tr):
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            img = cv2.imread(r.image_path)
            t1 = time.perf_counter()
            res = model.predict(img, imgsz=cfg["yolo"]["imgsz"], conf=cfg["yolo"]["eval_conf"], iou=cfg["yolo"]["nms_iou"],
                                device=0, verbose=False)[0]
            torch.cuda.synchronize()
            t2 = time.perf_counter()
            if i >= 5:
                ts.append((t1 - t0, t2 - t1, t2 - t0)); sp.append(res.speed)
        a = np.array(ts)
        rows.append({"protocol": protocol, "method": "YOLOv8n", "device": f"GPU ({torch.cuda.get_device_name(0)})",
                     "n_images": len(a), "decode_ms": a[:, 0].mean() * 1e3, "pyramid_hog_scoring_ms": float("nan"),
                     "nms_ms": float(np.mean([s["postprocess"] for s in sp])), "total_ms": a[:, 2].mean() * 1e3,
                     "total_ms_std": a[:, 2].std() * 1e3, "cpu_util": float("nan"), "fps": 1.0 / a[:, 2].mean(),
                     "notes": "decode (CPU) + ultralytics preprocess {:.1f} / inference {:.1f} / postprocess(NMS) {:.1f} ms; batch 1".format(
                         np.mean([s['preprocess'] for s in sp]), np.mean([s['inference'] for s in sp]),
                         np.mean([s['postprocess'] for s in sp]))})
        log.info("[%s] timing YOLOv8n GPU: %.1f ms/img", protocol, rows[-1]["total_ms"])
    pd.DataFrame(rows).to_csv(pdir(cfg, protocol) / "timing_results.csv", index=False)
    (pdir(cfg, protocol) / "device_info.json").write_text(json.dumps(device_info(), indent=1))

# ============================================================================ stage: aggregate
def stage_aggregate(cfg):
    out = results_dir(cfg)
    cls, det, tim = [], [], []
    for proto in cfg["protocols"]:
        d = out / proto
        if (d / "classification_results.csv").exists():
            cls.append(pd.read_csv(d / "classification_results.csv"))
        for f in ("detection_results_classical.csv", "detection_results_yolo.csv"):
            if (d / f).exists():
                det.append(pd.read_csv(d / f))
        if (d / "timing_results.csv").exists():
            tim.append(pd.read_csv(d / "timing_results.csv"))
    if cls:
        pd.concat(cls).to_csv(out / "classification_results.csv", index=False)
    if det:
        dd = pd.concat(det)
        if tim:
            tt = pd.concat(tim)
            cpu = tt[tt.device.str.startswith("CPU")].set_index(["protocol", "method"])
            gpu = tt[tt.device.str.startswith("GPU")].set_index(["protocol", "method"])
            key = lambda r: (r.protocol, "YOLOv8n" if r.method.startswith("YOLOv8") else r.method)
            dd["ms_per_image_cpu1"] = [cpu.total_ms.get(key(r), np.nan) for r in dd.itertuples()]
            dd["fps_cpu1"] = [cpu.fps.get(key(r), np.nan) for r in dd.itertuples()]
            dd["ms_per_image_gpu"] = [gpu.total_ms.get(key(r), np.nan) for r in dd.itertuples()]
            dd["fps_gpu"] = [gpu.fps.get(key(r), np.nan) for r in dd.itertuples()]
        for b in ("small", "medium", "large"):  # a bucket without GT has undefined recall/AP
            dd.loc[dd[f"n_gt_{b}"] == 0, [f"recall_{b}", f"AP50_{b}"]] = np.nan
        dd.to_csv(out / "detection_results.csv", index=False)
    if tim:
        pd.concat(tim).to_csv(out / "timing_results.csv", index=False)
    log.info("aggregated CSVs written to %s", out)
