// Rebuild the HTML final-project decks as editable .pptx files for import into Google Slides.
//
//   NODE_PATH=<dir with pptxgenjs> node build_google_slides.js MEDIA_DIR METRICS_JSON OUT_DIR
//
// MEDIA_DIR holds the images extracted from final_project_slides.html (stills, GIFs, and the
// MP4 clips converted to GIFs). Charts are drawn with rectangles and text boxes, not chart
// objects, because Google Slides imports PowerPoint charts as flat pictures.
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const [MEDIA, METRICS, OUT] = process.argv.slice(2);
const data = JSON.parse(fs.readFileSync(METRICS, "utf8"));
const media = name => path.join(MEDIA, name);

const W = 13.333, H = 7.5, MX = 0.65;
const C = {
  ink: "162B3A", muted: "455E70", teal: "006A5D", blue: "255D9E", amber: "9B4E1C", gray: "57677E",
  line: "C7D5DF", panel: "E7EFF5", cover: "F3F8FA", white: "FFFFFF", grid: "DCE5EC",
  classicalBg: "E7EEF9", classicalInk: "234B81", neutralBg: "E9EEF3", neutralInk: "425269",
  estimatedBg: "FBEDE1", estimatedInk: "854019", yoloBg: "E0F1E9", yoloInk: "155D50",
};
const SERIES = { traditional: C.blue, yolo: C.teal, latest: C.gray, fixed: C.blue, learned: C.amber, median: C.blue, p95: C.gray };
const FONT = "Arial";
const pct = v => (100 * v).toFixed(1) + "%";

// ---------- building blocks ----------
function text(slide, str, opts) {
  slide.addText(str, { fontFace: FONT, color: C.ink, margin: 0, isTextBox: true, valign: "top", ...opts });
}

function header(slide, { overline, title, subhead }) {
  let y = 0.55;
  if (overline) {
    text(slide, overline.toUpperCase(), { x: MX, y, w: W - 2 * MX, h: 0.3, fontSize: 12, bold: true, color: C.teal, charSpacing: 3 });
    y += 0.38;
  }
  const capacity = (W - 2 * MX) / (32 * 0.48 / 72);
  const lines = Math.ceil(title.length / capacity);
  const th = lines * 32 * 1.2 / 72 + 0.2;
  text(slide, title, { x: MX, y, w: W - 2 * MX, h: th, fontSize: 32, bold: true, valign: "top" });
  y += th + 0.05;
  if (subhead) {
    text(slide, subhead, { x: MX, y, w: W - 2 * MX, h: 0.4, fontSize: 18, color: C.muted });
    y += 0.45;
  }
  return y + 0.2;
}

function foot(slide, str) {
  text(slide, str, { x: MX, y: H - 0.65, w: W - 2 * MX, h: 0.35, fontSize: 12, color: C.muted, valign: "bottom" });
}

function legend(slide, x, y, items) {
  let cx = x;
  for (const [key, label] of items) {
    slide.addShape("rect", { x: cx, y: y + 0.07, w: 0.16, h: 0.16, fill: { color: SERIES[key] }, line: { type: "none" } });
    text(slide, label, { x: cx + 0.24, y, w: 2.2, h: 0.3, fontSize: 14, color: C.muted, valign: "middle", fit: "none" });
    cx += 0.24 + 0.115 * label.length + 0.45;
  }
}

// Horizontal grouped bars drawn as shapes, mirroring the HTML meter chart.
function meterChart(slide, { x, y, w, groups, max, ticks, unit, format, budget, labelW = 1.6, valueW = 0.95, barH = 0.3, gap = 0.06, groupGap = 0.42 }) {
  const trackX = x + labelW + 0.15, trackW = w - labelW - 0.15 - valueW - 0.15;
  const toX = v => trackX + trackW * Math.min(v, max) / max;
  ticks.forEach((t, i) => {
    text(slide, String(t) + (i === ticks.length - 1 ? unit : ""), {
      x: toX(t) - 0.5, y, w: 1, h: 0.25, fontSize: 11, color: C.muted, align: "center" });
  });
  let cy = y + 0.4;
  const top = cy;
  for (const [label, bars] of groups) {
    const blockH = bars.length * barH + (bars.length - 1) * gap;
    text(slide, label, { x, y: cy, w: labelW, h: blockH, fontSize: 16, bold: true, valign: "middle" });
    bars.forEach(([key, name, value], i) => {
      const by = cy + i * (barH + gap);
      slide.addShape("rect", { x: trackX, y: by, w: Math.max(trackW * Math.min(value, max) / max, 0.02), h: barH,
        fill: { color: SERIES[key] }, line: { type: "none" }, objectName: `${label} ${name}` });
      text(slide, format(value), { x: trackX + trackW + 0.15, y: by, w: valueW, h: barH, fontSize: 13, bold: true,
        color: SERIES[key], valign: "middle" });
    });
    cy += blockH + groupGap;
  }
  const bottom = cy - groupGap;
  ticks.slice(1).forEach(t => slide.addShape("line", { x: toX(t), y: top - 0.05, w: 0, h: bottom - top + 0.1,
    line: { color: C.grid, width: 0.75 } }));
  if (budget) {
    slide.addShape("line", { x: toX(budget), y: top - 0.1, w: 0, h: bottom - top + 0.2, line: { color: C.amber, width: 1.5, dashType: "dash" } });
  }
  return bottom;
}

