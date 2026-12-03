# Comparative Study of Traditional Pattern Recognition and YOLOv8 for Drone Detection

Pattern Recognition final project · Lab412 · Adviser Cheng-Ming Huang

闕楷宸 (114318047) · 邱意婷 (114318110) · 許庭瑋 (114318114) · 楊翔均 (114318036)

## Abstract

We compare four detector configurations and three ways to handle delayed detections. The evaluation uses 1,732 scorable frames from three 1080p, 30 fps recordings with fused Grounding DINO reference boxes. At IoU ≥ 0.50, the proposal's HOG–Fisher LDA–PCA–Gaussian Bayes detector localized **10.6%** of the frames, the geometry-reranked proposal detector localized **14.5%**, the geometry-reranked HOG–SVM localized **19.3%**, and YOLOv8s localized **77.4%**. On the paired CPU run, the proposal detector with geometry took **23.9 ms** at the median, while HOG–SVM with geometry took **227.3 ms** and YOLOv8s took **177.4 ms**. Fixed Kalman noise with optical flow improved current-frame localization over holding the latest YOLO box in all six replay settings. Likelihood calibration improved on fixed noise in one setting, with uncertainty spanning zero. Full-frame gradients showed an appearance difference from release validation for 121 of 128 sampled frames, with coverage limited to two recording settings.

## 1. Introduction

The task is to find and follow one drone in every video frame, including upward and downward image motion. A 30 fps stream supplies a frame every 33.3 ms. A detector that takes longer can deliver a box for a position the target has already left.

- **Q1. Can a traditional detector replace YOLOv8s?** Compare top-box localization, AP50, wall time, and model size, keeping the proposal baseline and adding a stronger traditional candidate.
- **Q2. Can traditional methods improve YOLOv8 detection and tracking?** Measure the effect of same-frame box processing, then compare holding the latest box, optical flow with fixed Kalman noise, and optical flow with likelihood-calibrated noise.

The final study adds a training-data provenance audit, a train-to-test appearance analysis using course methods, a separate vertical-motion analysis, and a paired timing comparison. The project compares individual frames and detector-delay replay. A flight-control experiment would require separate closed-loop measurements.

## 2. Related work

**Handcrafted detection and statistical learning.** Dalal and Triggs [1] combine oriented-gradient features, a sliding window, a linear SVM, and hard examples from background detections. We use their general detection design for drone imagery. Fisher [2] derives a discriminant that separates groups, while Belhumeur et al. [3] demonstrate how PCA and supervised discrimination serve different roles. Here Fisher LDA proposes windows and PCA compresses their descriptor before Gaussian classification. Anderson and Olkin [4] discuss fitting multivariate Gaussian parameters. Hughes [5] motivates controlling dimension when estimating statistical classifiers from finite samples. Our full class covariances use regularization in the reduced space.

**Learned detection and references.** Redmon et al. [6] introduce a single-stage detector that predicts objects and boxes from the full image. YOLOv8s is a later Ultralytics implementation [7]. The benchmark uses the team's supplied drone checkpoint. Grounding DINO [11] is a language-conditioned detector. Earlier Grounding DINO boxes supply fused and spot-checked pseudo-labels for this evaluation, so annotation quality remains a separate source of error.

**Motion estimation and calibration.** Lucas and Kanade [8] estimate image displacement by aligning local intensity patterns. Kalman [9] gives the prediction and measurement-update recursion for linear state estimation. Mehra [10] studies how innovations inform the identification of noise variances. This project tests two scalar covariance adjustments fitted offline and reused in replay. The optical-flow covariance stays fixed.

## 3. Methods

### 3.1 Proposal detector and YOLOv8s

The proposal detector converts each frame to grayscale with a maximum side of 960 pixels. It applies a 48 × 32 HOG window at multiple scales and aspect ratios. Fisher LDA proposes candidates. PCA reduces their HOG descriptors to 24 components, and a regularized two-class Gaussian classifier assigns log odds. Non-maximum suppression removes duplicate boxes. The fit uses 1,004 release training images, with hard negatives mined from the same split. YOLOv8s uses the supplied `1120best.pt` with `imgsz=960`.

