import { blockLuminance, decode, shrink } from '../pixels.mjs';

export const criteria = ['2.2.1', '2.2.2', '2.3.1'];
// The check names this family reports; the reproduction step finds a check's family by them.
export const checks = ['auto-moving-content', 'flash-threshold', 'self-navigation'];

// The page is watched until 6.5 s after it loaded (at least 3 s), with no input; times are from
// the document's own start, so "more than 5 s" counts from load. Frames are taken as fast as
// the browser allows (at least 50 ms apart): three flashes a second need more than six samples a
// second to see. Each frame is kept only as the mean luminance of 16-pixel blocks; the full frames
// are kept until the end and written, at half size, only for a finding.
const WINDOW = 6500;
const MIN_WATCH = 3000;
const BLOCK = 16;
const MOVING_AFTER = 5000;
const CHANGE = 12;            // mean colour step (0-255, any channel) that counts as a block changing
const MIN_REGION = 12;        // blocks (about 55 x 55 px): smaller changes are spinners and carets
const FLASH_STEP = 0.1;       // WCAG: a change of 10% of maximum relative luminance
const FLASH_DARK = 0.8;       // ... where the darker state is below 0.80
const FLASH_FIELD = { width: 341, height: 256 }; // WCAG's 10-degree field at 1024 x 768
const MIN_FLASH_RATE = 8;     // frames a second below which a clean result proves nothing

function components(mask, columns, rows) {
  const seen = new Uint8Array(mask.length), found = [];
  for (let start = 0; start < mask.length; start++) {
    if (!mask[start] || seen[start]) continue;
    const stack = [start], cells = [];
    seen[start] = 1;
    while (stack.length) {
      const cell = stack.pop();
      cells.push(cell);
      const x = cell % columns, y = Math.floor(cell / columns);
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const nx = x + dx, ny = y + dy, next = ny * columns + nx;
          if (nx < 0 || ny < 0 || nx >= columns || ny >= rows || seen[next] || !mask[next]) continue;
          seen[next] = 1;
          stack.push(next);
        }
      }
    }
    const xs = cells.map(cell => cell % columns), ys = cells.map(cell => Math.floor(cell / columns));
    found.push({ cells, box: { x: Math.min(...xs) * BLOCK, y: Math.min(...ys) * BLOCK,
      width: (Math.max(...xs) - Math.min(...xs) + 1) * BLOCK, height: (Math.max(...ys) - Math.min(...ys) + 1) * BLOCK } });
  }
  return found;
}

// Opposing luminance changes of at least FLASH_STEP between local extremes, the darker below
// FLASH_DARK: the times of each block's transitions.
function transitions(frames, block) {
  const times = [];
  let reference = frames[0].grid.grid[block], direction = 0;
  for (const frame of frames.slice(1)) {
    const value = frame.grid.grid[block];
    const delta = value - reference;
    // Still moving the same way: the extreme moves with it.
    if (direction === 1 && delta > 0 || direction === -1 && delta < 0) reference = value;
    else if (Math.abs(delta) >= FLASH_STEP && Math.min(value, reference) < FLASH_DARK) {
      times.push(frame.time);
      direction = Math.sign(delta);
      reference = value;
    }
  }
  return times;
}

// The largest share of any FLASH_FIELD-sized area covered by blocks with more than six
// transitions (three flashes) inside one second.
function worstFlash(frames) {
  const { columns, rows } = frames[0].grid;
  const series = Array.from({ length: columns * rows }, (_, block) => transitions(frames, block));
  const fieldColumns = Math.round(FLASH_FIELD.width / BLOCK), fieldRows = Math.round(FLASH_FIELD.height / BLOCK);
  let worst = { share: 0 };
  for (const frame of frames) {
    const from = frame.time, to = from + 1000;
    const flashing = series.map(times => times.filter(time => time >= from && time < to).length > 6 ? 1 : 0);
    if (!flashing.some(Boolean)) continue;
    // Summed-area table over the blocks.
    const sums = new Int32Array((columns + 1) * (rows + 1));
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < columns; x++) {
        sums[(y + 1) * (columns + 1) + x + 1] = flashing[y * columns + x] + sums[y * (columns + 1) + x + 1] +
          sums[(y + 1) * (columns + 1) + x] - sums[y * (columns + 1) + x];
      }
    }
    for (let y = 0; y + fieldRows <= rows; y++) {
      for (let x = 0; x + fieldColumns <= columns; x++) {
        const at = (row, column) => sums[row * (columns + 1) + column];
        const count = at(y + fieldRows, x + fieldColumns) - at(y, x + fieldColumns) - at(y + fieldRows, x) + at(y, x);
        const share = count / (fieldColumns * fieldRows);
        if (share > worst.share) {
          worst = { share, from, box: { x: x * BLOCK, y: y * BLOCK, width: fieldColumns * BLOCK, height: fieldRows * BLOCK },
            transitions: Math.max(...series.filter((_, block) => flashing[block]).map(times =>
              times.filter(time => time >= from && time < to).length)) };
        }
      }
    }
  }
  return worst;
}