function statPair(slide, { x, y, w, tag, items }) {
  slide.addShape("line", { x, y, w, h: 0, line: { color: C.line, width: 1 } });
  text(slide, tag, { x, y: y + 0.15, w, h: 0.55, fontSize: 13, bold: true, color: C.teal });
  let cy = y + 0.8;
  for (const [value, label, key] of items) {
    text(slide, value, { x, y: cy, w, h: 0.7, fontSize: 40, bold: true, color: SERIES[key] || C.ink });
    text(slide, label, { x, y: cy + 0.68, w, h: 0.3, fontSize: 14, color: C.muted });
    cy += 1.2;
  }
}

function card(slide, x, y, w, h, fill = C.panel) {
  slide.addShape("roundRect", { x, y, w, h, rectRadius: 0.08, fill: { color: fill }, line: { type: "none" } });
}

function image(slide, file, x, y, w, h, altText, sizing) {
  slide.addImage({ path: media(file), x, y, w, h, altText, ...(sizing ? { sizing: { type: sizing, w, h } } : {}) });
}

// ---------- slides ----------
function cover(pres, { title, sub }) {
  const s = pres.addSlide();
  s.background = { color: C.cover };
  const artX = W * 0.48;
  image(s, "intro_0_still.jpg", artX, 0, W - artX, H, "A drone flying near the brick wall in the test1 outdoor courtyard", "cover");
  text(s, "test1, frame 182", { x: W - 2.6, y: H - 0.6, w: 2.2, h: 0.3, fontSize: 11, color: C.white, align: "right" });
  text(s, "PATTERN RECOGNITION FINAL PROJECT · LAB412", { x: MX, y: 2.0, w: artX - MX - 0.2, h: 0.3, fontSize: 12, bold: true, color: C.teal, charSpacing: 1 });
  text(s, title, { x: MX, y: 2.45, w: artX - MX - 0.3, h: 2.0, fontSize: 54, bold: true, valign: "middle" });
  text(s, sub, { x: MX, y: 4.6, w: artX - MX - 0.6, h: 0.9, fontSize: 20, color: "3C5669" });
}

function team(pres) {
  const s = pres.addSlide();
  header(s, { overline: "Lab412", title: "Team members", subhead: "Advisor Cheng-Ming Huang" });
  const people = [["闕楷宸", "114318047"], ["邱意婷", "114318110"], ["許庭瑋", "114318114"], ["楊翔均", "114318036"]];
  const cw = (W - 2 * MX - 3 * 0.3) / 4;
  people.forEach(([name, id], i) => {
    const x = MX + i * (cw + 0.3);
    card(s, x, 3.0, cw, 2.2);
    text(s, name, { x: x + 0.3, y: 3.45, w: cw - 0.6, h: 0.8, fontSize: 30, bold: true, fontFace: "Noto Sans TC" });
    text(s, id, { x: x + 0.3, y: 4.35, w: cw - 0.6, h: 0.4, fontSize: 16, color: C.muted });
  });
}

function problem(pres, questions) {
  const s = pres.addSlide();
  const subhead = questions.length > 1 ? "Find and follow one target in every frame, even when it jumps up and down."
    : "Find one drone in every frame, even when it jumps up and down.";
  const y = header(s, { title: "Problem description", subhead });
  questions.forEach(([tag, q], i) => {
    const qy = y + 0.3 + i * 1.5;
    s.addShape("line", { x: MX, y: qy, w: 5.6, h: 0, line: { color: C.line, width: 1 } });
    text(s, tag, { x: MX, y: qy + 0.15, w: 5.6, h: 0.3, fontSize: 14, bold: true, color: C.teal });
    text(s, q, { x: MX, y: qy + 0.5, w: 5.6, h: 0.8, fontSize: 24, bold: true });
  });
  image(s, "problem_0_anim.gif", 7.0, y, 5.6, 4.2, "A drone changes height in test2. A green reference box and a short trail show its image position.");
  text(s, "test2 · reference box and recent center path", { x: 7.0, y: y + 4.28, w: 5.6, h: 0.3, fontSize: 12, color: C.muted });
}

