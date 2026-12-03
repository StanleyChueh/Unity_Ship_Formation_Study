# Proposal deck → final presentation: page-by-page changes

Source: `PR_Final_Project.pdf` (9 pages; the footer numbers 2/8 … 8/8 skip the cover).
"P#" below is the PDF page number. Every file named here is in this folder.

Final order (19 pages): P1 · P2 · P3 · P4 · P5 · P6 · N1 · N2 · N3 · N4 · N5 · N6 · N7 · N8 · N9 · N10 · N11 · N12 · P9

| # | Page | Action |
|---|---|---|
| 1 | P1 Cover | Modify text |
| 2 | P2 Team | Keep (optionally add roles from P7) |
| 3 | P3 Problem | Modify Q2 text, optionally swap image for GIF |
| 4 | P4 Related work | Keep |
| 5 | P5 Pipeline | Modify Q2 half of the diagram |
| 6 | P6 Setup | Modify 3 rows, add 1 row |
| 7 | N1 Training data | **Add** |
| 8 | N2 Test clips | **Add** |
| 9 | N3 Dataset shift | **Add** |
| 10 | N4 Q1 results | **Add** |
| 11 | N5 Q1 example | **Add** |
| 12 | N6 Q1 why it fails | **Add** |
| 13 | N7 Q1 CPU time | **Add** |
| 14 | N8 Q2 rescue method | **Add** |
| 15 | N9 Q2 detection result | **Add** |
| 16 | N10 Q2 tracking result | **Add** |
| 17 | N11 Q2 MLE Kalman | **Add** |
| 18 | N12 Conclusion + limitations | **Add** (replaces P8) |
| 19 | P9 Q&A | Modify label |
| – | P7 Schedule | **Remove** |
| – | P8 Deliverables | **Remove** |

---

## P1 Cover — modify
- `PATTERN RECOGNITION · FINAL PROJECT Proposal` → `PATTERN RECOGNITION · FINAL PROJECT`
- Subtitle `Drone video · YOLOv8 vs. a detector built from course methods` →
  `Drone video · a course-method detector vs. YOLOv8s, and course methods that improve YOLOv8s`

## P2 Team — keep
If you remove P7, you can move the roles here under each name. P7 spells 許庭瑋 as 許庭緯; use 許庭瑋.

## P3 Problem description — modify
- Q2 subtitle `YOLOv8 vs. YOLOv8 + MLE-learned tracker` →
  `YOLOv8s alone vs. YOLOv8s + traditional add-ons (HOG–Bayes rescue, optical flow + Kalman)`
- Optional: replace the still image with `Problem_test2_motion.gif` (drone moving up and down, with reference box).

## P4 Related work — keep
All cited methods are still used. Mehra (Kalman Q, R from innovations) now supports the MLE result on N11.

## P5 Two comparisons on one pipeline — modify the Q2 half
- Between the YOLOv8s box and the tracker, add a box (green outline, like the tracker boxes):
  `HOG–Bayes rescue` / `only when YOLO's best score < 0.22`
- Tracker box 1: `Fixed Q, R` / `newest box as is` → `Optical flow + Kalman` / `original hand-tuned Q, R`
- Tracker box 2: `MLE-learned Q, R` / `fitted from training data` → keep title, subtitle `fitted on the other videos`
- Add a small gray box above the tracker boxes: `Latest box only (baseline)`
- `Comparison 2: keep YOLOv8, change the tracker: hand-tuned vs. MLE-learned (Q2)` →
  `Comparison 2: keep YOLOv8s, add traditional methods before tracking (rescue) and in tracking (flow + Kalman) (Q2)`

## P6 Experimental setup — modify
| Row | Replace with |
|---|---|
| Data | `3 test videos, 1080p, 30 fps: 2 outdoor courtyard (594, 932 frames) + 1 indoor Tello (367 frames). Training: 1,004 released images; validation: 222.` |
| Ground truth | `Grounding DINO boxes fused per frame (YOLO not used). 1,732 frames scored; 161 frames without a usable box excluded.` Keep "checked by eye" only if the team really did that check. |
| Train / test | `Detectors: train on released images, pick threshold on validation, test on all 3 videos. Rescue and Kalman Q, R: fit on 2 videos, test on the 3rd.` |
| Score | `Box success (top box IoU ≥ 0.5), AP50, precision / F1, CPU time (median, 95th percentile)` |
| **New row** Delay | `YOLO result arrives 1 or 3 frames late (33 / 100 ms); score the current frame` |

## N1 Training data — add after P6
- Title: `What the detectors trained on`
- Images, in one row: `Data_train_outdoor.jpg`, `Data_train_phone.jpg`, `Data_train_drone_camera.jpg`, `Data_train_background.jpg`
  Captions: Outdoor recording · Portrait phone photo · Drone-camera positive · Background frame
- Table (Insert → Table, 3 × 5):

| Source group | Train | Validation |
|---|---:|---:|
| Outdoor recordings and phone photos | 565 | 119 |
| Drone-camera positives | 390 | 101 |
| Drone-camera backgrounds | 49 | 2 |
| **Total** | **1,004** | **222** |

- Footnote: `Published images by Tingwei-0213 · CC BY 4.0. Green boxes are release annotations.`

## N2 Test clips — add
- Title: `Three test clips, two settings`
- GIFs side by side: `Data_test1_clip.gif`, `Data_test2_clip.gif`, `Data_test3_clip.gif`
  Captions: test1 · outdoor courtyard, 594 frames / test2 · outdoor courtyard, 932 frames / test3 · indoor Tello, 367 frames
- Callout: `Release audit: 0 exact or near-duplicate frames between test videos and released images (correlation ≥ 0.96).`
- Footnote: `test1 and test2 share a courtyard. The YOLO checkpoint card lists test1 as a regression clip.`

