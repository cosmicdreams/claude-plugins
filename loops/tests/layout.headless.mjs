// Layout checks for the dashboard in a real (headless) browser, against made-up acme data (demo_dashboard.py).
// Run: node tests/layout.headless.mjs   Needs Playwright; set PLAYWRIGHT_MODULE to its folder if it is elsewhere.
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const candidates = [process.env.PLAYWRIGHT_MODULE, "playwright", "/opt/homebrew/lib/node_modules/@playwright/cli/node_modules/playwright"];
let chromium;
for (const c of candidates.filter(Boolean)) { try { ({ chromium } = require(c)); break; } catch { /* next */ } }
if (!chromium) { console.error("Playwright not found: set PLAYWRIGHT_MODULE"); process.exit(1); }

const failures = [];
const check = (ok, what) => { if (!ok) failures.push(what); console.error((ok ? "ok   " : "FAIL ") + what); };

const freePort = () => new Promise((done) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => done(port)); }); });

const children = new Set();
process.on("exit", () => { for (const child of children) child.kill(); });

async function serve(scenario) {
  const port = await freePort();
  const home = mkdtempSync(join(tmpdir(), "loops-demo-"));
  const child = spawn("python3", [join(here, "demo_dashboard.py"), String(port), scenario],
                      { env: { ...process.env, HOME: home, LOOPS_CONFIG: home }, stdio: ["ignore", "pipe", "inherit"] });
  children.add(child);
  await new Promise((done, fail) => { child.stdout.once("data", done); child.once("exit", () => fail(new Error("demo server exited"))); });
  return { url: `http://127.0.0.1:${port}/?t=demo`, stop: () => { child.kill(); children.delete(child); } };
}

const inView = (page, selector) => page.$eval(selector, (n) => {
  const r = n.getBoundingClientRect();
  return r.width > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth;
});