function flowColumn(s, x, y, w, tag, heading, start, options, end) {
  s.addShape("line", { x, y, w, h: 0, line: { color: C.line, width: 1 } });
  text(s, [{ text: tag + "  ", options: { color: C.teal, bold: true } }, { text: heading, options: { bold: true } }],
    { x, y: y + 0.15, w, h: 0.45, fontSize: 20 });
  card(s, x, y + 0.85, w, 0.55, C.neutralBg);
  text(s, start, { x, y: y + 0.85, w, h: 0.55, fontSize: 15, align: "center", valign: "middle", color: C.neutralInk });
  let oy = y + 1.6;
  for (const [label, bg, ink] of options) {
    card(s, x + 0.3, oy, w - 0.6, 0.55, bg);
    text(s, label, { x: x + 0.3, y: oy, w: w - 0.6, h: 0.55, fontSize: 15, bold: true, align: "center", valign: "middle", color: ink });
    oy += 0.65;
  }
  card(s, x, oy + 0.1, w, 0.65, C.neutralBg);
  text(s, end, { x, y: oy + 0.1, w, h: 0.65, fontSize: 15, align: "center", valign: "middle", color: C.neutralInk });
}

function comparisons(pres) {
  const s = pres.addSlide();
  const y = header(s, { title: "Two comparisons, one video task" });
  const cw = (W - 2 * MX - 0.6) / 2;
  flowColumn(s, MX, y + 0.2, cw, "Q1", "Compare the detector boxes", "Same frames",
    [["HOG → Fisher LDA → PCA → Gaussian Bayes", C.classicalBg, C.classicalInk], ["YOLOv8s", C.yoloBg, C.yoloInk]], "Score detector boxes");
  flowColumn(s, MX + cw + 0.6, y + 0.2, cw, "Q2", "Compare the tracking outputs", "Same YOLO boxes",
    [["Hold latest box", C.neutralBg, C.neutralInk], ["Optical flow + fixed Kalman", C.classicalBg, C.classicalInk],
     ["Optical flow + fitted Kalman", C.estimatedBg, C.estimatedInk]], "Current-frame box accuracy");
}

function courseMethods(pres, includeLikelihood) {
  const s = pres.addSlide();
  const y = header(s, { title: "Course methods we used" });
  const rows = [
    ["Feature extraction", "Ch. 1 · p. 47", "Describe local edges with HOG."],
    ["Fisher LDA and PCA", "Ch. 3-2 · p. 27 · Ch. 3-2 · p. 4", "Rank windows with Fisher LDA. Reduce features with PCA."],
    ["Gaussian Bayes", "Ch. 2 · pp. 34–36, 42 · Ch. 3-1 · pp. 20–21", "Score drone vs. background using fitted Gaussians."],
    ["Neighbor distance", "Ch. 4-1 · pp. 7–9, 26 · Ch. 3-2 · p. 4", "Measure distance to five training neighbors in PCA space."],
  ];
  if (includeLikelihood) rows.push(["Likelihood estimation", "Ch. 3-1 · pp. 9–12", "Fit tracker noise scales from detection and prediction errors."]);
  const rh = Math.min(0.95, (H - 1.2 - y) / rows.length);
  rows.forEach(([name, ref, body], i) => {
    const ry = y + i * rh;
    s.addShape("line", { x: MX, y: ry, w: W - 2 * MX, h: 0, line: { color: C.line, width: 1 } });
    text(s, name, { x: MX, y: ry + 0.1, w: 3.9, h: 0.35, fontSize: 17, bold: true });
    text(s, ref, { x: MX, y: ry + 0.45, w: 3.9, h: 0.35, fontSize: 12, color: C.teal });
    text(s, body, { x: MX + 4.2, y: ry + 0.1, w: W - 2 * MX - 4.2, h: rh - 0.2, fontSize: 17, color: C.muted, valign: "middle" });
  });
  const refs = [["Dalal & Triggs", "https://doi.org/10.1109/CVPR.2005.177"], ["Redmon et al.", "https://arxiv.org/abs/1506.02640"]];
  if (includeLikelihood) refs.push(["Lucas & Kanade", "https://ijcai.org/proceedings/1981/127"], ["Kalman", "https://doi.org/10.1115/1.3662552"]);
  const runs = [{ text: "Related work" }];
  refs.forEach(([label, url]) => { runs.push({ text: " · " }); runs.push({ text: label, options: { hyperlink: { url } } }); });
  text(s, runs, { x: MX, y: H - 0.65, w: W - 2 * MX, h: 0.35, fontSize: 12, color: C.muted, valign: "bottom" });
}