### 3.2 HOG–SVM extension

The extension uses a 64 × 40 HOG template. Horizontally flipped and perturbed positive crops teach the classifier to accept moderate box misalignment. A class-balanced squared-hinge linear SVM scores the windows. A first scan of 502 release training images produced 8,032 hard negatives and 5,177 matched windows for retraining. We fit a 32-component PCA/Gaussian reranker and a ridge regressor that predicts four normalized box-coordinate offsets on those matched windows. A wider pyramid starts at 32 pixels in the working image, or approximately 64 pixels on the 1920-wide clips. The original pyramid starts near 164 source pixels.

The release validation comparison selected **alternating scales, svm + gaussian reranking, box refinement**. It maximized top-box F1 over configuration and threshold. This measures a combined extension of the scanner, training examples, and candidate scoring. It cannot isolate the effect of any single change.

### 3.3 Geometry reranking

The first HOG–SVM experiment widened the scale search. Its candidate coverage and top-box success motivated a follow-up on candidate ranking. We fit one regularized Gaussian to the normalized box center and log width and height in the 955 labeled release training images. For each returned candidate, we subtract half its squared Mahalanobis distance from the detector score, scaled by a nonnegative weight. A box gets a lower score if its position or size differs from the release’s usual boxes.

On release validation, the six tested weights were 0, 1, 3, 6, 12, and 24. For the proposal branch the selected weight was 1, with F1 61.2%. For HOG–SVM the selected weight was 3, with F1 54.1%. Each weight has its own F1-selected threshold. The follow-up was motivated by inspecting the first benchmark results. No benchmark boxes enter the prior fit, weight selection, or threshold selection. The reported test gains are exploratory and need an independent confirmation.

### 3.4 Delayed tracking and noise estimation

All tracking arms receive YOLOv8s detections with confidence ≥ 0.22. The latest-box arm holds the last received box. The fixed and calibrated arms share Lucas–Kanade flow, association, and the same Kalman state. Detector residuals on the calibration clips estimate a measurement covariance multiplier. The innovation likelihood across their detection sequences selects the process covariance multiplier. The resulting scales enter the full tracker during replay.

## 4. Experimental protocol

| Proposal item | Final implementation |
|---|---|
| Traditional course pipeline and YOLOv8s | Preserve both. Add geometry reranking to each classical branch and retain the plain HOG–SVM run as an ablation. |
| Train on one recording and evaluate another | Detector fitting uses the 1,004 released images and threshold selection uses the 222 release validation images. The supplied YOLO checkpoint stays frozen. Cross-clip fitting applies to tracker covariances. |
| Grounding DINO references and IoU ≥ 0.50 | Use fused pseudo-labels on the same three videos and add top-box precision, AP50, latency, and vertical-motion results. |
| Follow upward and downward motion | Compare consecutive frames by absolute vertical box-center displacement. Report image-plane motion, which includes camera motion and reference jitter. |
| Code, figures, and demo | Provide executable stages, model and video hashes, tables, a three-detector replay, and an interactive offline slide deck. |

### 4.1 Detector splits and provenance

