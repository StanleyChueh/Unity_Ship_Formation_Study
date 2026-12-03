"""Build the Q1 deck restricted to test1 and test2 (the two outdoor courtyard clips).

Reads q1_detection_slides.html (from build_q1_deck.py) and writes q1_detection_slides_test1_test2.html.
Pooled numbers are recomputed from per-clip counts, CPU time is filtered to the two clips' timed
frames in latency_geometry.json, and the dataset-shift figure comes from
slide_assets_test1_test2/Data_dataset_shift_HOG_PCA.png (make_slide_assets.py --clips test1 test2).
"""
import base64
import json
from pathlib import Path
import re

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / "Documentation/PR_Course/final_1120"
SOURCE = FOLDER / "q1_detection_slides.html"
TARGET = FOLDER / "q1_detection_slides_test1_test2.html"
TIMING = ROOT / "Experiments/PR_Course/final_1120/latency_geometry.json"
SHIFT = FOLDER / "slide_assets_test1_test2"
CLIPS = ("test1", "test2")
ALIAS = {"test1": "testv4", "test2": "img7888"}
DECODED = {"test1": 594, "test2": 932}


def replace(html, old, new, count=1):
    found = html.count(old)
    if found != count:
        raise ValueError(f"Expected {count} occurrence(s), found {found}: {old[:90]!r}")
    return html.replace(old, new)


def restrict(data):
    data["videos"] = {c: data["videos"][c] for c in CLIPS}
    for k in ("traditional", "yolo"):
        rows = [data["videos"][c][k] for c in CLIPS]
        tp, fp, fn = (sum(r[key] for r in rows) for key in ("tp", "fp", "fn"))
        hits = sum(round(r["candidate_recall50"] * (r["tp"] + r["fn"])) for r in rows)
        data["pooled"][k] = dict(tp=tp, fp=fp, fn=fn, candidate_hits=hits, precision=tp / (tp + fp),
                                 success50=tp / (tp + fn), f1=2 * tp / (2 * tp + fp + fn),
                                 candidate_recall50=hits / (tp + fn))
    samples = json.loads(TIMING.read_text())["samples"]
    for k in ("traditional", "yolo"):
        wall = np.array([s["wall_ms"] for s in samples if s["method"] == k and s["video"] in ALIAS.values()])
        data["latency"][k] = dict(n=len(wall), mean_ms=float(wall.mean()), p50_ms=float(np.median(wall)),
                                  p95_ms=float(np.percentile(wall, 95)), fps=float(1000 / wall.mean()),
                                  within_30fps=float((wall <= 1000 / 30).mean()))
    shift = data["data_variation"]
    shift["summary"].pop("test3", None)
    for row in shift["sensitivity_median_distances"].values():
        row.pop("test3", None)
    data["overlap_audit"]["test_videos"].pop("test3", None)
    data.pop("tracking", None)
    data.pop("tracking_pooled", None)
    data["clips"] = list(CLIPS)
    return data