function protocol(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Experiment", title: "How we compare the detectors" });
  const cw = (W - 2 * MX - 2 * 0.3) / 3;
  [["Train", "1,004", "Released training images\nFit the traditional detector"],
   ["Tune", "222", "Release validation images\nChoose each detector’s threshold"],
   ["Test", "1,732", "Scored frames from three clips\nSame frames for both detectors"]].forEach(([tag, n, body], i) => {
    const x = MX + i * (cw + 0.3);
    card(s, x, y, cw, 2.3);
    text(s, tag, { x: x + 0.3, y: y + 0.25, w: cw - 0.6, h: 0.3, fontSize: 14, bold: true, color: C.teal });
    text(s, n, { x: x + 0.3, y: y + 0.6, w: cw - 0.6, h: 0.8, fontSize: 44, bold: true });
    text(s, body, { x: x + 0.3, y: y + 1.45, w: cw - 0.6, h: 0.75, fontSize: 15, color: C.muted });
  });
  [["Box success", "Top box overlap ÷ union ≥ 0.50"], ["AP50", "Precision and recall across scores"], ["CPU time", "Median and 95th percentile"]].forEach(([h3, body], i) => {
    const x = MX + i * (cw + 0.3), my = y + 2.7;
    s.addShape("line", { x, y: my, w: cw, h: 0, line: { color: C.line, width: 1 } });
    text(s, h3, { x, y: my + 0.15, w: cw, h: 0.4, fontSize: 20, bold: true });
    text(s, body, { x, y: my + 0.6, w: cw, h: 0.35, fontSize: 15, color: C.muted });
  });
  foot(s, "Frozen YOLOv8s checkpoint. Fused Grounding DINO references. 161 frames lack a usable reference.");
}

function training(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Experiment", title: "What the detectors trained on" });
  const imgs = [["training_0_still.jpg", "Outdoor recording", 640, 360], ["training_1_still.jpg", "Portrait phone photo", 400, 711],
    ["training_2_still.jpg", "Drone-camera positive", 640, 480], ["training_3_still.jpg", "Background frame", 640, 480]];
  const ih = 2.2, gap = 0.3;
  const widths = imgs.map(([, , w, h]) => ih * w / h);
  let x = MX + (W - 2 * MX - widths.reduce((a, b) => a + b) - gap * 3) / 2;
  imgs.forEach(([file, cap], i) => {
    image(s, file, x, y, widths[i], ih, cap);
    text(s, cap, { x, y: y + ih + 0.08, w: widths[i] + gap - 0.05, h: 0.45, fontSize: 11, color: C.muted });
    x += widths[i] + gap;
  });
  const head = { bold: true, color: C.ink, fill: { color: C.panel } };
  const rows = [
    [{ text: "Source group", options: head }, { text: "Train", options: { ...head, align: "right" } }, { text: "Validation", options: { ...head, align: "right" } }],
    ["Outdoor recordings and phone photos", "565", "119"], ["Drone-camera positives", "390", "101"], ["Drone-camera backgrounds", "49", "2"],
  ].map(r => r.map((c, j) => typeof c === "string" ? { text: c, options: { align: j ? "right" : "left" } } : c));
  rows.push([{ text: "Total", options: { bold: true } }, { text: "1,004", options: { bold: true, align: "right" } }, { text: "222", options: { bold: true, align: "right" } }]);
  s.addTable(rows, { x: MX + 1.5, y: y + ih + 0.55, w: W - 2 * MX - 3, colW: [6.03 - 1.5, 2, 2], fontFace: FONT, fontSize: 13, color: C.ink,
    rowH: 0.3, border: { type: "solid", color: C.line, pt: 0.75 }, margin: 0.05 });
  foot(s, "Published images by Tingwei-0213 · CC BY 4.0. Green shows release annotations.");
}

function testClips(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Experiment", title: "Three test clips, two settings" });
  const cw = (W - 2 * MX - 2 * 0.3) / 3, ih = cw * 324 / 576;
  [["test-clips_0_anim.gif", "test1", "Outdoor courtyard, 594 frames"], ["test-clips_1_anim.gif", "test2", "Outdoor courtyard, 932 frames"],
   ["test-clips_2_anim.gif", "test3", "Indoor Tello, 367 frames"]].forEach(([file, name, body], i) => {
    const x = MX + i * (cw + 0.3);
    image(s, file, x, y, cw, ih, `${name} preview`);
    text(s, name, { x, y: y + ih + 0.12, w: cw, h: 0.4, fontSize: 20, bold: true });
    text(s, body, { x, y: y + ih + 0.52, w: cw, h: 0.3, fontSize: 14, color: C.muted });
  });
  card(s, MX, y + ih + 1.05, W - 2 * MX, 0.55);
  text(s, [{ text: "Release audit", options: { bold: true } }, { text: " · 0 exact matches or near candidates (correlation ≥ 0.96)." }],
    { x: MX + 0.25, y: y + ih + 1.05, w: W - 2 * MX - 0.5, h: 0.55, fontSize: 15, valign: "middle" });
  foot(s, "test1 and test2 share a courtyard. The checkpoint card lists test1 for regression.");
}