Both traditional detectors were fitted on the published `train` split. The dataset card identifies this release as the training set for the supplied YOLOv8s checkpoint. The public release includes 1,004 training images and 222 validation images. Both splits contain frames from the same source recordings. [Dataset and source manifest](https://huggingface.co/datasets/Tingwei-0213/yolov8s-drone-1120-dataset/tree/96dad3b4615f596f07475f31776b40e5d75434b2) · [Checkpoint card](https://huggingface.co/Tingwei-0213/yolov8s-drone-1120/blob/5fb683cf2bc5947de1f412b1ac16a801c3546c36/README.md)

| Published data | Train | Validation |
|---|---:|---:|
| Outdoor recordings and phone photos | 565 | 119 |
| Drone-camera frames with a labeled drone | 390 | 101 |
| Drone-camera background frames with empty labels | 49 | 2 |
| **Total** | **1,004** | **222** |

| Outdoor recording | Portrait phone photo | Drone-camera positive | Background example |
|---|---|---|---|
| ![Drone in a courtyard with its training label](training_examples/outdoor.jpg) | ![Drone in a portrait training photo](training_examples/phone.jpg) | ![Drone from a low camera position with its training label](training_examples/pov.jpg) | ![Courtyard background with an empty training label](training_examples/background.jpg) |
| `v0_real1_00180` | `p1118_IMG_8028` | `v0_20261119_162922_raw_02808` | `negpov_v1_20261119_164704_raw_00232` |

Examples are from the training split. The green boxes show published annotations. Images were resized and the labels drawn for display. Credit to Tingwei-0213, yolov8s-drone-1120 training set, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

| Test video | Original recording | Frames checked |
|---|---|---:|
| [test1](../../../Experiments/PR_Course/final_1120/test_videos/test1.mp4) | `testv4.mp4` | 594 |
| [test2](../../../Experiments/PR_Course/final_1120/test_videos/test2.mp4) | `img7888.mp4` | 932 |
| [test3](../../../Experiments/PR_Course/final_1120/test_videos/test3.mp4) | `img7923.mp4` · indoor Tello | 367 |

| test1 · outdoor | test2 · outdoor | test3 · indoor Tello |
|---|---|---|
| ![test1, frame 182](test_examples/test1-182.jpg) | ![test2, frame 250](test_examples/test2-250.jpg) | ![test3, frame 100](test_examples/test3-100.jpg) |
| ![test1, frame 405](test_examples/test1-405.jpg) | ![test2, frame 630](test_examples/test2-630.jpg) | ![test3, frame 260](test_examples/test3-260.jpg) |

Green boxes in these stills mark the fused test reference. The frame numbers are zero-based.

The three original recording names do not appear in the published manifest. I also compared all 1,893 decoded test frames against all 1,226 release images as 64 × 36 grayscale rasters. There were **zero exact raster matches and zero near-match candidates** at the 0.96 correlation threshold. This check can miss crops, edits, and content outside the public release. Some outdoor footage shares a courtyard, and the checkpoint card lists test1 as a regression clip. The check covers the public release, with earlier checkpoint lineage unverified. The tracker calibration below uses its own cross-clip folds. [Training audit JSON](training_data.json)

### 4.2 Metrics and measurement

A top-box hit requires intersection-over-union of at least 0.50. A selected wrong box counts as one false positive and one missed target. A missing box counts as a missed target. Recall equals frame success. AP50 ranks returned candidates using one-to-one matching and a 101-point interpolated precision envelope. We excluded 161 frames with unknown target status. Precision is conditional on the annotated subset.

All four reported detector thresholds maximize top-box F1 on the same 222 release validation images, including two known backgrounds. The selected cutoffs were 7.430 for the proposal detector, 6.398 for the proposal with geometry, 11.533 for HOG–SVM with geometry, and 0.521 YOLO confidence. The same checkpoint and evaluation frames are used across detector comparisons. The experimental extension is selected on a validation split that shares recording sources with training. The benchmark clips are scored after selection.

## 5. Results

### 5.1 Train-to-test appearance and scale

I used **full-frame HOG, training-only PCA and 5-nearest-neighbor distance** to compare appearance. HOG summarizes local edge orientations in grayscale images resized to 128 × 96. PCA was fitted on all 1,004 training images. The scatter shows the first two components, which explain **21.1%** of training variance. Distances use 24 unwhitened components, jointly explaining **65.4%**, and average the Euclidean distance to the five closest training images. This applies the PCA projection from Chapter 3-2 and the neighbor-distance idea from Chapter 4-1 to a descriptive comparison. [Component analysis, p. 4](<../../../PR_teaching_material/PR/Pattern Recognition Ch.3-2 Component Analysis and Discriminants upload.pdf#page=4>) · [Nearest neighbors, pp. 9 and 28](<../../../PR_teaching_material/PR/Pattern Recognition Ch.4-1 Non-Parametric Classification - kNN wPkNN UPLOAD.pdf#page=28>)

| Group | HOG samples | Median 5-NN distance | Above validation P95 | Median target width (labeled boxes) |
|---|---:|---:|---:|---:|
| Released training | 1,004 | — | — | 19.3% (955) |
| Released validation | 222 | 1.01 | 12/222 | 20.6% (220) |
| test1 | 40 | 3.31 | 37/40 | 23.7% (524) |
| test2 | 63 | 3.16 | 62/63 | 21.1% (881) |
| test3 | 25 | 2.71 | 22/25 | 34.9% (327) |

The test samples come from every 15th frame. The validation 95th-percentile distance is **2.38**. Released validation shares source recordings with training, so the threshold describes within-release variation. Test frames within each video are temporally related. Target width is box width divided by frame width and uses every available annotation. Empty training labels and unknown test frames are excluded from that width statistic.

All three test clips had larger median distances than validation. **test3 had the largest median target width (34.9%) and the smallest median feature distance of the test clips (2.71), yet had the lowest YOLOv8s detection success (54.7%).** Whole-frame gradients and box width each capture only one part of the visual difference. The separation from validation also appeared with 12 components and with one or ten neighbors. The order of the two outdoor clips changed with one neighbor.

![PCA plot and five-neighbor distance distributions comparing the release and test imagery](data_variation.png)

[Analysis data and sensitivity checks](data_variation.json)

### 5.2 Detector localization

| Video | Scored / total | Proposal P / R / AP50 | Proposal + geometry P / R / AP50 | HOG–SVM + geometry P / R / AP50 | YOLOv8s P / R / AP50 |
|---|---:|---:|---:|---:|---:|
| test1 | 524 / 594 | 12.7% / 9.7% / 7.4% | 18.8% / 10.9% / 7.3% | 64.2% / 28.4% / 31.1% | 100.0% / 72.3% / 83.0% |
| test2 | 881 / 932 | 16.6% / 10.3% / 8.2% | 27.5% / 14.5% / 12.4% | 57.1% / 21.0% / 21.5% | 98.7% / 88.8% / 95.8% |
| test3 | 327 / 367 | 13.6% / 12.8% / 5.5% | 30.5% / 20.5% / 18.3% | 0.0% / 0.0% / 1.0% | 95.2% / 54.7% / 68.2% |


Geometry reranking raised pooled success from **10.6% to 14.5%** for the proposal detector and from **9.5% to 19.3%** for HOG–SVM. The highest-scoring traditional variant gained **+8.7 percentage points** over the proposal baseline. **YOLOv8s** had the highest pooled success. Of 44 scored targets narrower than 160 source pixels, HOG–SVM with geometry localized **0** at its frozen threshold. The proposal baseline and YOLOv8s localized zero at their validation-selected thresholds. At YOLO’s model-card threshold of 0.22, same-frame success was 76.1%, 93.3%, and 60.6% for test1, test2, and test3.

| Validation configuration | F1 |
|---|---:|
| Alternating scales, SVM score, original boxes | 30.8% |
| Alternating scales, SVM + Gaussian reranking, box refinement (selected) | 42.1% |
| All scales, SVM score, box refinement | 40.8% |
| All scales, SVM + Gaussian reranking, box refinement | 40.1% |


The proposal baseline scored 58.7% validation F1 and YOLOv8s scored 99.5%. The release validation split contains many related frames, so these values describe configuration selection.

![Three detectors on the same test1 frame](detector_comparison.jpg)

Green marks the fused reference and blue marks an accepted detector output. The still uses the previously reported failure example at test1 frame 182. [Three-detector video](../../../Experiments/PR_Course/final_1120/demo_extension.mp4)

### 5.3 Paired CPU processing time

| Detector | Pooled success | Median | P95 | Mean serial throughput | Within 33.3 ms | Artifact size |
|---|---:|---:|---:|---:|---:|---:|
| Proposal baseline | 10.6% | 21.5 ms | 24.9 ms | 45.9 fps | 100.0% | 59.3 KiB |
| Proposal + geometry | 14.5% | 23.9 ms | 27.5 ms | 41.8 fps | 100.0% | 63.4 KiB |
| HOG–SVM + geometry | 19.3% | 227.3 ms | 255.1 ms | 4.4 fps | 0.0% | 308.3 KiB |
| YOLOv8s | 77.4% | 177.4 ms | 244.6 ms | 5.4 fps | 0.0% | 21.5 MiB |


The paired timing run used the same 72 decoded frames per pass on Intel(R) Core(TM) 7 240H, with two passes, eight warm-up frames per detector, and rotated detector order. Each detector could use the same four physical cores. Time includes preprocessing, prediction, and postprocessing. Serial throughput is 1,000 divided by mean milliseconds. Camera and display delay, decoding, initialization, and tracking are outside this timer. [Raw paired timings](../../../Experiments/PR_Course/final_1120/latency_geometry.json)

### 5.4 Tracking under detector delay

The three arms share the same YOLOv8s detections and the teammate's detector acceptance threshold of 0.22. The first holds the latest detector output. The other two use the same Lucas–Kanade optical flow, association logic, and Kalman implementation. The fixed arm uses the original process covariance \(Q\) and confidence-dependent detector covariance \(R\). The calibrated arm estimates one multiplier for each covariance. It fits \(R\) from zero-mean Gaussian box residuals on matched training detections, then chooses \(Q\) by Kalman innovation likelihood on the same chronological training detections for every candidate scale. This calibration uses the detector observations before optical-flow fusion. The replay applies the fitted covariances in the full tracker and leaves optical-flow covariance fixed.

The two outdoor videos swap calibration and evaluation roles. The Tello clip is scored with covariances fitted from both outdoor videos. A single in-flight detection is submitted every one or three frames and becomes available one or three frames later, equivalent to **33.3 ms or 100.0 ms** of simulated delay. A three-frame delay also reduces update frequency to 10 Hz. Each arm is scored against the current reference frame. These delays are replay settings. The measured CPU YOLO median of about 177 ms corresponds to 5.3 30-fps frames.

| Video | Delay | Latest YOLO box | Fixed Q and R | Calibrated Q and R | Calibrated − fixed, pp [95% CI] |
|---|---:|---:|---:|---:|---:|
| test1 | 1 frame | 72.9% | 79.8% | 77.1% | -2.7 [-7.1, +1.2] |
| test1 | 3 frames | 38.5% | 46.8% | 33.0% | -13.7 [-23.1, -3.1] |
| test2 | 1 frame | 88.0% | 93.9% | 90.9% | -3.0 [-6.3, -0.3] |
| test2 | 3 frames | 54.7% | 58.5% | 56.9% | -1.6 [-11.5, +7.7] |
| test3, indoor Tello | 1 frame | 59.6% | 66.1% | 65.1% | -0.9 [-7.1, +4.9] |
| test3, indoor Tello | 3 frames | 36.4% | 44.0% | 52.9% | +8.9 [-7.4, +28.2] |

The fixed tracker improved on the latest-box baseline in all six settings. Calibration reduced the score relative to fixed noise in five of six. The 95% interval excluded zero for two declines (test1 at three frames and test2 at one frame). Tello gained 8.9 percentage points at three frames, with an interval spanning zero.

Intervals use a paired 30-frame block bootstrap with 2,000 replicates. They quantify variation within these clips. The fit used 399 matched calibration frames from test1 and 822 from test2. The selected multipliers were 10–30× for Q and 22.4–50.9× for R. This experiment evaluates their joint effect.

[Tracking chart](tracking.png) · [Tracker metrics CSV](tracking.csv)

### 5.5 Q2 follow-up on YOLO detection and tracking

We add two same-frame operations to the frozen YOLOv8s checkpoint. **Box refinement** uses HOG from each candidate region and its normalized geometry as inputs to ridge regression. The model predicts offsets for the four box edges and keeps the original confidence. We fit on 476 matched YOLO boxes from a deterministic 502-image sample of release training. The 222 release validation images select the refiner and its correction strength. The validation rule first maximizes top-box F1 at IoU ≥ 0.50, then favors stricter overlap at IoU ≥ 0.75. **Mirror rescue** retries YOLO on a horizontal flip when no original box reaches 0.22 and maps fallback boxes back to the source image. This applies spatial box regression and test-time augmentation with the detector unchanged. [Girshick et al., box regression](https://arxiv.org/abs/1311.2524) · [Ultralytics prediction guide](https://docs.ultralytics.com/modes/predict/)

| Same-frame configuration | Success at IoU ≥ 0.50 | Success at IoU ≥ 0.75 | Precision at IoU ≥ 0.50 |
|---|---:|---:|---:|
| YOLOv8s | 81.9% | 65.1% | 95.8% |
| YOLOv8s + box refinement | 82.0% | 63.7% | 95.9% |
| YOLOv8s + mirror rescue | 85.5% | 67.0% | 95.6% |
| YOLOv8s + both add-ons | 85.6% | 65.4% | 95.7% |

Mirror rescue recovered 62 additional hits at IoU 0.50. Box refinement alone added 1 hit at IoU 0.50 and reduced stricter IoU 0.75 success. Mirror rescue alone had the highest IoU 0.75 success. All four rows use the same confidence threshold of 0.22 and the same 1,732 reference frames. The independent Q1 comparison selects detector thresholds on release validation. Mirror rescue ran on 363 of 1,893 decoded frames. Across all frames, the isolated mirror stage averaged 38.3 ms, including zero for frames without a retry. The original-candidate refinement stage took 1.02 ms at the median. These figures time the two added stages separately.

| Replay delay | YOLOv8s, latest box | YOLOv8s + fixed tracker | Both add-ons, latest box | Both add-ons + fixed tracker |
|---|---:|---:|---:|---:|
| 1 frame | 78.1% | 84.4% | 81.5% | 86.3% |
| 3 frames | 46.4% | 52.2% | 49.5% | 55.1% |


The two fixed-tracker arms differ only in the incoming detection stream. The schedule stays fixed even when a frame triggers another YOLO pass, so the replay isolates the effect of the boxes on current-frame tracking. The same test clips informed the decision to run this follow-up. Detection and tracking gains should be confirmed on an independent set. [Per-clip metrics and configuration details](../../../Experiments/PR_Course/final_1120/hybrid_report.json)

### 5.6 Vertical-motion subgroup

We use the absolute change in reference box-center y between consecutive annotated frames at 1080p30. This descriptive split uses 8 pixels per frame. The first frame and any pair with an unknown reference are excluded.

| Current-frame vertical travel | Pairs | Proposal baseline | Proposal + geometry | HOG–SVM + geometry | YOLOv8s |
|---|---:|---:|---:|---:|---:|
| Under 8 pixels | 922 | 9.9% (91/922) | 16.2% (149/922) | 24.1% (222/922) | 80.2% (739/922) |
| At least 8 pixels | 780 | 11.2% (87/780) | 12.4% (97/780) | 14.1% (110/780) | 75.5% (589/780) |


The tracking results below use the same faster-motion subgroup and the three-frame replay. Each row compares the same frames within one recording.

| Video | Pairs | Latest YOLO box | Fixed Q/R | Calibrated Q/R |
|---|---:|---:|---:|---:|
| test1 | 241 | 19.5% (47/241) | 44.8% (108/241) | 39.0% (94/241) |
| test2 | 338 | 14.5% (49/338) | 33.7% (114/338) | 39.3% (133/338) |
| test3 | 201 | 25.4% (51/201) | 46.3% (93/201) | 54.2% (109/201) |


The ratio of fast to slow image motion varies by clip. Box size, camera motion, and pseudo-label stability can also differ across the two groups. The analysis describes this benchmark and cannot estimate a causal effect of vertical motion.

## 6. Discussion

Plain HOG–SVM returned a matching candidate on 65.4% of scored frames before thresholding and localized 9.5% with its selected top box. A reranker can change which existing candidate wins. With the geometry prior, HOG–SVM recovered 19.3% overall and still scored zero on indoor Tello. The proposal detector with geometry improved in all three clips and met the 33.3 ms CPU budget on every timed sample. The prior favors sizes and positions seen in the released images, so it can hurt off-center and unusually small targets. The fixed tracker improved YOLO replay in six of six settings, which supports updating a delayed detector box with optical flow and state prediction on these recordings. Evidence for offline covariance calibration is weaker. Its fitted noise scales may generalize poorly across motion patterns or interact with the fixed flow covariance.

The released train and test imagery vary in the measured feature space. All three clip medians exceeded the release validation P95, and 121 of 128 test samples exceeded that threshold. That is enough to show a measurable appearance shift in this benchmark. Two recording settings cannot establish broad coverage across drone types, viewpoints, and environments.

## 7. Limitations

- The outdoor recordings share a courtyard. Frames from a clip are temporally dependent, and the paired bootstrap intervals estimate variation within those recordings.
- The audited release showed no exact or near raster matches at the chosen threshold. The checkpoint card lists test1 for regression. Earlier checkpoint lineage and edited or heavily cropped duplicates remain unverified.
- The references are fused detector pseudo-labels. Two negative validation images and unknown statuses on excluded test frames limit false-alarm conclusions.
- One CPU and one batch size establish the runtime comparison. A three-frame replay also changes detector update cadence, so it cannot isolate latency from observation rate.
- The extension compares complete pipelines. A controlled component-by-component ablation would be needed to measure the separate benefits of search scale, SVM, reranking, and refinement.

## 8. Conclusion and future work

The strongest traditional variant reached 19.3% frame success. The proposal detector with geometry reached 14.5% at 23.9 ms median CPU time. YOLOv8s led overall at 77.4%. Fixed Kalman tracking recovered localization under the tested replay delays. A next study should hold out entire recording sessions across multiple venues, label a reviewed subset including empty scenes, and vary update cadence independently of delay. Measuring actual capture-to-output time would connect the offline findings to the intended video application.

## References

1. [Dalal, N., & Triggs, B. (2005). Histograms of Oriented Gradients for Human Detection. CVPR.](https://doi.org/10.1109/CVPR.2005.177)
2. [Fisher, R. A. (1936). The Use of Multiple Measurements in Taxonomic Problems. Annals of Eugenics.](https://doi.org/10.1111/j.1469-1809.1936.tb02137.x)
3. [Belhumeur, P. N., Hespanha, J. P., & Kriegman, D. J. (1997). Eigenfaces vs. Fisherfaces. IEEE TPAMI.](https://doi.org/10.1109/34.598228)
4. [Anderson, T. W., & Olkin, I. (1985). Maximum-Likelihood Estimation of the Parameters of a Multivariate Normal Distribution. Linear Algebra and Its Applications.](https://www.sciencedirect.com/science/article/pii/0024379585900497)
5. [Hughes, G. F. (1968). On the Mean Accuracy of Statistical Pattern Recognizers. IEEE Transactions on Information Theory.](https://doi.org/10.1109/TIT.1968.1054102)
6. [Redmon, J., Divvala, S., Girshick, R., & Farhadi, A. (2016). You Only Look Once. CVPR.](https://arxiv.org/abs/1506.02640)
7. [Ultralytics. (2023). YOLOv8 model documentation.](https://docs.ultralytics.com/models/yolov8/)
8. [Lucas, B. D., & Kanade, T. (1981). An Iterative Image Registration Technique with an Application to Stereo Vision. IJCAI.](https://ijcai.org/proceedings/1981/127)
9. [Kalman, R. E. (1960). A New Approach to Linear Filtering and Prediction Problems. Journal of Basic Engineering.](https://doi.org/10.1115/1.3662552)
10. [Mehra, R. K. (1970). On the Identification of Variances and Adaptive Kalman Filtering. IEEE Transactions on Automatic Control.](https://doi.org/10.1109/TAC.1970.1099422)
11. [Liu, S., et al. (2024). Grounding DINO. ECCV.](https://arxiv.org/abs/2303.05499)

## Reproducibility and presentation

- [Reproduction steps](REPRODUCE.md)
- [Interactive slide deck](final_project_slides.html) · [Editable PowerPoint](Drone_Detection_and_Tracking_Final_Project.pptx)
- [Final detector and vertical-motion results](../../../Experiments/PR_Course/final_1120/geometry_report.json) · [Original benchmark and tracker results](../../../Experiments/PR_Course/final_1120/report.json)
