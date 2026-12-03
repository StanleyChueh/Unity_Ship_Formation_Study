# Classical Pattern Recognition vs YOLOv8 — full-image drone detection

Research question: *can HOG + PCA / FLD + SVM / Gaussian-Bayes detectors reach drone-detection
performance comparable to YOLOv8 on our self-collected dataset* (`Tingwei-0213/drone_dataset_v4`)?

All methods are evaluated as **object detectors on full 1920×1080 test images** with the same
ground truth, the same evaluator (`cprd/metrics.py`) and the same machine.

## Quick start

```bash
# environment (created for this project; python 3.11)
conda create -p ~/miniforge3/envs/pr_drone python=3.11 -y
~/miniforge3/envs/pr_drone/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
~/miniforge3/envs/pr_drone/bin/pip install ultralytics scikit-learn scikit-image pandas matplotlib pyyaml pytest huggingface_hub opencv-python-headless

cd experiments/classical_pr_vs_yolo
bash run_all.sh               # env check -> download -> unit tests -> smoke test -> full experiment
bash run_all.sh --smoke-only  # stop after the smoke test (~1 min)
```

Individual stages / protocols:

```bash
PY=~/miniforge3/envs/pr_drone/bin/python
$PY run_experiment.py --config configs/default.yaml --stages audit
$PY run_experiment.py --config configs/default.yaml --stages samples,train,detect --protocols cross_video
$PY run_experiment.py --config configs/default.yaml --stages yolo,timing,aggregate,figures
$PY -m pytest -q tests
```

Stages: `audit → samples → train → detect → yolo → timing → aggregate → figures`.
Development limits: `limits.max_images_per_split` in the config (see `configs/smoke.yaml`).
An existing team YOLO checkpoint can be evaluated in addition by setting
`yolo.existing_weights: /path/to/best.pt` (it is then reported separately, flagged as
provenance-unverified).

## Layout

| path | content |
|---|---|
| `cprd/data.py` | dataset scan, label validation, YOLO→xyxy conversion, reproducible splits, manifest, audit |
| `cprd/features.py` | HOG (patch and dense block-grid), anisotropic image pyramid, window enumeration |
| `cprd/models.py` | Fisher LD (own implementation), Gaussian Bayes (shared / class covariance, shrinkage), 5 pipelines |
| `cprd/detector.py` | sliding-window detector, NMS post-processing, positive/negative/hard-negative sampling |
| `cprd/metrics.py` | COCO-style AP@0.5, mAP@0.5:0.95, P/R/F1, FP/img, matched IoU, size buckets; classification metrics |
| `cprd/stages.py` | experiment stages (training, tuning on val, test evaluation, YOLO, timing, aggregation) |
| `cprd/timing_cpu.py` | single-core (`taskset`) latency measurement for all methods |
| `cprd/viz.py` | all figures |
| `tests/` | unit tests: coordinates, IoU, NMS (vs torchvision), HOG dims, dense-vs-crop HOG, FLD (vs generalised eigenproblem), Bayes (vs scipy/sklearn), splits, AP |
| `configs/` | `default.yaml` (full), `smoke.yaml` (tiny) |
| `results/` | all real outputs (see below) |

## Outputs (`results/`)

`dataset_audit.md`, `dataset_manifest.csv`, `splits.json`, `classification_results.csv`,
`detection_results.csv`, `timing_results.csv`, `experiment_config.yaml`, `figures/`,
`<protocol>/predictions/<method>/*.txt` (YOLO format `cls cx cy w h conf`) + `predictions.json`,
`<protocol>/models/` (joblib pipelines + YOLO weights), `<protocol>/*tuning.csv`, `logs/`
(`commands.log` with exit codes, per-run logs), and `final_report.md`.

## Protocol summary

* Splits are rebuilt from scratch (the HF repo has no test split and its train/val blocks touch).
  `temporal_blocks`: contiguous 50-frame blocks per video, 60/20/20, with 10-frame guard bands
  removed at every boundary between different splits. `cross_video`: train/val on `v0_real1`,
  test on the unseen recording `v0_real2`.
* Everything fitted (scaler, PCA, FLD, SVM, Bayes, YOLO) uses the training split only; all
  hyper-parameters, stride / pyramid density / NMS IoU and score thresholds use validation only;
  the test split is touched once.
* **Labels are machine-generated pseudo-labels** (see `dataset_audit.md`); metrics measure agreement
  with them, not with verified ground truth.
* No fine-tuned drone `best.pt` was found on this machine (the two `best.pt` files found are Git-LFS
  pointers for an unrelated boat model), so YOLOv8n is fine-tuned here on each protocol's train split
  — a controlled comparison with identical data.