function distribution(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Dataset analysis", title: "How different are the test clips?", subhead: "HOG → PCA → distance to five training neighbors" });
  const iw = 8.6, ih = iw * 810 / 1780;
  image(s, "distribution_0_still.jpg", MX, y, iw, ih, "Two principal components of training and test features, and box plots showing higher five-neighbor distances on all three test clips");
  const x = MX + iw + 0.45, w = W - MX - x;
  text(s, [{ text: "121", options: { fontSize: 60, bold: true, color: C.teal } }, { text: " of 128", options: { fontSize: 22, color: C.muted } }],
    { x, y: y + 0.3, w, h: 1.0, valign: "bottom" });
  text(s, "test samples beyond the validation 95th percentile", { x, y: y + 1.45, w, h: 0.8, fontSize: 18 });
  text(s, "Appearance shift across two settings.", { x, y: y + 2.35, w, h: 0.4, fontSize: 14, color: C.muted });
  foot(s, "One frame every 15 in each test clip. Released validation shares recording sources with training. Ch. 3-2 · p. 4 · Ch. 4-1 · pp. 7–9, 26");
}

function detectorMethod(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q1 · Method", title: "From image to box" });
  const cw = (W - 2 * MX - 0.6) / 2;
  s.addShape("line", { x: MX, y, w: cw, h: 0, line: { color: C.line, width: 1 } });
  text(s, "Traditional pipeline", { x: MX, y: y + 0.15, w: cw, h: 0.45, fontSize: 22, bold: true });
  [["HOG", "Describe edges in each window"], ["Fisher LDA", "Rank candidate windows"], ["PCA", "Reduce candidates to 24 features"],
   ["Gaussian Bayes", "Score drone vs. background"]].forEach(([k, v], i) => {
    const ry = y + 0.8 + i * 0.75;
    s.addShape("ellipse", { x: MX, y: ry + 0.04, w: 0.42, h: 0.42, fill: { color: C.classicalBg }, line: { type: "none" } });
    text(s, String(i + 1), { x: MX, y: ry + 0.04, w: 0.42, h: 0.42, fontSize: 14, bold: true, align: "center", valign: "middle", color: C.classicalInk });
    text(s, [{ text: k, options: { bold: true, breakLine: true } }, { text: v, options: { color: C.muted, fontSize: 14 } }],
      { x: MX + 0.6, y: ry - 0.02, w: cw - 0.6, h: 0.65, fontSize: 17 });
  });
  const x2 = MX + cw + 0.6;
  s.addShape("line", { x: x2, y, w: cw, h: 0, line: { color: C.line, width: 1 } });
  text(s, "YOLOv8s", { x: x2, y: y + 0.15, w: cw, h: 0.45, fontSize: 22, bold: true });
  text(s, ["Frozen 1120best.pt checkpoint", "Boxes and scores from one network pass", "Use the highest-scoring accepted box"].map((t, i, a) =>
    ({ text: t, options: { bullet: true, breakLine: i < a.length - 1 } })), { x: x2, y: y + 0.8, w: cw, h: 1.6, fontSize: 17, color: C.muted, paraSpaceAfter: 8 });
  foot(s, "Both pipelines suppress overlapping detections. Detector thresholds are selected on release validation.");
}

function detection(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q1 · Detection results", title: "YOLOv8s leads on every clip" });
  legend(s, MX, y, [["traditional", "Traditional"], ["yolo", "YOLOv8s"]]);
  const names = Object.keys(data.videos);
  const bottom = meterChart(s, { x: MX, y: y + 0.55, w: 8.4, max: 100, ticks: [0, 25, 50, 75, 100], unit: "%", format: v => v.toFixed(1) + "%",
    barH: 0.27, groupGap: 0.32, groups: names.map(n => [n, [["traditional", "Traditional", 100 * data.videos[n].traditional.success50], ["yolo", "YOLOv8s", 100 * data.videos[n].yolo.success50]]]) });
  statPair(s, { x: 9.65, y: y + 0.55, w: W - MX - 9.65, tag: "Pooled box success",
    items: [[pct(data.pooled.traditional.success50), "Traditional", "traditional"], [pct(data.pooled.yolo.success50), "YOLOv8s", "yolo"]] });
  const ap = k => names.reduce((t, n) => t + data.videos[n][k].ap50, 0) / names.length;
  const head = { bold: true, fill: { color: C.panel } };
  s.addTable([
    [{ text: "Pooled", options: head }, { text: "Traditional", options: { ...head, color: C.blue, align: "right" } }, { text: "YOLOv8s", options: { ...head, color: C.teal, align: "right" } }],
    [{ text: "AP50 (clip mean)" }, { text: pct(ap("traditional")), options: { align: "right" } }, { text: pct(ap("yolo")), options: { align: "right" } }],
    [{ text: "Precision" }, { text: pct(data.pooled.traditional.precision), options: { align: "right" } }, { text: pct(data.pooled.yolo.precision), options: { align: "right" } }],
  ], { x: MX + 1.75, y: bottom + 0.25, w: 5.2, colW: [2.2, 1.5, 1.5], fontFace: FONT, fontSize: 13, color: C.ink, rowH: 0.3,
    border: { type: "solid", color: C.line, pt: 0.75 }, margin: 0.05 });
  foot(s, "Success means top-box IoU ≥ 0.50. AP50 combines precision and recall across candidate scores.");
}