// What sits under a region, and the pause, stop or play controls and carousel controls near it.
const describeRegion = (page, box) => page.evaluate(({ x, y, width, height }) => {
  const label = node => (node.getAttribute('aria-label') || node.getAttribute('title') || node.innerText || node.value || '').trim().slice(0, 60);
  const visible = node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && node.getClientRects().length;
  const under = document.elementFromPoint(Math.min(innerWidth - 1, x + width / 2), Math.min(innerHeight - 1, y + height / 2));
  // The outermost carousel-like box (a BEM child such as alert-carousel__title matches too).
  const holder = '[aria-roledescription=carousel i],[class*=carousel i],[class*=slider i],[class*=slick i],[class*=swiper i],[class*=marquee i],marquee';
  let container = under?.closest(holder);
  while (container?.parentElement?.closest(holder)) container = container.parentElement.closest(holder);
  container = container || under?.closest('video,section,figure,article') || under;
  // Near the changing region or the box that holds it.
  const outer = container?.getBoundingClientRect();
  const area = outer ? { left: Math.min(x, outer.left), top: Math.min(y, outer.top),
    right: Math.max(x + width, outer.right), bottom: Math.max(y + height, outer.bottom) }
    : { left: x, top: y, right: x + width, bottom: y + height };
  const near = node => {
    const rect = node.getBoundingClientRect();
    return rect.right >= area.left - 120 && rect.left <= area.right + 120 && rect.bottom >= area.top - 120 && rect.top <= area.bottom + 120;
  };
  const controls = [...document.querySelectorAll('button,[role=button],a[href],input[type=button],[role=tab]')].filter(node => visible(node) && (near(node) || container?.contains(node)));
  const pause = controls.filter(node => /\b(pause|stop|play|resume)\b/i.test(label(node) + ' ' + node.className));
  const carousel = controls.filter(node => !pause.includes(node) &&
    /\b(prev|previous|next|slide|carousel|slick|swiper|dot|indicator)\b|[‹›«»←→]/i.test(label(node) + ' ' + node.className + ' ' + (node.getAttribute('role') || '')));
  const describe = node => ({ tag: node.localName, id: node.id, text: label(node) });
  return {
    element: container ? { tag: container.localName, id: container.id,
      text: container.getAttribute('aria-label') || [...container.classList].slice(0, 2).join('.') || label(container) } : null,
    pauseControls: pause.slice(0, 3).map(describe), carouselControls: carousel.slice(0, 3).map(describe),
    repeating: window.__assessEvidence?.timers.some(timer => timer.method === 'setInterval') ||
      document.getAnimations().some(animation => animation.effect?.getTiming().iterations === Infinity),
  };
}, box);

