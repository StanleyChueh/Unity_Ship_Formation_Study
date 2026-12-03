# Corrected drone experiment

The editable deck and PDF report the completed drone experiment. USV remains application context. Earlier USV quantitative results are omitted, and the supplementary USV rerun was stopped before completion.

## Training and evaluation protocol

- Dataset: Tingwei-0213/drone_dataset_v4, pinned revision `582c9d081d4e26aa95d0bb9e8b80100668be50bb`.
- Traditional detector: all 555 training images, 553 labeled drone boxes. The 117 validation images are diagnostic only.
- Geometry is selected from training boxes: 31x14 pixels, grayscale plus gradient magnitude, 868 features, 12 search scales.
- Detector training uses target patches, horizontal flips, random background patches, and mined hard negatives, then Fisher LDA, PCA and regularised Gaussian Bayes.
- User confirms IMG_7888.MOV and testv4.mp4 were absent from YOLO training. Neither video trains the traditional detector.
- YOLO weights are not retrained. Existing per-frame YOLO detection caches are reused unchanged and hashed in the raw report.
- Q fitting alternates the two original videos: train Q on IMG_7888 and evaluate on testv4, and vice versa. For Tello, fit Q on both originals and evaluate on Tello.
- Detector-specific Q fits select a multiplier from {0.3, 1, 3, 10, 30, 100, 300, 1000} by mean accepted-innovation log likelihood. Training annotations retain associations with IoU >= 0.3.
- Same-frame detector evaluation has no tracking or artificial delay. Tracker evaluation uses one- and three-frame delay.

## Same-frame detection

| Video | Annotated / total frames | Traditional success | YOLO success | Traditional AP50 | YOLO AP50 |
|---|---:|---:|---:|---:|---:|
| testv4 | 524 / 594 | 3.82% | 82.82% | 0.59% | 85.28% |
| img7888 | 881 / 932 | 5.45% | 86.38% | 1.03% | 87.69% |
| img7923 | 327 / 367 | 0.31% | 33.03% | 0.60% | 37.16% |

Success means the highest-confidence accepted box has IoU >= 0.5. AP50 uses a 101-point interpolated precision envelope and all returned candidates on annotated single-target frames. Grounding DINO labels are fused existing annotations, not a new exhaustive human audit. Unannotated frames are excluded.

## Tracking with YOLO detections

| Video | Delay | Manual Q success | Fitted Q success | Selected multiplier | Gain and 95% block CI |
|---|---:|---:|---:|---:|---|
| testv4 | 1 frames | 83.78% | 87.02% | 300 | +3.24 pp [-0.53, +7.33] |
| testv4 | 3 frames | 46.76% | 72.14% | 1000 | +25.38 pp [+16.33, +35.60] |
| img7888 | 1 frames | 79.23% | 82.18% | 10 | +2.95 pp [+1.31, +4.94] |
| img7888 | 3 frames | 56.53% | 81.73% | 1000 | +25.20 pp [+16.01, +35.25] |
| img7923 | 1 frames | 46.48% | 70.34% | 30 | +23.85 pp [+8.64, +41.27] |
| img7923 | 3 frames | 39.45% | 57.80% | 1000 | +18.35 pp [+3.82, +35.69] |

## Interpretation and limitations

- The traditional detector already performs poorly on its training images (7.78% success) and validation images (1.71%). Its external failure cannot be attributed solely to using video or to detection delay.
- This is a weak fixed-feature baseline. Its results do not establish a performance limit for all traditional detectors.
- The detectors share task-specific training images, but YOLO pretraining, augmentation, feature capacity and optimisation differ.
- Numeric confidence thresholds are held at 0.22 for detection and 0.35 for tracker initialisation. Equal numeric thresholds do not imply equally calibrated scores. AP50 supplements that operating-point comparison.
- All three-frame YOLO fits hit the upper Q-search boundary (1000). These are grid-constrained selections, not proof of an unconstrained maximum.
- Q fitting uses a gated, annotation-filtered innovation objective. It is an MLE-based calibration procedure, not joint unrestricted estimation of every Q entry.
- The two original videos alternate training/evaluation roles for Q. Only the Tello protocol pools both originals and then evaluates on a separate video.
- Bootstrap intervals use 30-frame blocks, 2000 replicates and random seed 42. Results cover three videos and should not be generalised to an entire deployment population.
- The candidate-count shadowing bug was fixed and has a regression test. Original experiment outputs and source slides were preserved.

## Reproduction

Run from the repository root with OpenCV, NumPy, SciPy and requests installed in the unity_boat environment.

```bash
python Tools/pr_course/download_matched_dataset.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/matched_drone_experiment.py --workers 8
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/matched_detector_sanity.py
python Tools/pr_course/test_classic_detector.py
python Tools/pr_course/report/matched_examples.py
```

Raw results: `Experiments/PR_Course/matched_training/drone/report.json` and `sanity.json`. Dataset file checksums: `Datasets/drone_dataset_v4/download_manifest.json`.

Slide authoring: `Tools/pr_course/report/revise_matched_deck.py` edits OOXML parts and embedded workbooks to preserve the existing deck. This host lacks the supplied Artifact Tool runtime. The fallback uses lxml, numpy and openpyxl, then renders through LibreOffice for inspection.