function demo(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q1 · Example", title: "What a detector miss looks like" });
  const iw = W - 2 * MX, ih = iw * 444 / 1280;
  image(s, "demo_0_anim.gif", MX, y, iw, ih, "Traditional detector and YOLOv8s boxes on test1");
  text(s, "Green · reference   Blue · prediction", { x: MX, y: y + ih + 0.12, w: 6, h: 0.3, fontSize: 13, color: C.muted });
  text(s, "Wall false positive at 0:03", { x: W - MX - 5, y: y + ih + 0.12, w: 5, h: 0.3, fontSize: 13, color: C.muted, align: "right" });
}

function diagnosis(pres, { title, tag, groups, deltas, footText }) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q1 · Diagnosis", title });
  legend(s, MX, y, [["traditional", "Traditional"], ["yolo", "YOLOv8s"]]);
  meterChart(s, { x: MX, y: y + 0.55, w: 8.4, max: 100, ticks: [0, 25, 50, 75, 100], unit: "%", format: v => v.toFixed(1) + "%", groupGap: 0.6,
    barH: 0.42, groups });
  statPair(s, { x: 9.65, y: y + 0.55, w: W - MX - 9.65, tag, items: deltas });
  foot(s, footText);
}

function latency(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q1 · CPU timing", title: "Traditional detection is faster on CPU" });
  legend(s, MX, y, [["median", "Median"], ["p95", "95th percentile"]]);
  text(s, [{ text: "- - ", options: { color: C.amber, bold: true } }, { text: "33.3 ms at 30 fps" }], { x: MX + 4.2, y, w: 3, h: 0.3, fontSize: 14, color: C.muted, valign: "middle" });
  const L = data.latency;
  meterChart(s, { x: MX, y: y + 0.55, w: 8.4, max: 300, ticks: [0, 75, 150, 225, 300], unit: " ms", format: v => v.toFixed(1) + " ms",
    budget: 1000 / 30, valueW: 1.2, barH: 0.42, groupGap: 0.6,
    groups: [["Traditional", [["median", "Median", L.traditional.p50_ms], ["p95", "95th percentile", L.traditional.p95_ms]]],
             ["YOLOv8s", [["median", "Median", L.yolo.p50_ms], ["p95", "95th percentile", L.yolo.p95_ms]]]] });
  statPair(s, { x: 9.65, y: y + 0.55, w: W - MX - 9.65, tag: "Within 33.3 ms",
    items: [[pct(L.traditional.within_30fps), "Traditional", "traditional"], [pct(L.yolo.within_30fps), "YOLOv8s", "yolo"]] });
  foot(s, "Intel Core 7 240H · 144 timed samples per method · decoded frame to output boxes.");
}

function trackerMethod(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q2 · Method", title: "One detector, three tracking choices" });
  const cw = (W - 2 * MX - 2 * 0.3) / 3;
  [["Latest box", "Hold the last YOLO detection.", C.neutralBg], ["Fixed Kalman", "Optical flow + state prediction. Use the original noise settings.", C.classicalBg],
   ["Fitted Kalman", "Same tracker. Fit noise scales by likelihood on other clips.", C.estimatedBg]].forEach(([h3, body, bg], i) => {
    const x = MX + i * (cw + 0.3);
    card(s, x, y, cw, 2.2, bg);
    text(s, h3, { x: x + 0.3, y: y + 0.3, w: cw - 0.6, h: 0.45, fontSize: 22, bold: true });
    text(s, body, { x: x + 0.3, y: y + 0.9, w: cw - 0.6, h: 1.1, fontSize: 16, color: C.muted });
  });
  const hw = (W - 2 * MX - 0.6) / 2;
  [["Input", "Original YOLOv8s boxes · confidence ≥ 0.22"], ["Replay", "One- or three-frame arrival delay · score the current frame"]].forEach(([h3, body], i) => {
    const x = MX + i * (hw + 0.6), ry = y + 2.7;
    s.addShape("line", { x, y: ry, w: hw, h: 0, line: { color: C.line, width: 1 } });
    text(s, h3, { x, y: ry + 0.15, w: hw, h: 0.4, fontSize: 20, bold: true });
    text(s, body, { x, y: ry + 0.6, w: hw, h: 0.35, fontSize: 15, color: C.muted });
  });
}

