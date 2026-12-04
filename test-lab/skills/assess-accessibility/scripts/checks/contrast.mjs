import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { bounds, crop, decode, distance, pixel, ratio } from './pixels.mjs';

const screenshot = { fullPage: true, scale: 'css', animations: 'disabled', caret: 'hide', timeout: 25000 };

function measureText(foreground, background, mask, rects, color, opacity) {
  let samples = 0;
  let area = 0;
  const glyphs = new Set();
  const mismatches = [];
  let worst;
  const marker = [17, 239, 97];
  for (const rect of rects) {
    area += rect.width * rect.height;
    for (let y = rect.y; y < rect.y + rect.height; y++) {
      for (let x = rect.x; x < rect.x + rect.width; x++) {
        const behind = pixel(background, x, y);
        const drawn = pixel(foreground, x, y);
        const marked = pixel(mask, x, y);
        // A separate coloured glyph mask identifies even text painted in its background
        // colour. Use the fully painted text colour to evaluate each covered background,
        // excluding antialiasing from the contrast ratio itself.
        const markerDelta = marker.map((channel, i) => channel - behind[i]);
        const paintDelta = marked.map((channel, i) => channel - behind[i]);
        const denominator = markerDelta.reduce((sum, value) => sum + value ** 2, 0);
        const coverage = denominator ? paintDelta.reduce((sum, value, i) => sum + value * markerDelta[i], 0) / denominator : 0;
        const expectedMark = behind.map((channel, i) => channel + markerDelta[i] * coverage);
        const solid = color.map((channel, i) => Math.round(channel * opacity + behind[i] * (1 - opacity)));
        const strength = Math.max(0, Math.min(1, coverage / opacity));
        const expectedDrawn = behind.map((channel, i) => channel + (solid[i] - channel) * strength);
        const maskMatches = coverage >= -0.02 && coverage <= 1.04 && distance(marked, expectedMark) <= 10;
        if (!maskMatches || coverage < 0.10) {
          if ((!maskMatches && distance(marked, behind) > 10) || distance(drawn, expectedDrawn) > 10) {
            mismatches.push([x, y]);
          }
          continue;
        }
        if (distance(drawn, expectedDrawn) > 18) {
          mismatches.push([x, y]);
          continue;
        }
        if (coverage >= 0.20) glyphs.add(y * foreground.width + x);
        samples++;
        const contrast = ratio(solid, behind);
        if (!worst || contrast < worst.ratio) worst = { ratio: contrast, foreground: solid, background: behind, x, y };
      }
    }
  }
  // Browsers may blend some glyph fringes in a different colour space. Pixels
  // adjacent to a confirmed glyph are poor evidence of background motion.
  const adjacentToGlyph = ([x, y]) => {
    for (let dy = -2; dy <= 2; dy++) {
      for (let dx = -2; dx <= 2; dx++) {
        if (x + dx >= 0 && x + dx < foreground.width && glyphs.has((y + dy) * foreground.width + x + dx)) return true;
      }
    }
    return false;
  };
  const changedBackground = mismatches.filter(point => !adjacentToGlyph(point)).length;
  return { samples, changedBackground, unstable: changedBackground > Math.max(8, area * 0.02), ...worst };
}

function measureBorder(image, box, color, widths) {
  let worst;
  const { x, y, width, height } = box;
  for (const [side, thickness] of widths.entries()) {
    if (thickness < 1) continue;
    for (const part of [0.25, 0.5, 0.75]) {
      const cx = x + Math.floor(width * part), cy = y + Math.floor(height * part);
      const points = [
        [[cx, y], [cx, y - 1]], [[x + width - 1, cy], [x + width, cy]],
        [[cx, y + height - 1], [cx, y + height]], [[x, cy], [x - 1, cy]],
      ][side];
      const [edge, outside] = points;
      if (outside[0] < 0 || outside[1] < 0 || outside[0] >= image.width || outside[1] >= image.height) continue;
      const front = pixel(image, ...edge), back = pixel(image, ...outside);
      if (distance(front, color[side]) > 8) continue;
      const contrast = ratio(front, back);
      if (!worst || contrast < worst.ratio) worst = { ratio: contrast, foreground: front, background: back, x: edge[0], y: edge[1] };
    }
  }
  return worst;
}

