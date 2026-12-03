# HOG detector comparison and separate tracking experiment

## Detector protocol

- The ZIP smoke-test results are not used as final evidence. The HOG candidates are trained anew on all 555 HF training images (553 boxes).
- Training fits the scaler, PCA, classifier, and hard-negative miner. The 117 HF validation images select classifier settings, detector settings and the operating threshold.
- Tested families: HOG+SVM, HOG+PCA+SVM, HOG+PCA+Gaussian Bayes. PCA dimensions: 32, 64 and 128. Selection uses full-image validation AP50, with AP75 as a tie-breaker.
- The selected model is frozen before evaluating testv4, IMG_7888 and Tello IMG_7923. No external test score chooses a model or threshold.
- Same training images as the existing YOLO experiment, according to the user. Existing YOLO prediction caches are reused unchanged. Neither original external video is used in detector training.
- HOG uses 96x48 windows, 1980 features, 12.5% context padding, multiple scales and box aspect ratios 1.6, 2.2 and 3.2. Training adds flips, jitter, dense positive windows and hard negatives.
- Supported ZIP sampling adaptation: only_ok_frames_for_negatives=false. All annotated training frames may supply negatives, as in the previous shared-data baseline.
- The earlier detector uses grayscale/gradient magnitude, Fisher proposals and PCA/Gaussian Bayes. Its existing predictions are retained as a reference baseline.
- No tracking or artificial delay enters any detector score. The same evaluator and annotations score all three methods.

Selected: **HOG+PCA+Bayes**, parameters `{'cov': 'class', 'shrinkage': 0.01, 'pca_dim': 128}`; NMS IoU 0.3; stride 1; scale subsampling 1; Bayes log-score threshold 23.93268.

Training feature counts: `{'pos': 8373, 'neg': 16590, 'hard': 3000, 'val_pos': 117, 'val_neg': 3510}`.

## Validation selection

| Candidate | AP50 | AP75 | F1 at selected detection threshold |
|---|---:|---:|---:|
| HOG+SVM | 20.63% | 2.12% | 32.04% |
| HOG+PCA+SVM | 8.09% | 0.50% | 22.52% |
| HOG+PCA+Bayes | 65.84% | 18.59% | 69.47% |

## External detector results

| Video | Method | Annotated frames | Same-image top-box success | AP50 | mAP50–95 |
|---|---|---:|---:|---:|---:|
| testv4 | HOG+PCA+Bayes (validation winner) | 524 | 13.74% | 13.14% | 5.30% |
| testv4 | Earlier Fisher baseline | 524 | 3.82% | 0.59% | 0.13% |
| testv4 | YOLOv8 | 524 | 82.82% | 85.28% | 38.26% |
| testv4 | HOG+SVM | 524 | 14.12% | 12.81% | 4.00% |
| testv4 | HOG+PCA+SVM | 524 | 12.40% | 9.14% | 2.68% |
| img7888 | HOG+PCA+Bayes (validation winner) | 881 | 3.86% | 2.85% | 1.26% |
| img7888 | Earlier Fisher baseline | 881 | 5.45% | 1.03% | 0.16% |
| img7888 | YOLOv8 | 881 | 86.38% | 87.69% | 49.03% |
| img7888 | HOG+SVM | 881 | 19.64% | 16.26% | 4.67% |
| img7888 | HOG+PCA+SVM | 881 | 17.25% | 11.92% | 2.31% |
| img7923 | HOG+PCA+Bayes (validation winner) | 327 | 0.00% | 0.00% | 0.00% |
| img7923 | Earlier Fisher baseline | 327 | 0.31% | 0.60% | 0.11% |
| img7923 | YOLOv8 | 327 | 33.03% | 37.16% | 30.55% |
| img7923 | HOG+SVM | 327 | 3.36% | 0.68% | 0.18% |
| img7923 | HOG+PCA+SVM | 327 | 7.34% | 4.33% | 1.58% |

Equal-video outdoor mean same-image success: earlier baseline **4.63%**, validation-selected HOG+PCA+Bayes **8.80%**, YOLO **84.60%**.

The predefined HOG+SVM baseline reaches **16.88%** outdoor mean success. Both SVM variants improve top-box success over the earlier detector on all three external videos. PCA+SVM is stronger on Tello. The deck shows HOG+SVM in the main top-box chart and all three HOG families in the AP50 table; no model is retuned using test scores.

The validation-selected Bayes model improves testv4, but its top-box success is worse than the earlier baseline on IMG_7888 and Tello. Its gains are not consistent across videos. The two SVM families are also reported using their already frozen validation settings, without retuning on external images.

Top-box success evaluates the highest-scoring accepted box at IoU >= 0.5. AP50 ranks all returned detections and penalises extra false positives. These metrics are different.

## Separate tracker experiment

These completed results are reused unchanged. They compare the latest delayed YOLO box with optical-flow/Kalman tracking using a fitted Q scale. The newly trained HOG detector does not feed this tracker comparison.

| Video | Delay | Delayed YOLO | YOLO + fitted Q | Gain | 95% block-bootstrap interval |
|---|---:|---:|---:|---:|---|
| testv4 | 1 frames | 77.86% | 87.02% | +9.16 pp | [+4.80, +14.32] pp |
| testv4 | 3 frames | 40.65% | 72.14% | +31.49 pp | [+23.05, +39.56] pp |
| img7888 | 1 frames | 81.27% | 82.18% | +0.91 pp | [-7.51, +8.61] pp |
| img7888 | 3 frames | 52.33% | 81.73% | +29.40 pp | [+19.64, +39.57] pp |
| img7923 | 1 frames | 33.03% | 70.34% | +37.31 pp | [+23.36, +52.04] pp |
| img7923 | 3 frames | 20.80% | 57.80% | +37.00 pp | [+21.39, +51.80] pp |

## Limits on interpretation

- HF validation neighbours training frames, so validation is optimistic. The external videos provide the generalisation test.
- The HOG upgrade changes features, proposal geometry, augmentation and validation tuning together. It is a pipeline comparison, not an ablation attributing the gain to HOG alone.
- Reference boxes are fused automatic annotations. Only annotated frames are scored; these are not exhaustive manually verified labels.
- YOLO pretraining, augmentation and architecture differ. Sharing task-specific images does not eliminate those differences.
- Traditional detector scores are Bayes log-posterior ratios; YOLO uses confidence scores. Each uses its stated operating threshold. AP50 supplements the threshold-specific top-box metric.
- Tracker success evaluates the current video frame with delayed measurements. It must not be presented as detector-only accuracy.
- The one-frame IMG_7888 tracker gain has a confidence interval spanning zero. All three-frame Q fits reach the search-grid limit of 1000.

## Reproduction

```bash
PYTHONPATH=/tmp/pr-hog-deps OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/evaluate_zip_hog.py --workers 6
PYTHONPATH=/tmp/pr-hog-deps OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/evaluate_hog_svm_variants.py
python Tools/pr_course/report/hog_examples.py
PYTHONPATH=/tmp/pr-slide-deps python3 Tools/pr_course/report/build_hog_results_deck.py
```

The experimental Python environment needs OpenCV, NumPy, SciPy, scikit-image, scikit-learn, joblib, PyYAML and threadpoolctl. The slide editor additionally needs lxml and openpyxl. These packages were placed in temporary dependency folders without modifying the existing environment.

The HOG dense/crop feature alignment and the compiled scoring paths for all three classifier families were numerically checked before evaluation. Source and input checksums accompany this report.