function tracking(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q2 · Results", title: "Fixed tracking improves both delays" });
  legend(s, MX, y, [["latest", "Latest box"], ["fixed", "Fixed Kalman"], ["learned", "Fitted Kalman"]]);
  const P = data.tracking_pooled;
  const arms = [["latest", "Latest box"], ["fixed", "Fixed Kalman"], ["learned", "Fitted Kalman"]];
  const bottom = meterChart(s, { x: MX, y: y + 0.55, w: 8.4, max: 100, ticks: [0, 25, 50, 75, 100], unit: "%", format: v => v.toFixed(1) + "%",
    barH: 0.26, gap: 0.05, groupGap: 0.32, groups: [["1 frame", arms.map(([k, l]) => [k, l, 100 * P["1"][k]])], ["3 frames", arms.map(([k, l]) => [k, l, 100 * P["3"][k]])]] });
  statPair(s, { x: 9.65, y: y + 0.55, w: W - MX - 9.65, tag: "Fixed vs. latest",
    items: [["+" + (100 * (P["1"].fixed - P["1"].latest)).toFixed(1) + " pp", "One frame", "fixed"], ["+" + (100 * (P["3"].fixed - P["3"].latest)).toFixed(1) + " pp", "Three frames", "fixed"]] });
  const head = { bold: true, fill: { color: C.panel } };
  const keys = Object.keys(data.videos).flatMap(n => [1, 3].map(d => `${n}:${d}`));
  const rows = [[{ text: "Clip : delay", options: head }, ...keys.map(k => ({ text: k.replace(":", " : "), options: { ...head, align: "right" } }))]];
  for (const [k, l] of arms) rows.push([{ text: l, options: { color: SERIES[k], bold: true } },
    ...keys.map(key => ({ text: pct(data.tracking[key].arms[k].success50), options: { align: "right" } }))]);
  s.addTable(rows, { x: MX, y: bottom + 0.3, w: 8.4, colW: [1.8, 1.1, 1.1, 1.1, 1.1, 1.1, 1.1], fontFace: FONT, fontSize: 12, color: C.ink, rowH: 0.26,
    border: { type: "solid", color: C.line, pt: 0.5 }, margin: 0.04 });
  foot(s, "Pooled across clips. Fixed beat latest in 6 of 6 clip-by-delay comparisons. A hit requires current-frame IoU ≥ 0.50.");
}

function trackingDemo(pres) {
  const s = pres.addSlide();
  const y = header(s, { overline: "Q2 · Qualitative result", title: "Following the moving target" });
  const iw = W - 2 * MX, ih = iw * 339 / 984;
  image(s, "tracking-demo_0_anim.gif", MX, y, iw, ih, "Side-by-side animated comparison. A green reference box and blue predictions show how the fixed tracker can follow the current drone position.");
  text(s, "test2 · three-frame replay", { x: MX, y: y + ih + 0.12, w: 6, h: 0.3, fontSize: 13, color: C.muted });
}

function limitations(pres, items) {
  const s = pres.addSlide();
  const y = header(s, { title: "What the benchmark covers" });
  items.forEach(([h3, body], i) => {
    const ry = y + 0.2 + i * 1.15;
    s.addShape("ellipse", { x: MX, y: ry + 0.08, w: 0.22, h: 0.22, fill: { color: C.teal }, line: { type: "none" } });
    text(s, h3, { x: MX + 0.5, y: ry, w: W - 2 * MX - 0.5, h: 0.4, fontSize: 22, bold: true });
    text(s, body, { x: MX + 0.5, y: ry + 0.45, w: W - 2 * MX - 0.5, h: 0.4, fontSize: 17, color: C.muted });
  });
}

function conclusion(pres, columns) {
  const s = pres.addSlide();
  const y = header(s, { title: "Two takeaways" });
  const cw = (W - 2 * MX - 0.6) / 2;
  columns.forEach(([tag, h3, big, rest, small], i) => {
    const x = MX + i * (cw + 0.6);
    s.addShape("line", { x, y: y + 0.3, w: cw, h: 0, line: { color: C.line, width: 1 } });
    text(s, tag, { x, y: y + 0.45, w: cw, h: 0.3, fontSize: 14, bold: true, color: C.teal });
    text(s, h3, { x, y: y + 0.85, w: cw, h: 0.95, fontSize: 26, bold: true });
    text(s, [{ text: big, options: { fontSize: 54, bold: true, color: C.teal } }, { text: " " + rest, options: { fontSize: 24, color: C.muted } }],
      { x, y: y + 1.9, w: cw, h: 1.0, valign: "bottom" });
    text(s, small, { x, y: y + 3.05, w: cw, h: 0.7, fontSize: 16, color: C.muted });
  });
}

function qa(pres) {
  const s = pres.addSlide();
  s.background = { color: C.cover };
  text(s, "Q&A", { x: MX, y: 2.3, w: W - 2 * MX, h: 1.6, fontSize: 96, bold: true, align: "center", valign: "middle" });
  text(s, "Report and references: Documentation/PR_Course/final_1120/README.md", { x: MX, y: 4.2, w: W - 2 * MX, h: 0.4, fontSize: 16, color: C.muted, align: "center" });
}

