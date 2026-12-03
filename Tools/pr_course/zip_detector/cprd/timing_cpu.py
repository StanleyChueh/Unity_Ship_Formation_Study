"""Single-core CPU latency measurement. Launched by stage_timing under `taskset -c <core>` so that
every method (classical and YOLO) is physically restricted to ONE core, regardless of how many
threads a library tries to spawn. Records CPU-time/wall-time ratio as evidence."""
from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402


def _cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime


def main(config, protocol, out_json):
    from cprd import data as D
    from cprd import stages as S
    from cprd.config import load_config
    from cprd.detector import detect
    from cprd.features import HogParams
    cfg = load_config(config)
    records, _, _ = S.load_records(cfg)
    det, p = cfg["detector"], HogParams.from_cfg(cfg["hog"])
    chosen = json.loads((S.pdir(cfg, protocol) / "detector_selected.json").read_text())
    tr = D.apply_limits(S.split_recs(cfg, records, protocol, "test"), cfg["eval"]["timing_images"], cfg["seed"])
    rows = []
    for m, pipe in S.load_pipelines(cfg, protocol).items():
        c = chosen[m]
        ts = []
        c0 = None
        for i, r in enumerate([tr[0]] + tr):
            if i == 1:
                c0, w0 = _cpu(), time.perf_counter()
            t0 = time.perf_counter()
            img = cv2.imread(r.image_path)
            t1 = time.perf_counter()
            _, _, tt = detect(img, pipe, p, det, c["stride_cells"], c["level_subsample"], c["nms_iou"], det["max_det"])
            t2 = time.perf_counter()
            if i:
                ts.append((t1 - t0, tt["t_features_and_scoring"], tt["t_nms"], t2 - t0))
        util = (_cpu() - c0) / (time.perf_counter() - w0)
        a = np.array(ts)
        rows.append({"method": m, "n_images": len(a), "decode_ms": a[:, 0].mean() * 1e3,
                     "pyramid_hog_scoring_ms": a[:, 1].mean() * 1e3, "nms_ms": a[:, 2].mean() * 1e3,
                     "total_ms": a[:, 3].mean() * 1e3, "total_ms_std": a[:, 3].std() * 1e3, "cpu_util": util,
                     "notes": f"stride={c['stride_cells']} cells, every {c['level_subsample']} level(s); "
                              "includes decode + grayscale + image pyramid + sliding-window HOG + scoring + NMS"})
        print(m, round(rows[-1]["total_ms"], 1), "ms", "util", round(util, 2), flush=True)
    import torch
    from ultralytics import YOLO
    torch.set_num_threads(1)
    model = YOLO(str(S.pdir(cfg, protocol, "models") / "yolov8_finetuned_best.pt"))
    ts, sp = [], []
    for i, r in enumerate([tr[0]] * 3 + tr):
        if i == 3:
            c0, w0 = _cpu(), time.perf_counter()
        t0 = time.perf_counter()
        img = cv2.imread(r.image_path)
        t1 = time.perf_counter()
        res = model.predict(img, imgsz=cfg["yolo"]["imgsz"], conf=cfg["yolo"]["eval_conf"], iou=cfg["yolo"]["nms_iou"],
                            device="cpu", verbose=False)[0]
        t2 = time.perf_counter()
        if i >= 3:
            ts.append((t1 - t0, t2 - t1, t2 - t0)); sp.append(res.speed)
    util = (_cpu() - c0) / (time.perf_counter() - w0)
    a = np.array(ts)
    rows.append({"method": "YOLOv8n", "n_images": len(a), "decode_ms": a[:, 0].mean() * 1e3,
                 "pyramid_hog_scoring_ms": float("nan"), "nms_ms": float(np.mean([s["postprocess"] for s in sp])),
                 "total_ms": a[:, 2].mean() * 1e3, "total_ms_std": a[:, 2].std() * 1e3, "cpu_util": util,
                 "notes": "decode + ultralytics preprocess {:.1f} / inference {:.1f} / postprocess(NMS) {:.1f} ms; letterbox imgsz {}".format(
                     np.mean([s['preprocess'] for s in sp]), np.mean([s['inference'] for s in sp]),
                     np.mean([s['postprocess'] for s in sp]), cfg["yolo"]["imgsz"])})
    print("YOLOv8n", round(rows[-1]["total_ms"], 1), "ms", "util", round(util, 2), flush=True)
    Path(out_json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