## N3 Dataset shift — add
- Title: `How different are the test clips?` · subtitle `HOG → PCA → distance to five training neighbors`
- Image: `Data_dataset_shift_HOG_PCA.png` (left, about 2/3 width)
- Right side, big number: `121 of 128` + `test samples are farther from training than 95% of validation samples`
- Footnote: `One frame every 15. Validation shares recordings with training, so it looks easier than the test videos.`

## N4 Q1 results — add
- Title: `Q1 · YOLOv8s localizes the drone far more often`
- Chart: `Q1_01_box_success_by_clip.png`
- Right side: big `10.6%` (orange) vs `77.4%` (blue), label `pooled box success`
- Optional second chart on the same or next page: `Q1_02_three_metrics.png` (box success, AP50, precision)
- Footnote: `Success = top box IoU ≥ 0.50 on the same 1,732 frames. Thresholds chosen on release validation.`

## N5 Q1 example — add
- Title: `What a detector miss looks like`
- `Q1_06_detection_demo.gif` (plays in Google Slides). For a real video instead, upload `Q1_06_detection_demo.mp4` to Google Drive, then Insert → Video → Google Drive.
- Caption: `Left: traditional · Right: YOLOv8s · green = reference, blue = prediction · wall false positive at 0:03`

## N6 Q1 why the traditional detector fails — add
- Title: `It finds the drone but ranks it wrong`
- Chart: `Q1_04_found_vs_ranked.png`
- Text: `A correct box is among its outputs on 76.3% of frames, but it is ranked first on only 10.6%. The Gaussian Bayes score, not the HOG scan, is the weak step.`
- Optional second chart: `Q1_05_validation_vs_test.png` + `Validation 50.0% → test 10.6%: thresholds tuned on familiar footage do not transfer.`

## N7 Q1 CPU time — add
- Title: `Traditional detection is 8× faster on CPU`
- Chart: `Q1_03_cpu_time.png`
- Text: `21.5 ms vs. 177.4 ms median. Traditional meets 30 fps on 100% of frames, YOLOv8s on 0%.`

## N8 Q2 method: HOG–Bayes rescue — add
- Title: `Q2 · Rescuing YOLO's low-confidence boxes`
- Image: `Q2_04_rescue_example.jpg` (top or left)
- Text:
  - `When YOLOv8s has no box above 0.22, re-score its own lower-confidence boxes.`
  - `Features: YOLO score · HOG → PCA → Gaussian log-likelihood ratio (Q1 model) · distance and size change from the last accepted box`
  - `Two-class Gaussian Bayes classifier (MLE mean and covariance), threshold chosen by F1`
  - `Fit on 2 videos, test on the 3rd. No second YOLO pass.`
- Footnote: `Ch. 2 Bayes decision · Ch. 3-1 Gaussian MLE · Ch. 3-2 PCA`

## N9 Q2 detection result — add
- Title: `The rescue adds +5.0 pp at 2 ms`
- Chart: `Q2_01_rescue_ablation.png`
- Text: `81.9% → 87.0% box success (95% CI +2.7 to +7.6 pp), F1 0.883 → 0.907. Lowering YOLO's threshold alone does not raise F1, so the gain comes from the HOG and temporal cues. Cost: 2.0 ms median on the 19% of frames where it runs.`
- Footnote: `Q2 uses YOLO's deployment threshold 0.22 (81.9%); Q1 used the validation-selected 0.52 (77.4%).`

## N10 Q2 tracking result — add
- Title: `Traditional tracking under detector delay`
- Chart: `Q2_02_tracking_2x2.png`
- Text:
  - `Rescue alone: +4.6 pp (1 frame) and +2.5 pp (3 frames), and the best F1 at 1 frame (0.863).`
  - `Optical flow + Kalman: about +6 pp box success, but it always outputs a box, so precision drops and F1 at 1 frame stays flat.`
  - `Together: no extra gain. The tracker already bridges the frames the rescue fixes.`
- Optional: add `Q2_05_tracking_demo.gif` on its own page after this one.

## N11 Q2 MLE-learned Kalman — add (keeps the proposal's original Q2 honest)
- Title: `MLE-learned Q, R did not beat the hand-tuned values`
- Chart: `Q2_03_fixed_vs_mle_kalman.png`
- Text:
  - `The fit was worse in 5 of 6 clip-delay settings; best case test3 at 3 frames (+8.9 pp, not significant).`
  - `Why: Q, R were fitted on a detector-only Kalman filter, but the tracker also fuses optical flow with fixed noise. Learned R is 22–51× larger, so the fitted tracker trusts flow 45–100× more than YOLO and drifts.`
  - `MLE gives better-calibrated noise, not more accurate boxes.`

## N12 Conclusion and limitations — add (replaces P8)
- Title: `Takeaways`
- Q1: `Traditional HOG–LDA–PCA–Bayes cannot replace YOLOv8s: 10.6% vs. 77.4% box success. It is 8× faster and finds the drone, but ranks it wrong.`
- Q2: `Traditional methods can improve YOLOv8s: the HOG–Bayes rescue adds +5.0 pp; optical flow + Kalman adds about +6 pp under delay. MLE-learned noise did not help.`
- Limitations (small text): `3 videos in 2 settings · pseudo-labels from Grounding DINO · one CPU · rescue and Kalman fitted on the other test videos (leave-one-out)`

## P7 Working schedule — remove
This was proposal-only. To keep the roles, move them to P2.

## P8 Expected deliverables — remove
Replaced by N12.

## P9 Q&A — modify
`Final Proposal Q&A` → `Q&A`. Update the page footers (x/8 → x/18) or delete them.
