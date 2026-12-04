import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';

const require = createRequire(import.meta.url);
// Playwright pins and ships this PNG codec for its own screenshot comparisons.
const { PNG } = require(join(dirname(require.resolve('playwright-core/package.json')), 'lib/utilsBundle.js'));
export const decode = buffer => PNG.sync.read(buffer);
export const pixel = (image, x, y) => {
  const index = (y * image.width + x) * 4;
  return [image.data[index], image.data[index + 1], image.data[index + 2]];
};

export function bounds(image, box) {
  const x = Math.max(0, Math.floor(box.x));
  const y = Math.max(0, Math.floor(box.y));
  const width = Math.min(image.width, Math.ceil(box.x + box.width)) - x;
  const height = Math.min(image.height, Math.ceil(box.y + box.height)) - y;
  return width > 0 && height > 0 ? { x, y, width, height } : null;
}

export function crop(image, { x, y, width, height }) {
  const target = new PNG({ width, height });
  PNG.bitblt(image, target, x, y, width, height, 0, 0);
  return PNG.sync.write(target, { deflateLevel: 2 });
}

const linear = Array.from({ length: 256 }, (_, value) => {
  const s = value / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
});
const luminance = rgb => rgb.reduce((sum, channel, index) => sum + linear[channel] * [0.2126, 0.7152, 0.0722][index], 0);
export function ratio(first, second) {
  const a = luminance(first), b = luminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

export const distance = (a, b) => Math.max(...a.map((channel, index) => Math.abs(channel - b[index])));
