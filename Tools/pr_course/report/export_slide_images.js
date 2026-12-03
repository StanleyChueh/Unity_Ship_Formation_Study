// Export every slide of an HTML deck as PNGs for pasting into Google Slides.
//
//   NODE_PATH=<dir with puppeteer-core> node export_slide_images.js DECK.html OUT_DIR
//
// OUT_DIR/full/NN_name.png     whole slide (paste as a full page)
// OUT_DIR/content/NN_name.png  slide body without the title and footnote (type those in Slides)
// Slides with a metric switch (the detection chart) are exported once per option.
const fs = require("fs");
const path = require("path");
const puppeteer = require("puppeteer-core");

const [deck, out] = process.argv.slice(2);
const CHROME = process.env.CHROME || "/usr/bin/google-chrome";

(async () => {
  for (const sub of ["full", "content"]) fs.mkdirSync(path.join(out, sub), { recursive: true });
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: "new",
    args: ["--no-sandbox", "--force-prefers-reduced-motion", "--hide-scrollbars"] });
  const page = await browser.newPage();
  await page.setViewport({ width: 1600, height: 900, deviceScaleFactor: 2 });
  await page.goto("file://" + path.resolve(deck), { waitUntil: "load" });
  // Only the active slide is visible; no transitions.
  await page.addStyleTag({ content: `.slide:not(.active){display:none!important}
    *,*::before,*::after{transition:none!important;animation:none!important}
    video,.animation-button,#start,.switch,.sources{display:none!important}
    img.print-only{display:block!important}` });
  const ids = await page.$$eval("#deck .slide", s => s.map(x => x.id));
  const pause = ms => new Promise(r => setTimeout(r, ms));

  async function capture(index, id, suffix = "") {
    const name = `${String(index + 1).padStart(2, "0")}_${id}${suffix}.png`;
    const slide = await page.$(`#${id}`);
    await slide.screenshot({ path: path.join(out, "full", name) });
    // Content box: union of the slide's children other than the title header and footnote.
    const box = await page.$eval(`#${id}`, el => {
      const parts = [...el.children].filter(c => !c.matches("header.slide-title, .foot") && c.offsetParent !== null);
      if (!parts.length) return null;
      const rects = parts.map(c => c.getBoundingClientRect()).filter(r => r.width && r.height);
      const pad = 12;
      const x = Math.min(...rects.map(r => r.left)) - pad, y = Math.min(...rects.map(r => r.top)) - pad;
      const w = Math.max(...rects.map(r => r.right)) + pad - x, h = Math.max(...rects.map(r => r.bottom)) + pad - y;
      return { x, y, width: w, height: h };
    });
    if (box && !el_is_cover(id)) await page.screenshot({ path: path.join(out, "content", name), clip: box });
    console.log(name);
  }
  const el_is_cover = id => id === "intro" || id === "qa";

  for (const [i, id] of ids.entries()) {
    await page.evaluate(h => { location.hash = h; }, "#" + id);
    await pause(700);
    // Show still frames instead of half-played animations.
    await page.$$eval(`#${id} video`, vs => vs.forEach(v => v.pause()));
    const switches = await page.$$(`#${id} .switch button`);
    if (switches.length) {
      for (const button of switches) {
        const label = await button.evaluate(b => b.dataset.score || b.dataset.delay || b.textContent.trim());
        await button.evaluate(b => b.click());
        await pause(500);
        await capture(i, id, "_" + label.replace(/[^a-z0-9]+/gi, "-"));
      }
      await switches[0].evaluate(b => b.click());
    } else {
      await capture(i, id);
    }
  }
  await browser.close();
})();
