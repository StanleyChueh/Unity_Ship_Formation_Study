"""Measure batch-one wall latency on the same already-decoded video frames."""
import argparse
import os
from pathlib import Path
from platform import processor
from time import perf_counter

import cv2
import numpy as np

from detect import DATA, INPUT, OUT, VIDEOS, open_video, sha, write_json, yolo_detector
from traditional import load_detector


def describe(values):
    values = np.asarray(values, dtype=float)
    return dict(n=len(values), mean_ms=float(values.mean()),
                p50_ms=float(np.percentile(values, 50)), p95_ms=float(np.percentile(values, 95)),
                fps=float(1000 / values.mean()), within_30fps=float(np.mean(values <= 1000 / 30)))


def cpu_name():
    path = Path("/proc/cpuinfo")
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    return processor()


def run(threads, device, include_hog_svm=False, include_geometry=False):
    from ultralytics import __version__ as ultralytics_version
    import torch

    cv2.setNumThreads(threads)
    cv2.ocl.setUseOpenCL(False)
    detectors = {
        "traditional": load_detector(OUT / "traditional.npz"),
        "yolo": yolo_detector(DATA / "1120best.pt", threads, device),
    }
    source = dict(yolo=sha(DATA / "1120best.pt"), traditional=sha(OUT / "traditional.npz"))
    if include_hog_svm or include_geometry:
        from extension import MODEL, VALIDATION, read
        from hog_svm import load_detector as load_hog_svm

        validation = read(VALIDATION)
        source["hog_svm"] = sha(MODEL)
        if validation["model_sha256"] != source["hog_svm"]:
            raise ValueError("Selection does not match the fitted detector")
        selected = validation["selected"]
        source["hog_svm_config"] = selected
        detectors["hog_svm"] = load_hog_svm(MODEL, stride_levels=selected["step"],
                                           refine=selected["refine"], rerank=selected["rerank"])
    if include_geometry:
        from geometry import NAME, apply

        prior = read(NAME)
        if prior["svm_config"] != selected or any(source[key] != value for key, value in prior["source"].items()):
            raise ValueError("Geometry calibration does not match the fitted detectors")
        source["geometry"] = sha(OUT / f"{NAME}.json")
        detectors["traditional_geo"] = apply(detectors["traditional"], prior, "traditional")
        detectors["hog_svm_geo"] = apply(detectors.pop("hog_svm"), prior, "hog_svm")
    samples = []
    for name in VIDEOS:
        with open_video(name) as cap:
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            indices = set(np.linspace(12, count - 13, 24, dtype=int))
            for idx in range(count):
                ok, frame = cap.read()
                if not ok:
                    raise OSError(f"Cannot decode {name} frame {idx}")
                if idx in indices:
                    samples.append((name, idx, frame))
    for detect in detectors.values():
        for _, _, frame in samples[:8]:
            detect(frame)
    rows = []
    for repeat in range(2):
        for sample, (name, index, frame) in enumerate(samples):
            methods = tuple(detectors)
            offset = (sample + repeat) % len(methods)
            for method in methods[offset:] + methods[:offset]:
                start = perf_counter()
                _, stages = detectors[method](frame)
                elapsed = (perf_counter() - start) * 1000
                rows.append(dict(method=method, video=name, frame=index, repeat=repeat,
                                 wall_ms=elapsed, stages=stages))
    stats = {}
    for method in detectors:
        subset = [row for row in rows if row["method"] == method]
        stats[method] = dict(wall=describe([row["wall_ms"] for row in subset]))
        if method == "yolo":
            stats[method]["forward"] = describe([row["stages"]["inference"] for row in subset])
    output_name = ("latency_geometry.json" if include_geometry
                   else "latency_extension.json" if include_hog_svm else "latency.json")
    write_json(OUT / output_name, dict(
        cpu=cpu_name(), device=device, threads=threads,
        cpu_affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        torch=torch.__version__,
        ultralytics=ultralytics_version, opencv=cv2.__version__,
        source=source,
        stats=stats, samples=rows,
    ))
    print(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--include-hog-svm", action="store_true")
    parser.add_argument("--include-geometry", action="store_true")
    options = parser.parse_args()
    run(options.threads, options.device, options.include_hog_svm, options.include_geometry)