// ---------- decks ----------
function newDeck(title) {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_WIDE";
  pres.title = title;
  pres.author = "Lab412";
  pres.theme = { headFontFace: FONT, bodyFontFace: FONT };
  return pres;
}

async function fullDeck() {
  const pres = newDeck("Drone detection and tracking");
  cover(pres, { title: "Drone detection and tracking", sub: "A traditional detector versus YOLOv8s, plus tracking" });
  team(pres);
  problem(pres, [["Q1 · Detection", "Can a traditional detector match YOLOv8s?"], ["Q2 · Tracking", "Can traditional tracking improve YOLOv8s?"]]);
  comparisons(pres);
  courseMethods(pres, true);
  protocol(pres); training(pres); testClips(pres); distribution(pres); detectorMethod(pres); detection(pres); demo(pres); latency(pres);
  trackerMethod(pres); tracking(pres); trackingDemo(pres);
  limitations(pres, [["3 clips, 2 settings", "Two outdoor clips share a courtyard."],
    ["Detector-generated references", "Fused Grounding DINO boxes. Unknown frames are excluded."],
    ["One CPU and offline replay", "Time covers detection. Replay uses simulated delays."]]);
  conclusion(pres, [["Q1 · Detection", "YOLOv8s localizes more often", "77.4%", "vs. 10.6%", "Traditional detection has lower CPU time."],
    ["Q2 · Tracking", "Fixed tracking improves YOLO", "6 / 6", "replay comparisons", "Fitted noise helped in 1 of 6 compared with fixed."]]);
  qa(pres);
  await pres.writeFile({ fileName: path.join(OUT, "final_project_slides.pptx") });
}

async function q1Deck() {
  const pres = newDeck("Drone detection comparison");
  cover(pres, { title: "Drone detection", sub: "A traditional detector versus YOLOv8s" });
  team(pres);
  problem(pres, [["Q1 · Detection", "Can a traditional detector match YOLOv8s?"]]);
  courseMethods(pres, false);
  protocol(pres); training(pres); testClips(pres); distribution(pres); detectorMethod(pres); detection(pres); demo(pres);
  const V = data.validation, P = data.pooled;
  diagnosis(pres, { title: "Validation scores did not carry over to the test clips", tag: "Drop from validation to test",
    groups: [["Validation", [["traditional", "Traditional", 100 * V.traditional.success50], ["yolo", "YOLOv8s", 100 * V.yolo.success50]]],
             ["Test", [["traditional", "Traditional", 100 * P.traditional.success50], ["yolo", "YOLOv8s", 100 * P.yolo.success50]]]],
    deltas: ["traditional", "yolo"].map(k => ["−" + (100 * (V[k].success50 - P[k].success50)).toFixed(1) + " pp", k === "yolo" ? "YOLOv8s" : "Traditional", k]),
    footText: "Validation shares recordings with training. Each threshold was chosen there, so it is tuned to familiar footage." });
  diagnosis(pres, { title: "The traditional detector finds the drone but ranks it wrong", tag: "Correct box found but not ranked first",
    groups: [["Any box", [["traditional", "Traditional", 100 * P.traditional.candidate_recall50], ["yolo", "YOLOv8s", 100 * P.yolo.candidate_recall50]]],
             ["Top box", [["traditional", "Traditional", 100 * P.traditional.success50], ["yolo", "YOLOv8s", 100 * P.yolo.success50]]]],
    deltas: ["traditional", "yolo"].map(k => [pct(P[k].candidate_recall50 - P[k].success50), k === "yolo" ? "YOLOv8s" : "Traditional", k]),
    footText: "Any box: some output box has IoU ≥ 0.50 with the reference. Top box: the highest-scoring accepted box does." });
  latency(pres);
  limitations(pres, [["3 clips, 2 settings", "Two outdoor clips share a courtyard."],
    ["Detector-generated references", "Fused Grounding DINO boxes. Unknown frames are excluded."],
    ["Familiar validation data", "Release validation shares recordings with training, so thresholds are tuned optimistically."],
    ["One CPU", "Time covers decoded frame to boxes on an Intel Core 7 240H."]]);
  conclusion(pres, [["Accuracy", "YOLOv8s localizes the drone far more often", "77.4%", "vs. 10.6%", "Box success at IoU ≥ 0.50 on the same 1,732 frames."],
    ["Speed and failure mode", "Traditional is faster but ranks poorly", "21 ms", "vs. 177 ms median", "It proposes a correct box on 76% of frames but ranks it first on only 10.6%."]]);
  qa(pres);
  await pres.writeFile({ fileName: path.join(OUT, "q1_detection_slides.pptx") });
}

(async () => {
  await fullDeck();
  await q1Deck();
  console.log("wrote", path.join(OUT, "final_project_slides.pptx"), "and", path.join(OUT, "q1_detection_slides.pptx"));
})();