def build():
    html = SOURCE.read_text()
    block = re.search(r'(<script type="application/json" id="metrics">)(.*?)(</script>)', html, flags=re.S)
    data = restrict(json.loads(block.group(2)))
    html = html[:block.start(2)] + json.dumps(data, separators=(",", ":")) + html[block.end(2):]

    P, L, V = data["pooled"], data["latency"], data["validation"]
    n = P["yolo"]["tp"] + P["yolo"]["fn"]
    missing = sum(DECODED.values()) - n
    shift = data["data_variation"]["summary"]
    above = sum(shift[c]["count_above_validation_p95"] for c in CLIPS)
    samples = sum(shift[c]["hog_samples"] for c in CLIPS)
    pct = lambda v: f"{100 * v:.1f}%"

    html = replace(html, "<title>Drone Detection Comparison</title>", "<title>Drone Detection: Two Clips</title>")
    # Protocol slide.
    html = replace(html, '<strong>1,732</strong><p>Scored frames from three clips<br>',
                   f'<strong>{n:,}</strong><p>Scored frames from two clips<br>')
    html = replace(html, "161 frames lack a usable reference.", f"{missing} frames lack a usable reference.")
    # Test clips slide: drop the test3 figure, two columns.
    html, dropped = re.subn(r'<figure><video[^>]*aria-label="test3 indoor Tello preview">.*?</figure>\s*', "", html, count=1, flags=re.S)
    if not dropped:
        raise ValueError("test3 figure not found")
    html = replace(html, '<h2 id="title-tests">Three test clips, two settings</h2>', '<h2 id="title-tests">Two outdoor test clips</h2>')
    html = replace(html, '<div class="test-grid">', '<div class="test-grid two-clips">')
    html = replace(html, "</style>", ".test-grid.two-clips {grid-template-columns:repeat(2,minmax(0,1fr))}\n"
                   "@media (max-width:720px) and (max-aspect-ratio:4/3) {.test-grid.two-clips {grid-template-columns:1fr}}\n</style>")
    # Dataset shift slide: two-clip figure and counts.
    figure = base64.b64encode((SHIFT / "Data_dataset_shift_HOG_PCA.png").read_bytes()).decode()
    html, swapped = re.subn(r'(<img class="chart-image" src=")data:image/[a-z]+;base64,[A-Za-z0-9+/=]+(")',
                            lambda m: m.group(1) + "data:image/png;base64," + figure + m.group(2), html, count=1)
    if not swapped:
        raise ValueError("Dataset-shift image not found")
    html = replace(html, "higher five-neighbor distances on all three test clips", "higher five-neighbor distances on both test clips")
    html = replace(html, '<strong>121</strong><span>of 128</span>', f'<strong>{above}</strong><span>of {samples}</span>')
    html = replace(html, "Appearance shift across two settings.", "Both clips sit far from the released training images.")
    # Static result text (charts and stat pairs are drawn from the metrics by script).
    html = replace(html, 'id="traditional-score">10.6%', f'id="traditional-score">{pct(P["traditional"]["success50"])}')
    html = replace(html, 'id="yolo-score">77.4%', f'id="yolo-score">{pct(P["yolo"]["success50"])}')
    html = replace(html, '<strong class="traditional">100.0%</strong>', f'<strong class="traditional">{pct(L["traditional"]["within_30fps"])}</strong>')
    html = replace(html, '<strong class="yolo">0.0%</strong>', f'<strong class="yolo">{pct(L["yolo"]["within_30fps"])}</strong>')
    html = replace(html, "Intel Core 7 240H · 144 timed samples per method", f"Intel Core 7 240H · {L['yolo']['n']} timed samples per method")
    # Limitations and conclusion.
    html = replace(html, "<li><strong>3 clips, 2 settings</strong><span>Two outdoor clips share a courtyard.</span></li>",
                   "<li><strong>2 clips, 1 setting</strong><span>Both outdoor clips were filmed in the same courtyard.</span></li>")
    html = replace(html, '<p class="key-result"><strong>77.4%</strong> vs. 10.6%</p>',
                   f'<p class="key-result"><strong>{pct(P["yolo"]["success50"])}</strong> vs. {pct(P["traditional"]["success50"])}</p>')
    html = replace(html, "Box success at IoU ≥ 0.50 on the same 1,732 frames.", f"Box success at IoU ≥ 0.50 on the same {n:,} frames.")
    html = replace(html, '<p class="key-result"><strong>21 ms</strong> vs. 177 ms median</p>',
                   f'<p class="key-result"><strong>{L["traditional"]["p50_ms"]:.0f} ms</strong> vs. {L["yolo"]["p50_ms"]:.0f} ms median</p>')
    html = replace(html, "It proposes a correct box on 76% of frames but ranks it first on only 10.6%.",
                   f"It proposes a correct box on {100 * P['traditional']['candidate_recall50']:.0f}% of frames "
                   f"but ranks it first on only {pct(P['traditional']['success50'])}.")
    html = replace(html, 'download="drone-detection-q1-data.json"', 'download="drone-detection-q1-test1-test2-data.json"')

    text = re.sub(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]+", "", html)
    text = re.sub(r'<script type="application/json" id="metrics">.*?</script>', "", text, flags=re.S)
    for leftover in ("test3", "Tello", "1,732", "three test clips", "Three test clips"):
        if leftover in text:
            raise ValueError(f"Three-clip content left: {leftover}")
    TARGET.write_text(html)
    print(f"Wrote {TARGET}")
    print(json.dumps(dict(frames=n, missing=missing, shift=f"{above} of {samples}",
                          success={k: round(P[k]["success50"], 4) for k in P},
                          candidate={k: round(P[k]["candidate_recall50"], 4) for k in P},
                          validation_drop={k: round(V[k]["success50"] - P[k]["success50"], 4) for k in P},
                          timing={k: (round(L[k]["p50_ms"], 1), round(L[k]["p95_ms"], 1), L[k]["within_30fps"]) for k in L}), indent=1))


if __name__ == "__main__":
    build()
