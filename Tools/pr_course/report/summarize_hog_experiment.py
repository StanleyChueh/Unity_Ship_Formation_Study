"""Write reviewable detector and tracker tables for the validated HOG experiment."""
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'Tools/pr_course/drone')]
import analyze as an


def main():
    exp=ROOT/'Experiments/PR_Course/hog_comparison'
    out=ROOT/'Documentation/PR_Course/hog_validated';out.mkdir(parents=True,exist_ok=True)
    r=json.loads((exp/'report.json').read_text())
    t=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/report.json').read_text())
    selected=r['selection']['selected_method'];cfg=r['selection']['methods'][selected]
    assert r['training']['sampling']['only_ok_frames_for_negatives'] is False
    rows=[]
    for v,methods in r['external'].items():
        for method,metrics in methods.items():rows.append(dict(video=v,method=method,**metrics))
    with (out/'detector_results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    track=[]
    for v in r['external']:
        for delay in (1,3):
            d=t['tracking'][f'yolo|L{delay}|{v}']
            track.append(dict(video=v,delay_frames=delay,delayed_yolo_success50=d['only']['success50'],
                              fitted_q_success50=d['learned']['success50'],
                              gain_pp=d['learned_vs_only']['gain_pp'],
                              ci95_low=d['learned_vs_only']['ci95'][0],ci95_high=d['learned_vs_only']['ci95'][1]))
    with (out/'tracker_results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(track[0]));w.writeheader();w.writerows(track)
    paths=[exp/'models.pkl',exp/'features.npz',exp/'selection.json',ROOT/'Tools/pr_course/zip_detector/SOURCE.json',
           ROOT/'Datasets/drone_dataset_v4/download_manifest.json',
           ROOT/'Experiments/PR_Course/matched_training/drone/report.json']
    for v in r['external']:
        paths.extend([exp/f'detections_{v}.json',ROOT/f'Experiments/PR_Course/drone/yolo_{v}.json',
                      ROOT/f'Experiments/PR_Course/drone/gt_dino_{v}.json',
                      ROOT/f'Experiments/PR_Course/matched_training/drone/detections_classic_{v}.json'])
        paths.extend([exp/f'detections_{m}_{v}.json' for m in ('hog_svm','hog_pca_svm')])
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    (out/'input_hashes.json').write_text(json.dumps(hashes,indent=2))
    features=np.load(exp/'features.npz')
    counts={k:int(len(features[k])) for k in features.files}
    lines=['# HOG detector comparison and separate tracking experiment','',
           '## Detector protocol','',
           '- The ZIP smoke-test results are not used as final evidence. The HOG candidates are trained anew on all 555 HF training images (553 boxes).',
           '- Training fits the scaler, PCA, classifier, and hard-negative miner. The 117 HF validation images select classifier settings, detector settings and the operating threshold.',
           '- Tested families: HOG+SVM, HOG+PCA+SVM, HOG+PCA+Gaussian Bayes. PCA dimensions: 32, 64 and 128. Selection uses full-image validation AP50, with AP75 as a tie-breaker.',
           '- The selected model is frozen before evaluating testv4, IMG_7888 and Tello IMG_7923. No external test score chooses a model or threshold.',
           '- Same training images as the existing YOLO experiment, according to the user. Existing YOLO prediction caches are reused unchanged. Neither original external video is used in detector training.',
           '- HOG uses 96x48 windows, 1980 features, 12.5% context padding, multiple scales and box aspect ratios 1.6, 2.2 and 3.2. Training adds flips, jitter, dense positive windows and hard negatives.',
           '- Supported ZIP sampling adaptation: only_ok_frames_for_negatives=false. All annotated training frames may supply negatives, as in the previous shared-data baseline.',
           '- The earlier detector uses grayscale/gradient magnitude, Fisher proposals and PCA/Gaussian Bayes. Its existing predictions are retained as a reference baseline.',
           '- No tracking or artificial delay enters any detector score. The same evaluator and annotations score all three methods.',
           '',f'Selected: **{selected}**, parameters `{cfg["classifier"]}`; NMS IoU {cfg["nms_iou"]}; stride {cfg["stride_cells"]}; scale subsampling {cfg["level_subsample"]}; Bayes log-score threshold {cfg["threshold"]:.5f}.',
           '',f'Training feature counts: `{counts}`.','',
           '## Validation selection','',
           '| Candidate | AP50 | AP75 | F1 at selected detection threshold |','|---|---:|---:|---:|']
    for name,d in r['selection']['methods'].items():lines.append(f'| {name} | {d["val_AP50"]:.2f}% | {d["val_AP75"]:.2f}% | {d["val_F1"]:.2f}% |')
    lines+=['','## External detector results','',
            '| Video | Method | Annotated frames | Same-image top-box success | AP50 | mAP50–95 |',
            '|---|---|---:|---:|---:|---:|']
    labels={'hog':'HOG+PCA+Bayes (validation winner)','old_classic':'Earlier Fisher baseline',
            'hog_svm':'HOG+SVM','hog_pca_svm':'HOG+PCA+SVM','yolo':'YOLOv8'}
    for row in rows:lines.append(f'| {row["video"]} | {labels[row["method"]]} | {row["n"]} | {row["success50"]:.2f}% | {row["ap50"]:.2f}% | {row["map50_95"]:.2f}% |')
    old=sum(r['external'][v]['old_classic']['success50'] for v in ('testv4','img7888'))/2
    hog=sum(r['external'][v]['hog']['success50'] for v in ('testv4','img7888'))/2
    yolo=sum(r['external'][v]['yolo']['success50'] for v in ('testv4','img7888'))/2
    svm=sum(r['external'][v]['hog_svm']['success50'] for v in ('testv4','img7888'))/2
    lines+=['',f'Equal-video outdoor mean same-image success: earlier baseline **{old:.2f}%**, validation-selected HOG+PCA+Bayes **{hog:.2f}%**, YOLO **{yolo:.2f}%**.',
            '',f'The predefined HOG+SVM baseline reaches **{svm:.2f}%** outdoor mean success. Both SVM variants improve top-box success over the earlier detector on all three external videos. PCA+SVM is stronger on Tello. The deck shows HOG+SVM in the main top-box chart and all three HOG families in the AP50 table; no model is retuned using test scores.',
            '', 'The validation-selected Bayes model improves testv4, but its top-box success is worse than the earlier baseline on IMG_7888 and Tello. Its gains are not consistent across videos. The two SVM families are also reported using their already frozen validation settings, without retuning on external images.',
            '', 'Top-box success evaluates the highest-scoring accepted box at IoU >= 0.5. AP50 ranks all returned detections and penalises extra false positives. These metrics are different.',
            '', '## Separate tracker experiment','',
            'These completed results are reused unchanged. They compare the latest delayed YOLO box with optical-flow/Kalman tracking using a fitted Q scale. The newly trained HOG detector does not feed this tracker comparison.',
            '', '| Video | Delay | Delayed YOLO | YOLO + fitted Q | Gain | 95% block-bootstrap interval |',
            '|---|---:|---:|---:|---:|---|']
    for d in track:lines.append(f'| {d["video"]} | {d["delay_frames"]} frames | {d["delayed_yolo_success50"]:.2f}% | {d["fitted_q_success50"]:.2f}% | {d["gain_pp"]:+.2f} pp | [{d["ci95_low"]:+.2f}, {d["ci95_high"]:+.2f}] pp |')
    lines+=['','## Limits on interpretation','',
            '- HF validation neighbours training frames, so validation is optimistic. The external videos provide the generalisation test.',
            '- The HOG upgrade changes features, proposal geometry, augmentation and validation tuning together. It is a pipeline comparison, not an ablation attributing the gain to HOG alone.',
            '- Reference boxes are fused automatic annotations. Only annotated frames are scored; these are not exhaustive manually verified labels.',
            '- YOLO pretraining, augmentation and architecture differ. Sharing task-specific images does not eliminate those differences.',
            '- Traditional detector scores are Bayes log-posterior ratios; YOLO uses confidence scores. Each uses its stated operating threshold. AP50 supplements the threshold-specific top-box metric.',
            '- Tracker success evaluates the current video frame with delayed measurements. It must not be presented as detector-only accuracy.',
            '- The one-frame IMG_7888 tracker gain has a confidence interval spanning zero. All three-frame Q fits reach the search-grid limit of 1000.',
            '', '## Reproduction','', '```bash',
            'PYTHONPATH=/tmp/pr-hog-deps OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/evaluate_zip_hog.py --workers 6',
            'PYTHONPATH=/tmp/pr-hog-deps OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python Tools/pr_course/evaluate_hog_svm_variants.py',
            'python Tools/pr_course/report/hog_examples.py',
            'PYTHONPATH=/tmp/pr-slide-deps python3 Tools/pr_course/report/build_hog_results_deck.py',
            '```','',
            'The experimental Python environment needs OpenCV, NumPy, SciPy, scikit-image, scikit-learn, joblib, PyYAML and threadpoolctl. The slide editor additionally needs lxml and openpyxl. These packages were placed in temporary dependency folders without modifying the existing environment.',
            '', 'The HOG dense/crop feature alignment and the compiled scoring paths for all three classifier families were numerically checked before evaluation. Source and input checksums accompany this report.']
    (out/'EXPERIMENT_REPORT.md').write_text('\n'.join(lines)+'\n')
    print('Written',out/'EXPERIMENT_REPORT.md')


if __name__=='__main__':main()
