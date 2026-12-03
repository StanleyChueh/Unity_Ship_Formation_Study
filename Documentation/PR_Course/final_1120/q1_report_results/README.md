# Q1 detector comparison

The 2026-12-03 rerun follows pages 7 and 11–14 of the supplied **PR_Final_Project (3).pdf**. The two methods are HOG → Fisher LDA → PCA → Gaussian Bayes and the supplied frozen YOLOv8s checkpoint `1120best.pt`.

## Slide-ready material

- [Slide chart · AP50 by clip and median time (PNG)](q1_comparison.png)
- [test1 · detection still (PNG)](test1_detection_still.png)
- [test2 · detection still (PNG)](test2_detection_still.png)
- [Q2 · tracking replay with fixed Kalman and optical flow (MP4)](../slide_assets_test1_test2/Q2_tracking_replay.mp4)
- [test1 · side-by-side (MP4)](test1_traditional_vs_yolo.mp4)
- [test2 · side-by-side (MP4)](test2_traditional_vs_yolo.mp4)
- [Detection metrics (CSV)](q1_metrics.csv) · [Full results (JSON)](q1_results.json)

Each video is 8 seconds, 1280 × 400, and 30 fps. It shows source frames 92–331 in sync, with a title above each panel. Green boxes are fused Grounding DINO references. Blue boxes are the detector’s accepted top prediction. The examples illustrate behavior and the table summarizes the full clips.

## Detection results

| Clip | Scored / total | Detector | Precision | Box success / recall | AP50 |
|---|---:|---|---:|---:|---:|
| test1 | 524 / 594 | Traditional | 12.7% | 9.7% | 7.4% |
| test1 | 524 / 594 | YOLOv8s | 100.0% | 72.3% | 83.0% |
| test2 | 881 / 932 | Traditional | 16.6% | 10.3% | 8.2% |
| test2 | 881 / 932 | YOLOv8s | 98.7% | 88.8% | 95.8% |
| Pooled | 1,405 / 1,526 | Traditional | 15.0% | 10.1% | 7.6% |
| Pooled | 1,405 / 1,526 | YOLOv8s | 99.1% | 82.6% | 90.9% |

Top-box success is the share of annotated frames where the highest-scoring accepted box reaches IoU ≥ 0.50. Recall equals success in this single-target test. Precision is conditional on the 1,405 frames with usable references. The other 121 frames have unknown target status. Pooled AP50 ranks returned boxes across both clips.

## Detector timing

| Detector and device | Median | 95th percentile | Within 33.3 ms |
|---|---:|---:|---:|
| Traditional, CPU | 26.0 ms | 29.2 ms | 99.0% |
| YOLOv8s, CPU | 180.0 ms | 209.3 ms | 0.0% |
| YOLOv8s, NVIDIA GeForce RTX 5050 Laptop GPU | 9.6 ms | 11.4 ms | 100.0% |

The CPU comparison uses the same 48 decoded frames in two passes, for 96 samples per method. The measurement includes detector preprocessing, inference, and postprocessing. The CPU was Intel(R) Core(TM) 7 240H with affinity [0, 2, 4, 6] and four configured threads.

The CUDA timing uses the same YOLOv8s checkpoint and 960-pixel inference size, one frame per batch, and synchronized wall time on the same 96 samples. GPU hardware was NVIDIA GeForce RTX 5050 Laptop GPU with 7.5 GiB visible to PyTorch. [GPU timing samples](../../../../Experiments/PR_Course/final_1120/q1_report3/run/latency_gpu.json)


## What to say on the slide

- YOLOv8s localized **82.6%** of scored frames. The traditional detector localized **10.1%**.
- The traditional detector had lower median CPU time. Its returned candidates contained at least one matching box on **74.4%** of frames before the top-box cutoff and selection.
- On the RTX 5050, YOLOv8s took **9.6 ms** at the median. **100.0%** of timed GPU samples met the 33.3 ms budget.
- The two clips share one outdoor courtyard. They support a comparison on these recordings.

## Reproduction and continuation

The existing fitted traditional model uses the published training split. This run regenerated detector predictions for the 222 release validation images and both benchmark clips. Validation top-box F1 selected log odds **7.430** and YOLO confidence **0.521**. Both cutoffs stayed frozen for the test clips. Timing was rerun on the two-clip scope. [Raw runs and scripts](../../../../Experiments/PR_Course/final_1120/q1_report3/)

> On the Q1 slide, show the comparison chart and use the paired stills to illustrate a miss on test1 and a correct match from both methods on test2. Use the Q2 replay to show how the boxes move across frames. The replay repeats a short test2 segment with a three-frame delay.
