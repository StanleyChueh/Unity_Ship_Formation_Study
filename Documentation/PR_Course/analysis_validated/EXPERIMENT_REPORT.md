# Drone tracker comparison: learned R and 2D Gaussian gate

The archive supplies measurement-noise calibration and a YOLO-dependent Gaussian association filter. These are tracking extensions. They do not train a new traditional image detector, and the earlier HOG versus YOLO detector scores are unchanged.

Keeping the previous Q and adding learned R plus the 2D gate raises IMG_7888 success from 82.18% to 93.19% at one-frame delay and from 81.73% to 85.36% at three-frame delay. Both paired confidence intervals exclude zero. HF Q + R + 2D gate improves one-frame tracking on all three tested clips, relative to the previous fitted-Q tracker. The paired confidence intervals exclude zero on IMG_7888 and Tello. Three-frame results are mixed, with regressions on both outdoor clips. Learned R alone does not consistently improve tracking.

## Complete results

Success is the percentage of annotated frames with current-frame output IoU >= 0.5. Missing outputs count as failures. Detection results arrive 1 or 3 frames late. Outdoor mean gives equal weight to testv4 and IMG_7888. Every method uses the same cached YOLO detections, optical flow code and reference annotations.

### 1-frame delay

| Tracker | testv4 | IMG_7888 | Outdoor mean | Tello |
|---|---:|---:|---:|---:|
| Previous fitted Q | 87.02% | 82.18% | 84.60% | 70.34% |
| Previous Q + learned R | 86.83% | 82.52% | 84.68% | 61.77% |
| Previous Q + R + 2D gate | 88.36% | 93.19% | 90.77% | 79.82% |
| HF learned Q + R | 87.40% | 80.25% | 83.83% | 40.98% |
| HF Q + R + 2D gate | 88.93% | 91.60% | 90.27% | 88.38% |

### 3-frame delay

| Tracker | testv4 | IMG_7888 | Outdoor mean | Tello |
|---|---:|---:|---:|---:|
| Previous fitted Q | 72.14% | 81.73% | 76.93% | 57.80% |
| Previous Q + learned R | 9.73% | 81.61% | 45.67% | 72.17% |
| Previous Q + R + 2D gate | 74.62% | 85.36% | 79.99% | 50.76% |
| HF learned Q + R | 63.93% | 69.47% | 66.70% | 10.09% |
| HF Q + R + 2D gate | 63.17% | 68.90% | 66.03% | 65.14% |

## Gaussian-gate variants versus previous fitted Q

| Variant | Video | Delay | Gain (points) | Paired 95% interval (points) |
|---|---|---:|---:|---:|
| Previous Q + R + 2D | testv4 | 1 | +1.34 | [+0.00, +3.08] |
| HF Q + R + 2D | testv4 | 1 | +1.91 | [-0.80, +4.73] |
| Previous Q + R + 2D | testv4 | 3 | +2.48 | [-0.40, +6.38] |
| HF Q + R + 2D | testv4 | 3 | -8.97 | [-18.64, +1.10] |
| Previous Q + R + 2D | img7888 | 1 | +11.01 | [+2.05, +22.11] |
| HF Q + R + 2D | img7888 | 1 | +9.42 | [+1.12, +19.73] |
| Previous Q + R + 2D | img7888 | 3 | +3.63 | [+0.24, +8.37] |
| HF Q + R + 2D | img7888 | 3 | -12.83 | [-20.81, -5.84] |
| Previous Q + R + 2D | img7923 | 1 | +9.48 | [-5.52, +28.81] |
| HF Q + R + 2D | img7923 | 1 | +18.04 | [+3.38, +36.34] |
| Previous Q + R + 2D | img7923 | 3 | -7.03 | [-36.03, +23.68] |
| HF Q + R + 2D | img7923 | 3 | +7.34 | [-10.42, +29.76] |

Paired 30-frame block bootstrap, 2000 repetitions, seed 42. These are exploratory comparisons across several arms and conditions, without multiplicity correction. The intervals describe variation within these clips, not guaranteed performance on independent future flights.

## Arm definitions

- Previous fitted Q: the existing optical-flow/Kalman tracker, with Q scale frozen by the earlier cross-video innovation-likelihood fit.
- Previous Q + learned R: change only the YOLO measurement covariance to the refitted HF training R table. Optical-flow covariance stays unchanged.
- Previous Q + R + 2D gate: also replace association scoring with the two-feature Gaussian Bayes accept/reject rule. Train the gate under the same Q and delay used in its evaluation.
- HF learned Q + R: use the archive’s size-normalised, trajectory-likelihood Q fit and the learned R table.
- HF Q + R + 2D gate: add the Gaussian gate to that HF-trained motion/noise model.

