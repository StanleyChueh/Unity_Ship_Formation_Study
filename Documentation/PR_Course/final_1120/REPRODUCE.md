# Reproduce the drone benchmark

Run from the repository root with Python 3.10 or newer. The completed CPU run used OpenCV 4.13.0, NumPy, PyTorch 2.11.0, Ultralytics 8.4.28, SciPy and Matplotlib. The MP4 export uses FFmpeg with libx264. The scripts read the three existing 1080p30 videos from `Experiments/PR_Course/drone/videos/` and the corresponding `gt_dino_*.json` files from `Experiments/PR_Course/drone/`. The latter are also archived under `Documentation/PR_Course/results/drone/`.

## Input files

The supplied YOLO checkpoint and the public, face-mosaicked release are pinned independently. The reference SHA-256 of `1120best.pt` is `26a6a4f0a06705479e4654553ffe60be8c5b7082c58aa5fbd0ce18dbf6f1f55c`. [Checkpoint](https://huggingface.co/Tingwei-0213/yolov8s-drone-1120/tree/5fb683cf2bc5947de1f412b1ac16a801c3546c36) · [Dataset](https://huggingface.co/datasets/Tingwei-0213/yolov8s-drone-1120-dataset/tree/96dad3b4615f596f07475f31776b40e5d75434b2)

```bash
hf download Tingwei-0213/yolov8s-drone-1120 1120best.pt \
  --revision 5fb683cf2bc5947de1f412b1ac16a801c3546c36 --local-dir Datasets/yolov8s-drone-1120
hf download Tingwei-0213/yolov8s-drone-1120-dataset --repo-type dataset \
  --revision 96dad3b4615f596f07475f31776b40e5d75434b2 --local-dir Datasets/yolov8s-drone-1120
```

If Hugging Face rate-limits requests for the individual text labels, a Git clone with `GIT_LFS_SKIP_SMUDGE=1` retrieves the small labels and metadata in one step. Check out the dataset revision above and copy its `labels/` directory into the download directory. The images still come from the Hub download.

## Run the experiment

```bash
export OPENBLAS_NUM_THREADS=1
export OPENCV_FFMPEG_THREADS=2
export YOLO_CONFIG_DIR=/tmp/pr1120-yolo
export MPLCONFIGDIR=/tmp/pr1120-matplotlib
mkdir -p "$YOLO_CONFIG_DIR" "$MPLCONFIGDIR"

python Tools/pr_course/proposal/traditional.py --workers 7
python Tools/pr_course/proposal/detect.py traditional --threads 1
python Tools/pr_course/proposal/detect.py traditional --threads 1 --validation
python Tools/pr_course/proposal/detect.py yolo --threads 4
python Tools/pr_course/proposal/detect.py yolo --threads 4 --validation
python Tools/pr_course/proposal/track.py fit
python Tools/pr_course/proposal/track.py evaluate --workers 4

# Run the timed test with other compute jobs idle.
OMP_NUM_THREADS=4 taskset -c 0,2,4,6 python Tools/pr_course/proposal/benchmark.py --threads 4
python Tools/pr_course/proposal/score.py
python Tools/pr_course/proposal/presentation.py
python Tools/pr_course/proposal/training_audit.py
python Tools/pr_course/proposal/data_variation.py

# Fit and select the classical extension on the release before reading the test clips.
python Tools/pr_course/proposal/hog_svm.py --workers 8
python Tools/pr_course/proposal/extension.py select --workers 8
python Tools/pr_course/proposal/extension.py evaluate --workers 8

# With other jobs idle, time all three frozen detectors on the same samples.
OMP_NUM_THREADS=4 taskset -c 0,2,4,6 python Tools/pr_course/proposal/benchmark.py --threads 4 --include-hog-svm
python Tools/pr_course/proposal/extension.py report

# Fit the box-geometry prior on release train and choose its weights on release validation.
python Tools/pr_course/proposal/geometry.py select --workers 8
OMP_NUM_THREADS=4 taskset -c 0,2,4,6 python Tools/pr_course/proposal/benchmark.py --threads 4 --include-geometry
python Tools/pr_course/proposal/geometry.py evaluate
python Tools/pr_course/proposal/presentation.py --extension-demo

# Q2 follow-up using the same frozen checkpoint and model-card operating point
OMP_NUM_THREADS=4 taskset -c 0,2,4,6 python Tools/pr_course/proposal/hybrid.py train-predictions --threads 4
python Tools/pr_course/proposal/hybrid.py calibrate
OMP_NUM_THREADS=4 taskset -c 0,2,4,6 python Tools/pr_course/proposal/hybrid.py mirror --threads 4
python Tools/pr_course/proposal/hybrid.py evaluate --workers 6
```

For latency reproduction on other CPU layouts, select four separate physical cores or omit `taskset`. The benchmark records the actual CPU affinity. Re-run the detector, tracking and timing stages when changing a model. The benchmark supplies GPU device selection through `--device` when a CUDA device is available.

## Outputs

- `Experiments/PR_Course/final_1120/report.json` contains evaluation results, fold parameters, confidence intervals and input hashes.
- `Experiments/PR_Course/final_1120/latency.json` contains all paired timing measurements.
- `Experiments/PR_Course/final_1120/tracks.json` and the per-detector JSON files contain output boxes in source-video coordinates.
- `Experiments/PR_Course/final_1120/geometry_report.json` contains the final detector and vertical-motion results, validation choices, and paired timing summaries. The final raw timings are in `latency_geometry.json`. The earlier HOG–SVM comparison before geometry reranking is in `extension_report.json`.
- `Experiments/PR_Course/final_1120/demo_extension.mp4` compares the proposal baseline, HOG–SVM with geometry, and YOLOv8s. The slide deck embeds it alongside the three test previews.
- `Experiments/PR_Course/final_1120/hybrid_report.json` contains the four-way same-frame comparison and the detector-by-tracker replay. `hybrid_fit.json` records the release validation choice for the HOG and ridge box refiner.
- This directory contains the results tables, presentation figures, training-data audit, test previews and the HOG/PCA variation analysis. The `test_videos/` folder in the experiment output contains the `test1.mp4` to `test3.mp4` aliases for the original recordings. `Experiments/PR_Course/final_1120/demo_comparison.mp4` shows an eight-second excerpt of test1 with the reference and predictions.