export async function run({ page, check, save }) {
  const [loaded, title] = await page.evaluate(() => [Math.round(performance.now()), document.title]);
  const started = Date.now() - loaded;
  const navigations = [];
  const onRequest = request => {
    if (request.isNavigationRequest() && request.frame() === page.mainFrame()) {
      navigations.push({ time: Date.now() - started, url: request.url() });
    }
  };
  page.on('request', onRequest);
  const frames = [];
  try {
    while (Date.now() - started < WINDOW || Date.now() - started - loaded < MIN_WATCH) {
      const begun = Date.now();
      const buffer = await page.screenshot({ caret: 'hide', timeout: 3000 }).catch(() => null);
      if (buffer) frames.push({ time: begun - started, buffer, grid: blockLuminance(decode(buffer), BLOCK) });
      const wait = 50 - (Date.now() - begun);
      if (wait > 0) await page.waitForTimeout(wait);
    }
  } finally {
    page.off('request', onRequest);
  }
  const keep = async (name, frame) => save(`${name}.png`, shrink(decode(frame.buffer), 2));
  const navigated = navigations[0];
  // Frames after a navigation show another document, not motion.
  const settled = navigated ? frames.filter(frame => frame.time < navigated.time) : frames;
  const rate = settled.length > 1 ? (settled.length - 1) / ((settled.at(-1).time - settled[0].time) / 1000) : 0;
  const sampling = { frames: settled.length, framesPerSecond: Math.round(rate * 10) / 10,
    fromMs: settled[0]?.time ?? loaded, toMs: settled.at(-1)?.time ?? loaded };

  await check('2.2.1', 'self-navigation', async () => {
    if (!navigated) return [true, { ...sampling, title, reason: 'The page neither reloaded nor navigated on its own while watched' }];
    const before = settled.at(-1);
    return [false, { ...sampling, after: navigated.time, url: navigated.url, element: { tag: 'page', text: title.slice(0, 70) || 'untitled page' },
      frames: before ? [await keep('timing-before-navigation', before)] : [],
      reason: `The page reloaded or navigated on its own ${(navigated.time / 1000).toFixed(1)} s after loading, with no input` }];
  });

  if (settled.length < 3) {
    await check('2.2.2', 'auto-moving-content', async () => [null, { ...sampling, reason: 'Too few frames before the page navigated' }]);
    await check('2.3.1', 'flash-threshold', async () => [null, { ...sampling, reason: 'Too few frames before the page navigated' }]);
    return;
  }

  const { columns, rows } = settled[0].grid;
  const lateMask = new Uint8Array(columns * rows);
  const changes = [];
  for (let index = 1; index < settled.length; index++) {
    const previous = settled[index - 1].grid.rgb, current = settled[index].grid.rgb;
    const changed = [];
    for (let block = 0; block < columns * rows; block++) {
      if (Math.max(...[0, 1, 2].map(c => Math.abs(current[block * 3 + c] - previous[block * 3 + c]))) <= CHANGE) continue;
      changed.push(block);
      if (settled[index].time >= MOVING_AFTER) lateMask[block] = 1;
    }
    changes.push({ index, time: settled[index].time, changed: new Set(changed) });
  }
  const regions = components(lateMask, columns, rows).filter(region => region.cells.length >= MIN_REGION);
  let moving = 0;
  for (const region of regions.slice(0, 3)) {
    // Frames in which the region changed, and the separate bursts they form.
    const active = changes.filter(change => region.cells.some(cell => change.changed.has(cell)));
    let bursts = 0;
    for (let index = 0; index < active.length; index++) {
      if (!index || active[index].index !== active[index - 1].index + 1) bursts++;
    }
    const span = active.length ? active.at(-1).time - active[0].time : 0;
    const around = await describeRegion(page, region.box).catch(() => ({ element: null, pauseControls: [], carouselControls: [], repeating: false }));
    // A panel that appears once after five seconds is not motion; repeated or long change is, and
    // so is one change on a page running an interval timer or an endless animation.
    if (bursts < 2 && span < 2000 && !around.repeating) continue;
    moving++;
    const first = active.find(change => change.time >= MOVING_AFTER) ?? active.at(-1);
    const evidence = { ...sampling, box: region.box, blocks: region.cells.length, bursts, changingMs: span,
      lastChangeMs: active.at(-1)?.time, element: around.element, pauseControls: around.pauseControls,
      carouselControls: around.carouselControls, repeating: around.repeating };
    const control = around.pauseControls.length || around.carouselControls.length;
    const frames = [await keep(`motion-${moving}-a`, settled[first.index - 1]), await keep(`motion-${moving}-b`, settled[first.index])];
    await check('2.2.2', 'auto-moving-content', async () => [control ? null : false, { ...evidence, frames,
      reason: around.pauseControls.length
        ? 'Content kept moving for more than 5 s; a pause, stop or play control sits near it: confirm it stops the motion'
        : around.carouselControls.length
          ? 'Content kept moving for more than 5 s; only carousel controls sit near it: confirm one of them pauses it'
          : 'Content kept moving for more than 5 s after the page loaded, with no pause, stop or hide control near it' }]);
  }
  if (!moving) await check('2.2.2', 'auto-moving-content', async () => [true,
    { ...sampling, reason: 'Nothing kept moving after 5 s with no input' }]);

  await check('2.3.1', 'flash-threshold', async () => {
    const worst = worstFlash(settled);
    const label = 'approximation of the general flash threshold';
    if (worst.share > 0.25) {
      const at = settled.findIndex(frame => frame.time >= worst.from);
      const frames = [];
      for (const [offset, frame] of settled.slice(at, at + 3).entries()) frames.push(await keep(`flash-${offset}`, frame));
      const around = await describeRegion(page, worst.box).catch(() => ({ element: null }));
      return [false, { ...sampling, box: worst.box, share: Math.round(worst.share * 100) / 100, transitions: worst.transitions,
        flashFromMs: worst.from, element: around.element, frames, label,
        reason: `More than three flashes in one second over ${Math.round(worst.share * 100)}% of a 341 x 256 area (${label}; red flashes are not measured)` }];
    }
    if (rate < MIN_FLASH_RATE) return [null, { ...sampling, label,
      reason: `Only ${sampling.framesPerSecond} frames a second were captured, too few to see more than three flashes a second` }];
    return [true, { ...sampling, share: Math.round(worst.share * 100) / 100, label,
      reason: `No area flashed more than three times in one second (${label})` }];
  });
}
