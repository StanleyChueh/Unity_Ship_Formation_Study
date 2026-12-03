"""Build a Q1-only (traditional detector vs. YOLOv8s) deck from the full final-project deck.

Reads Documentation/PR_Course/final_1120/final_project_slides.html and writes q1_detection_slides.html
next to it. Q2 slides are removed, and two Q1 diagnosis slides are added from the embedded metrics:
validation vs. test success, and correct-candidate recall vs. top-box success.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / "Documentation/PR_Course/final_1120"
SOURCE = FOLDER / "final_project_slides.html"
TARGET = FOLDER / "q1_detection_slides.html"


def replace(html, old, new, count=1):
    found = html.count(old)
    if found != count:
        raise ValueError(f"Expected {count} occurrence(s), found {found}: {old[:80]!r}")
    return html.replace(old, new)


def drop_slide(html, slide_id, next_id):
    start = html.index(f'<section class="slide" id="{slide_id}"')
    end = html.index(f'<section class="slide', start + 10)
    if f'id="{next_id}"' not in html[end:end + 80]:
        raise ValueError(f"Unexpected slide after {slide_id}")
    return html[:start] + html[end:]


VALIDATION_SLIDE = """<section class="slide" id="transfer" data-title="Validation vs. test" aria-labelledby="title-transfer" hidden>
      <header class="slide-title"><p class="overline">Q1 · Diagnosis</p><h2 id="title-transfer">Validation scores did not carry over to the test clips</h2></header>
      <div class="legend"><span><i class="traditional"></i>Traditional</span><span><i class="yolo"></i>YOLOv8s</span></div>
      <div class="two-col result-layout">
        <div class="meter-chart" id="transfer-chart" role="region" aria-label="Box success on release validation and on the test clips"></div>
        <div class="stat-pair ruled">
          <p class="tag">Drop from validation to test</p>
          <div><strong class="traditional" id="transfer-traditional"></strong><span>Traditional</span></div>
          <div><strong class="yolo" id="transfer-yolo"></strong><span>YOLOv8s</span></div>
        </div>
      </div>
      <p class="foot">Validation shares recordings with training. Each threshold was chosen there, so it is tuned to familiar footage.</p>
    </section>
    """

RANKING_SLIDE = """<section class="slide" id="ranking" data-title="Where the traditional detector fails" aria-labelledby="title-ranking" hidden>
      <header class="slide-title"><p class="overline">Q1 · Diagnosis</p><h2 id="title-ranking">The traditional detector finds the drone but ranks it wrong</h2></header>
      <div class="legend"><span><i class="traditional"></i>Traditional</span><span><i class="yolo"></i>YOLOv8s</span></div>
      <div class="two-col result-layout">
        <div class="meter-chart" id="ranking-chart" role="region" aria-label="Share of frames with a correct candidate and with a correct top box"></div>
        <div class="stat-pair ruled">
          <p class="tag">Correct box found but not ranked first</p>
          <div><strong class="traditional" id="ranking-traditional"></strong><span>Traditional</span></div>
          <div><strong class="yolo" id="ranking-yolo"></strong><span>YOLOv8s</span></div>
        </div>
      </div>
      <p class="foot">Any box: some output box has IoU ≥ 0.50 with the reference. Top box: the highest-scoring accepted box does.</p>
    </section>
    """

TRAINING_CSS = """
.train-groups {display:grid; grid-template-columns:1.55fr 1fr 1fr; gap:1.6cqw; align-items:stretch}
.train-group {display:flex; flex-direction:column; gap:.75cqw; padding:1.1cqw; border:1px solid var(--line); border-radius:8px; background:#fbfdfe}
.train-group.negative {background:#f6f7f9; border-style:dashed}
.train-imgs {display:grid; grid-template-columns:1fr; gap:.7cqw}
.train-imgs.pair {grid-template-columns:1.6fr 1fr}
.train-imgs img {display:block; width:100%; height:15.5cqw; object-fit:contain; background:#eef3f6; border-radius:5px}
.train-group h3 {font-size:clamp(15px,1.6cqw,23px); line-height:1.2}
.train-label {font:650 clamp(11px,1.12cqw,16px)/1.3 var(--mono); color:var(--lime)}
.train-group.negative .train-label {color:#8a5a1c}
.train-counts {display:flex; gap:2.2cqw; margin-top:auto; padding-top:.6cqw; border-top:1px solid var(--line)}
.train-counts div {display:grid}
.train-counts dt {font-size:clamp(11px,1.1cqw,15px); color:var(--muted)}
.train-counts dd {margin:0; font-size:clamp(20px,2.4cqw,34px); font-weight:750; font-variant-numeric:tabular-nums; color:var(--ink)}
.train-total {font-size:clamp(14px,1.45cqw,21px); color:var(--muted)}
.train-total strong {color:var(--ink)}
@media (max-width:720px) and (max-aspect-ratio:4/3) {
  .train-groups {grid-template-columns:1fr; gap:12px}
  .train-imgs img {height:38vw}
}
"""


def training_slide(html):
    """One card per source group, so each picture sits next to its own row of counts."""
    start = html.index('<section class="slide" id="training"')
    end = html.index("</section>", start) + len("</section>")
    old = html[start:end]
    sources = re.findall(r'<img src="(data:image/[a-z]+;base64,[A-Za-z0-9+/=]+)"', old)
    if len(sources) != 4:
        raise ValueError(f"Expected 4 training images, found {len(sources)}")
    outdoor, phone, positive, background = sources

    def card(images, title, label, train, val, extra=""):
        pictures = "".join(f'<img src="{src}" alt="{alt}">' for src, alt in images)
        pair = " pair" if len(images) > 1 else ""
        return (f'<section class="train-group{extra}"><div class="train-imgs{pair}">{pictures}</div>'
                f'<h3>{title}</h3><p class="train-label">{label}</p>'
                f'<dl class="train-counts"><div><dt>Train</dt><dd>{train}</dd></div>'
                f'<div><dt>Validation</dt><dd>{val}</dd></div></dl></section>')

    new = f"""<section class="slide" id="training" data-title="Training data" aria-labelledby="title-training" hidden>
      <header class="slide-title"><p class="overline">Experiment</p><h2 id="title-training">What the detectors trained on</h2></header>
      <div class="train-groups">
        {card([(outdoor, "Outdoor courtyard frame with a green box around the drone"), (phone, "Portrait phone photo with a green box around the drone")],
              "Outdoor recordings and phone photos", "Drone present · boxed", "565", "119")}
        {card([(positive, "Low drone-camera view with a green box around a distant drone")],
              "Drone-camera positives", "Drone present · boxed", "390", "101")}
        {card([(background, "Drone-camera view of an empty courtyard with no drone")],
              "Drone-camera backgrounds", "No drone · negative examples", "49", "2", " negative")}
      </div>
      <p class="train-total"><strong>Total</strong> 1,004 training and 222 validation images</p>
      <p class="foot">Published images by Tingwei-0213 · CC BY 4.0. Green boxes are the release annotations; background images have no drone by design.</p>
    </section>"""
    html = html[:start] + new + html[end:]
    return replace(html, "</style>", TRAINING_CSS + "</style>")


DIAGNOSIS_JS = """
function transfer() {
  const arms = [["traditional","Traditional"],["yolo","YOLOv8s"]];
  const groups = [["Validation", arms.map(([key,label])=>[key,label,100*data.validation[key].success50])],
                  ["Test", arms.map(([key,label])=>[key,label,100*data.pooled[key].success50])]];
  chart(byId("transfer-chart"),groups,percentages);
  for (const [key] of arms) {
    const drop = 100*(data.validation[key].success50 - data.pooled[key].success50);
    byId("transfer-"+key).textContent = "−" + drop.toFixed(1) + " pp";
  }
}

function ranking() {
  const arms = [["traditional","Traditional"],["yolo","YOLOv8s"]];
  const groups = [["Any box", arms.map(([key,label])=>[key,label,100*data.pooled[key].candidate_recall50])],
                  ["Top box", arms.map(([key,label])=>[key,label,100*data.pooled[key].success50])]];
  chart(byId("ranking-chart"),groups,percentages);
  for (const [key] of arms) {
    const lost = data.pooled[key].candidate_recall50 - data.pooled[key].success50;
    byId("ranking-"+key).textContent = percent(lost);
  }
}
"""


def build():
    html = SOURCE.read_text()

    html = replace(html, "<title>Drone detection and tracking | Final project</title>",
                   "<title>Drone Detection Comparison</title>")
    html = replace(html, "traditional drone detection, YOLOv8s, visual distribution shift, and Kalman tracking.",
                   "traditional drone detection versus YOLOv8s, with a visual distribution-shift analysis.")
    html = replace(html, '<span class="mark" aria-hidden="true"></span>Drone detection and tracking</div>',
                   '<span class="mark" aria-hidden="true"></span>Drone detection</div>')
    html = replace(html, '<h1 id="title-intro">Drone detection<br>and tracking</h1>',
                   '<h1 id="title-intro">Drone<br>detection</h1>')
    html = replace(html, '<p class="cover-sub">A traditional detector versus YOLOv8s, plus tracking</p>',
                   '<p class="cover-sub">A traditional detector versus YOLOv8s</p>')

    # Problem slide: Q1 only.
    html = replace(html, '<p class="subhead">Find and follow one target in every frame, even when it jumps up and down.</p>',
                   '<p class="subhead">Find one drone in every frame, even when it jumps up and down.</p>')
    html = replace(html, '\n          <div class="ruled"><p class="tag">Q2 · Tracking</p><h3>Can traditional tracking improve YOLOv8s?</h3></div>', "")

    # The two-comparison overview has a nested Q2 section; Q1 is already covered by the method slide.
    html = drop_slide(html, "comparisons", "course-methods")

    # Course methods: drop the tracker likelihood row and tracking references.
    html = re.sub(r'\s*<div class="course-row"><div><h3>Likelihood estimation</h3>.*?</div>\s*(?=</div>\s*<p class="foot">Related work)',
                  "\n      ", html, count=1, flags=re.S)
    if "Likelihood estimation" in html:
        raise ValueError("Likelihood row not removed")
    html = replace(html, ' · <a href="https://ijcai.org/proceedings/1981/127">Lucas &amp; Kanade</a> · <a href="https://doi.org/10.1115/1.3662552">Kalman</a>', "")

    html = training_slide(html)

    # Diagnosis slides after the example miss, before CPU timing.
    marker = '<section class="slide" id="latency"'
    html = replace(html, marker, VALIDATION_SLIDE + RANKING_SLIDE + marker)

    # Remove Q2 slides.
    html = drop_slide(html, "tracker-method", "tracking")
    html = drop_slide(html, "tracking", "tracking-demo")
    html = drop_slide(html, "tracking-demo", "limitations")

    html = replace(html, "<li><strong>One CPU and offline replay</strong><span>Time covers detection. Replay uses simulated delays.</span></li>",
                   "<li><strong>Familiar validation data</strong><span>Release validation shares recordings with training, so thresholds are tuned optimistically.</span></li>\n"
                   "        <li><strong>One CPU</strong><span>Time covers decoded frame to boxes on an Intel Core 7 240H.</span></li>")

    conclusion = re.search(r'<section class="slide conclusion" id="conclusion".*?</section>', html, flags=re.S).group(0)
    html = html.replace(conclusion, """<section class="slide conclusion" id="conclusion" data-title="Conclusion" aria-labelledby="title-conclusion" hidden>
      <header class="slide-title"><h2 id="title-conclusion">Two takeaways</h2></header>
      <div class="two-col conclusions">
        <div class="ruled">
          <p class="tag">Accuracy</p><h3>YOLOv8s localizes the drone far more often</h3>
          <p class="key-result"><strong>77.4%</strong> vs. 10.6%</p>
          <p class="small">Box success at IoU ≥ 0.50 on the same 1,732 frames.</p>
        </div>
        <div class="ruled">
          <p class="tag">Speed and failure mode</p><h3>Traditional is faster but ranks poorly</h3>
          <p class="key-result"><strong>21 ms</strong> vs. 177 ms median</p>
          <p class="small">It proposes a correct box on 76% of frames but ranks it first on only 10.6%.</p>
        </div>
      </div>
    </section>""")

    # Script: remove the Q2 chart code, add diagnosis charts.
    html, removed = re.subn(r'\nfunction tracking\(\) \{.*?\n\}\n', "\n", html, count=1, flags=re.S)
    if not removed:
        raise ValueError("tracking() not found")
    html = replace(html, 'let delay = "pooled";\n', "")
    html = replace(html, 'buttons("tracking-switch","delay",value=>{delay=value;tracking();});', DIAGNOSIS_JS)
    html = replace(html, '  if (slide.id === "tracking") tracking();',
                   '  if (slide.id === "transfer") transfer();\n  if (slide.id === "ranking") ranking();')
    html = replace(html, 'window.addEventListener("beforeprint",()=>{detection();timing();tracking();',
                   'window.addEventListener("beforeprint",()=>{detection();timing();transfer();ranking();')
    html = replace(html, 'download="drone-benchmark-slides-data.json"', 'download="drone-detection-q1-data.json"')

    slides = len(re.findall(r'<section class="slide[ "]', html))
    html = replace(html, '<span id="counter" aria-hidden="true">01 / 19</span><progress id="progress" max="19"',
                   f'<span id="counter" aria-hidden="true">01 / {slides:02d}</span><progress id="progress" max="{slides}"')
    text = re.sub(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]+", "", html)
    for leftover in ('id="tracker-method"', 'id="tracking"', 'id="tracking-demo"', "Kalman", "Q2"):
        if leftover in text:
            raise ValueError(f"Q2 content left: {leftover}")
    TARGET.write_text(html)
    print(f"Wrote {TARGET} with {slides} slides")


if __name__ == "__main__":
    build()