## Fitting data and verification

The detector training split remains the 555 HF images, with 553 drone boxes. R and gate fitting use only those training labels. The real1/real2 raw videos preserve chronology. Predictions from the supplied HF train and validation CSVs fill their corresponding frames. Validation labels are used only to verify the archive’s index mapping, never to fit R, Q or the gate. Missing chronological predictions are inferred with the existing best.pt. All three external test videos stay outside the new Q/R/gate fitting. The previous-Q reference keeps its previously reported cross-video protocol.

Every archived HF label maps to the corresponding downloaded dataset label. Independent CPU prediction checks on one training image per source video match the supplied predictions within 0.008 maximum absolute coordinate/confidence difference. All six replays of the previous fitted-Q baseline reproduce its previous success values exactly. Both pixel and normalised Q fits reproduce the supplied JSON exactly. R sample counts and variances also reproduce.

R uses the centred Gaussian MLE variance of `(raw YOLO box - label) / max(YOLO width, YOLO height)` per axis and confidence bin. The fit keeps each image’s best centre-matched box, confidence >= 0.22 and IoU > 0.5. The bins [0.22,0.50), [0.50,0.75), [0.75,0.85), [0.85,1.01) contain 0, 0, 16 and 537 samples. Empty bins borrow the nearest populated bin. Runtime R multiplies those variances by the detected size squared. As in the ZIP, no residual-mean bias correction is applied. Training-set residuals and the empty low-confidence bins limit calibration on unfamiliar footage.

HF Q maximises Gaussian trajectory likelihood for constant-velocity centres and random-walk width/height, with separate label-noise variances. Only the size-normalised Q parameters are used in this predefined replay variant. Runtime scaling uses predicted box size squared. The numerical fit is in `Experiments/PR_Course/analysis_zip/Q_refitted.json`.

The gate uses `x = [logit(confidence), ln(d²)]`, one Gaussian mean/full covariance per class, count-based priors and false-accept/miss cost ratio 3. Numerical covariance regularisation is 1e-6 on the diagonal. Correct/false training labels use the ZIP’s centre-distance criterion. Only train-labelled frames contribute samples. All fitted parameters are frozen before external scoring.

## Reproduction boundary and interpretation

The ZIP omits `track_log.py` and the underlying chronological tracker logs. Its saved risk/AUC values therefore cannot be independently reproduced exactly. This experiment explicitly adapts the method to the existing deterministic replay. The distance is `d² = (candidate - ref)^T (P_post[:4,:4] + R_candidate)^-1 (candidate - ref)`, where `ref` is the stored box at the detection frame. The covariance is the current posterior covariance, following the replay’s association timing. This operational definition must accompany comparisons with other implementations.

The ZIP’s `(3 FP + FN)/candidate_count` score uses candidate-box classification and a centre-distance label. It is different from detector AP50, top-box detector success and the current-frame tracking scores reported here. No archived risk score is presented as an improvement in traditional detector accuracy.

The R fit measures raw image-detection error. It does not explicitly fit the additional error from carrying delayed detections forward. That mismatch is a possible explanation for poor delayed results, not a causal finding established by these experiments. Changing R can also change the optimal Q. The five complete frozen ablations expose that sensitivity rather than retuning on the test videos.

Test labels are the earlier fused Grounding DINO reference boxes, not independently exhaustive human ground truth. The claims are conditional on those annotations and these clips.

## Reproduction commands

Use the unity_boat Python environment and run from the repository root:

```bash
/home/stanley/miniconda3/envs/unity_boat/bin/python Tools/pr_course/analysis_tracker/refit_q.py train Experiments/PR_Course/analysis_zip/Q_refitted.json
env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 /home/stanley/miniconda3/envs/unity_boat/bin/python Tools/pr_course/compare_analysis_zip.py
python3 Tools/pr_course/report/summarize_analysis_experiment.py
python3 Tools/pr_course/report/build_analysis_results_deck.py
```

The ZIP’s extracted source and numerical records are under `Experiments/PR_Course/analysis_zip/source/analysis`. The raw training videos remain at their original local paths. The comparison script reuses completed replay checkpoints. If changing methods, clear or use a new checkpoint directory before running so old outputs are not mixed with new settings.