const browser = await chromium.launch();
try {
  const attention = await serve("attention");
  for (const [width, height] of [[1440, 900], [1920, 1080]]) {
    const size = `${width}x${height}`;
    const page = await browser.newPage({ viewport: { width, height } });
    await page.goto(attention.url);
    await page.waitForSelector("#queue-loops:not([hidden])");
    // 3.1 held stands out
    check((await page.textContent("#held-chip")).trim() === "1 held · ACME-42", `${size} header chip names the one held unit`);
    check((await page.textContent(".ring-sub")).startsWith("26 units · 1 held"), `${size} inner ring centre counts held`);
    check((await page.$$eval(".step-held", (n) => n.map((x) => x.textContent))).includes("1 held"), `${size} a step label carries its held count`);
    const halo = await page.$eval(".atom.held .halo", (n) => getComputedStyle(n).fill);
    check(halo === "rgb(255, 107, 107)", `${size} held halo uses --held (${halo})`);
    // 3.5 the sidebar lists my decisions; a hold an agent can clear is Loops'
    const rows = await page.$$eval("#queue .unit-row", (n) => n.length);
    check(rows === 0 && (await page.textContent("#queue-rest")).trim() === "Nothing needs you.", `${size} nothing needs me (${rows} rows)`);
    const others = await page.$$eval("#queue-loops-list .unit-row", (n) => n.map((x) => x.textContent));
    check((await page.textContent("#queue-loops-title")) === "Loops has these (26)" && others[0].includes("ACME-42"),
          `${size} the rest is one closed line, held first`);
    check(!(await page.$("#ticker")) && !(await page.$("#recent")), `${size} no ticker and no Recent list`);
    // 3.4 rings and detectors take space by what they hold
    const share = await page.evaluate(() => {
      const svg = document.getElementById("rings").getBoundingClientRect();
      const boxes = [...document.querySelectorAll(".sector-outer")].map((n) => n.getBoundingClientRect());
      return (Math.max(...boxes.map((b) => b.right)) - Math.min(...boxes.map((b) => b.left))) / svg.width;
    });
    check(share <= 0.30, `${size} empty outer ring is ${share.toFixed(2)} of the ring area's width`);
    const det = await page.$eval("#detectors", (n) => [n.getBoundingClientRect().height, n.getBoundingClientRect().width, document.getElementById("rings").getBoundingClientRect().width]);
    check(det[0] <= 48 && det[1] < det[2], `${size} detectors are a strip (${Math.round(det[0])} px tall)`);
    check(await page.$eval("#pills", (n) => n.hidden), `${size} one project shows no pill row`);
    // 3.3 picked layout keeps everything in view, without scrolling the page
    await page.click("#held-chip");
    await page.waitForSelector("#journey:not([hidden]) .station.here");
    check(await inView(page, ".station.here"), `${size} the current stop is in view after a pick`);
    await page.click("#replay");
    await page.waitForTimeout(1500);
    await page.click("#replay-pause");
    check(await page.evaluate(() => scrollY === 0), `${size} picking and replay never scroll the page`);
    check(await inView(page, "#rings"), `${size} rings in the first viewport with a unit picked`);
    check(await inView(page, ".station.playing"), `${size} the replay's current stop in the first viewport`);
    check(await inView(page, "#replay-pause"), `${size} replay controls in the first viewport`);
    await page.close();
  }
  // the picked unit can be named in a conversation: the card shows its reference and the address keeps it
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(attention.url);
    await page.waitForSelector(".live.live");
    await page.click("#held-chip");
    await page.waitForSelector("#details:not([hidden]) .ref code");
    const ref = (await page.textContent(".ref code")).trim();
    check(ref.length > 0, `the facts card shows the unit's reference (${ref})`);
    check(decodeURIComponent(new URL(page.url()).hash) === "#unit=" + ref, "the address names the picked unit");
    await page.reload();
    await page.waitForSelector("#details:not([hidden]) .ref code");
    check((await page.textContent(".ref code")).trim() === ref, "opening that address shows the same unit");
    await page.click("#close-details");
    check(new URL(page.url()).hash === "", "closing the card clears the address");
    await page.close();
  }
  // 3.6 trust outranks everything
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.clock.install({ time: new Date() });
    await page.goto(attention.url);
    await page.waitForSelector(".live.live");
    await page.clock.fastForward("04:00");
    check(await page.$eval("#live", (n) => n.classList.contains("stale")), "a snapshot past 180 s makes the badge stale");
    check(await page.$eval("#queue-panel", (n) => n.classList.contains("dimmed")), "a stale badge dims the queue");
    attention.stop();
    await page.clock.fastForward("00:05");
    await page.waitForSelector(".live.disconnected", { timeout: 10000 }).catch(() => null);
    check(await page.$eval("#live", (n) => n.classList.contains("disconnected")), "a disconnect gives the badge its disconnected state");
    check(await page.$eval("#queue-panel", (n) => n.classList.contains("dimmed")), "a disconnect dims the queue");
    await page.close();
  }
  // #217: my decisions only, a project filter that survives a reload, and details that open with the next step
  {
    const projects = await serve("projects");
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(projects.url);
    await page.waitForSelector("#queue-filter .pill");
    const mine = await page.$$eval("#queue .unit-row", (n) => n.length);
    check(mine === 0, `held, idle and undrafted work is not under Needs you (${mine} rows)`);
    check(!(await page.$eval("#queue-loops", (n) => n.open)), "Loops has these starts closed");
    const all = await page.textContent("#queue-loops-title");
    const sub = await page.textContent(".ring-sub");
    await page.click('#queue-filter [data-slug="example"]');
    const narrowed = await page.textContent("#queue-loops-title");
    check(all === "Loops has these (29)" && narrowed === "Loops has these (3)", `the filter narrows the list (${all} then ${narrowed})`);
    check((await page.textContent(".ring-sub")) === sub, "the filter leaves the rings alone");
    await page.reload();
    await page.waitForSelector("#queue-filter .pill");
    check((await page.textContent("#queue-loops-title")) === narrowed
          && (await page.getAttribute('#queue-filter [data-slug="example"]', "aria-pressed")) === "true", "the filter survives a reload");
    await page.click("#queue-loops-title");
    await page.click("#queue-loops-list .unit-row");
    const first = await page.$eval("#details-body", (n) => [n.firstElementChild.className, n.querySelector(".next-text").textContent,
                                                             n.querySelector(".next-command, .next-link") !== null]);
    check(first[0] === "next" && first[1].endsWith(".") && first[2], `details open with the next step (${first[1]})`);
    await page.close();
    projects.stop();
  }
  // 3.2 every unit is reachable: Tab to "+N", Enter, open a held unit hidden behind it
  {
    const crowd = await serve("crowd");
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(crowd.url);
    await page.waitForSelector(".more-mark");
    let reached = false;
    for (let i = 0; i < 120 && !reached; i++) {
      await page.keyboard.press("Tab");
      reached = await page.evaluate(() => document.activeElement?.classList?.contains("more-mark"));
    }
    check(reached, "Tab reaches the +N marker");
    await page.keyboard.press("Enter");
    const listed = await page.$$eval("#queue .unit-row", (n) => n.map((x) => x.textContent));
    const hiddenIds = await page.evaluate(() => [...document.querySelectorAll(".atom")].map((g) => g.dataset.unit));
    const first = listed[0] || "";
    check(listed.length > 0 && /Held/.test(first), `the +N list opens, held first (${listed.length} rows)`);
    const key = (first.match(/ACME-\d+/) || [""])[0];
    check(key && !hiddenIds.includes(key), `the first listed unit (${key}) has no dot of its own`);
    await page.keyboard.press("Enter");
    check(await page.evaluate(() => document.body.classList.contains("picked")), "Enter on a listed unit opens its path");
    check((await page.textContent("#details-body")).includes(key), "the facts card shows that unit");
    await page.close();
    crowd.stop();
  }
  // Each project's pill says how much work it has in the loops, and a hidden project still says what it hides
  {
    const projects = await serve("projects");
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(projects.url);
    await page.waitForSelector("#pills .pill");
    const pills = () => page.$$eval("#pills .pill", (n) => n.map((x) => [x.textContent, x.title]));
    let [acme, example] = await pills();
    check(acme[0] === "Acme261 held", `Acme's pill counts 26 open units and 1 held (${acme[0]})`);
    check(example[0] === "Example3", `Example's pill counts its 3 units (${example[0]})`);
    check(example[1].startsWith("Example: 2 in the inner loop · 1 in the outer loop"), `the pill's title splits the loops (${example[1]})`);
    await page.click("#pills .pill:nth-child(2)");
    [acme, example] = await pills();
    check(example[0] === "Example3" && (await page.textContent(".ring-sub")).startsWith("26 units"),
          "hiding Example keeps its count on the pill and takes it off the rings");
    await page.close();
    projects.stop();
  }
  // 4.1 and 4.3: a failed source turns the badge and its chip red; a quiet one reads "0 found"; unplaced types show
  {
    const failing = await serve("failing");
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(failing.url);
    await page.waitForSelector(".chip");
    check(await page.$eval("#live", (n) => n.classList.contains("failed")), "a failed source turns the badge red");
    const chips = await page.$$eval(".chip", (n) => n.map((x) => [x.textContent, x.classList.contains("failed")]));
    check(chips.some(([t, bad]) => t === "Slack · failed" && bad), "the failed source's chip is red");
    check(chips.some(([t]) => /^Loop health · 0 found/.test(t)), "a quiet source reads 0 found");
    check((await page.textContent("#unplaced")).includes("weird.thing (1)"), "an unplaced event type shows on its line");
    const det = await page.$eval("#detectors", (n) => n.getBoundingClientRect().height);
    check(det <= 48, `detectors stay a strip with run details (${Math.round(det)} px)`);
    await page.close();
    failing.stop();
  }
} catch (err) {
  failures.push(String(err.message || err).split("\n")[0]);
  console.error("FAIL " + failures.at(-1));
} finally {
  await browser.close();
  for (const child of children) child.kill();
}
if (failures.length) { console.error(`${failures.length} layout check(s) failed`); process.exit(1); }
console.log("layout checks OK");