export async function captureContrast(page, folder, prefix) {
  await page.evaluate(() => scrollTo(0, 0));
  // Apply screenshot CSS in both frames to keep fixed scroll positions and transitions stable.
  const animationStyle = '* { animation-play-state: paused !important; transition: none !important; }';
  const colorStyle = '* { -webkit-text-fill-color: transparent !important; text-shadow: none !important; } svg text { fill: transparent !important; }';
  const markerStyle = '* { -webkit-text-fill-color: rgb(17,239,97) !important; text-shadow: none !important; } svg text { fill: rgb(17,239,97) !important; }';
  const inventory = await page.evaluate(() => {
    const boxes = rect => ({ x: rect.x + scrollX, y: rect.y + scrollY, width: rect.width, height: rect.height });
    const selector = node => [node.localName, ...[...node.classList].filter(name => !/^(is-|js-)/.test(name)).sort().slice(0, 4).map(name => '.' + name)].join('');
    const rgb = color => /^rgba?\(/.test(color) ? color.match(/[\d.]+/g).map(Number) : [];
    const range = document.createRange();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const text = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent.trim()) continue;
      const parent = node.parentElement;
      if (parent.closest('script,style,noscript,template,svg title,svg desc')) continue;
      const style = getComputedStyle(parent);
      if (style.visibility !== 'visible') continue;
      range.selectNodeContents(node);
      let rects = [...range.getClientRects()].filter(rect => rect.width > 0 && rect.height > 0).map(boxes);
      if (!rects.length) continue;
      let opacity = 1;
      let uncertain = null;
      for (let element = parent; element; element = element.parentElement) {
        const presentation = getComputedStyle(element);
        opacity *= Number(presentation.opacity);
        if (presentation.mixBlendMode !== 'normal' || presentation.filter !== 'none' || presentation.backgroundClip === 'text' ||
            presentation.clipPath !== 'none' || presentation.clip !== 'auto') uncertain = 'Blending, filters or clipping affect glyph paint';
        if (element === parent && parent.namespaceURI !== 'http://www.w3.org/2000/svg' || element === document.body || element === document.documentElement) continue;
        const clipX = /^(hidden|clip|auto|scroll)$/.test(presentation.overflowX);
        const clipY = /^(hidden|clip|auto|scroll)$/.test(presentation.overflowY);
        if (!clipX && !clipY) continue;
        const clip = boxes(element.getBoundingClientRect());
        rects = rects.map(rect => {
          const x = clipX ? Math.max(rect.x, clip.x) : rect.x;
          const y = clipY ? Math.max(rect.y, clip.y) : rect.y;
          return { x, y, width: (clipX ? Math.min(rect.x + rect.width, clip.x + clip.width) : rect.x + rect.width) - x,
            height: (clipY ? Math.min(rect.y + rect.height, clip.y + clip.height) : rect.y + rect.height) - y };
        }).filter(rect => rect.width > 0 && rect.height > 0);
      }
      if (!opacity || !rects.length) continue;
      const color = rgb(parent.namespaceURI === 'http://www.w3.org/2000/svg' ? style.fill : style.webkitTextFillColor);
      const size = parseFloat(style.fontSize), weight = Number(style.fontWeight);
      text.push({ selector: selector(parent), id: parent.id, text: node.textContent.trim(), rects, color: color.slice(0, 3),
        opacity: opacity * (color[3] ?? 1), fontSize: size, fontWeight: weight,
        threshold: size >= 24 || (size >= 56 / 3 && weight >= 700) ? 3 : 4.5, uncertain,
        textShadow: style.textShadow });
    }
    const controls = [...document.querySelectorAll('button,input:not([type=hidden]),select,textarea,[role=button],[role=checkbox],[role=radio],[role=switch]')]
      .filter(node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true }))
      .map(node => {
        const style = getComputedStyle(node);
        const sides = ['Top', 'Right', 'Bottom', 'Left'];
        return { selector: selector(node), id: node.id, text: node.innerText || node.getAttribute('aria-label') || '',
          box: boxes(node.getBoundingClientRect()), colors: sides.map(side => rgb(style['border' + side + 'Color'])),
          widths: sides.map(side => parseFloat(style['border' + side + 'Width'])), disabled: node.matches(':disabled,[aria-disabled=true]') };
      });
    return { text, controls };
  });
  const style = await page.addStyleTag({ content: animationStyle });
  let foreground, background, mask;
  try {
    foreground = decode(await page.screenshot(screenshot));
    background = decode(await page.screenshot({ ...screenshot, style: colorStyle }));
    mask = decode(await page.screenshot({ ...screenshot, style: markerStyle }));
  } finally {
    await style.evaluate(node => node.remove());
  }
  const sameDimensions = [background, mask].every(image => image.width === foreground.width && image.height === foreground.height);
  const rows = [];
  for (const [index, node] of inventory.text.entries()) {
    const { rects, color, opacity, uncertain, ...metadata } = node;
    const areas = rects.map(rect => bounds(foreground, rect)).filter(Boolean);
    const copies = [];
    let measurement = {};
    if (sameDimensions && areas.length && color.length === 3 && opacity && !uncertain) {
      measurement = measureText(foreground, background, mask, areas, color, opacity);
    }
    if (areas.length) {
      const x = Math.min(...areas.map(box => box.x)), y = Math.min(...areas.map(box => box.y));
      const box = { x, y, width: Math.max(...areas.map(box => box.x + box.width)) - x,
        height: Math.max(...areas.map(box => box.y + box.height)) - y };
      const full = `text-${index}.png`, clear = `text-${index}-background.png`;
      await writeFile(join(folder, full), crop(foreground, box));
      copies.push(join(prefix, full));
      if (sameDimensions) {
        await writeFile(join(folder, clear), crop(background, box));
        copies.push(join(prefix, clear));
      }
    }
    const reason = uncertain || (!sameDimensions ? 'Screenshot geometry changed' : !measurement.samples
      ? 'No distinguishable glyph pixels or unsupported foreground paint' : measurement.unstable
        ? 'Paint changed outside the isolated glyphs between captures' : metadata.textShadow !== 'none'
        ? 'Text shadow may supply contrast' : null);
    rows.push({ criterion: '1.4.3', ...metadata, ...measurement, crops: copies,
      result: reason ? 'inconclusive' : measurement.ratio >= node.threshold ? 'pass' : 'fail', reason });
  }
  for (const [index, control] of inventory.controls.entries()) {
    const { box, colors, widths, disabled, ...metadata } = control;
    const checked = bounds(foreground, box);
    const padded = bounds(foreground, { x: box.x - 4, y: box.y - 4, width: box.width + 8, height: box.height + 8 });
    const measurement = !disabled && checked ? measureBorder(foreground, checked, colors, widths) : null;
    const file = `control-${index}.png`;
    if (padded) await writeFile(join(folder, file), crop(foreground, padded));
    rows.push({ criterion: '1.4.11', kind: 'control-border', ...metadata, ...measurement, threshold: 3,
      crops: padded ? [join(prefix, file)] : [], result: measurement ? measurement.ratio >= 3 ? 'pass' : 'fail' : 'inconclusive',
      reason: measurement ? 'Candidate border; review whether the boundary is needed to identify the control'
        : disabled ? 'Disabled control' : 'No isolatable painted border' });
  }
  return { rows, screenshot: foreground };
}
