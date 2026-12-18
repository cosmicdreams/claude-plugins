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

// A smaller copy for evidence: the mean of each factor x factor block.
export function shrink(image, factor) {
  const width = Math.max(1, Math.floor(image.width / factor)), height = Math.max(1, Math.floor(image.height / factor));
  const target = new PNG({ width, height });
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const sum = [0, 0, 0];
      for (let dy = 0; dy < factor; dy++) {
        for (let dx = 0; dx < factor; dx++) {
          const [r, g, b] = pixel(image, x * factor + dx, y * factor + dy);
          sum[0] += r; sum[1] += g; sum[2] += b;
        }
      }
      const index = (y * width + x) * 4;
      for (let c = 0; c < 3; c++) target.data[index + c] = Math.round(sum[c] / factor / factor);
      target.data[index + 3] = 255;
    }
  }
  return PNG.sync.write(target, { deflateLevel: 2 });
}

const linear = Array.from({ length: 256 }, (_, value) => {
  const s = value / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
});
export const luminance = rgb => rgb.reduce((sum, channel, index) => sum + linear[channel] * [0.2126, 0.7152, 0.0722][index], 0);
export function ratio(first, second) {
  const a = luminance(first), b = luminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

export const distance = (a, b) => Math.max(...a.map((channel, index) => Math.abs(channel - b[index])));

// Mean relative luminance of each size x size block, sampled on a 4-pixel lattice: a frame small
// enough to keep dozens of per page while still seeing a block change or flash.
export function blockLuminance(image, size) {
  const columns = Math.floor(image.width / size), rows = Math.floor(image.height / size);
  const grid = new Float32Array(columns * rows), rgb = new Float32Array(columns * rows * 3);
  for (let row = 0; row < rows; row++) {
    for (let column = 0; column < columns; column++) {
      let sum = 0, count = 0;
      const block = row * columns + column, colour = [0, 0, 0];
      for (let y = row * size; y < (row + 1) * size; y += 4) {
        for (let x = column * size; x < (column + 1) * size; x += 4) {
          const value = pixel(image, x, y);
          sum += luminance(value);
          for (let c = 0; c < 3; c++) colour[c] += value[c];
          count++;
        }
      }
      grid[block] = sum / count;
      for (let c = 0; c < 3; c++) rgb[block * 3 + c] = colour[c] / count;
    }
  }
  // grid: mean relative luminance, for flashes; rgb: mean colour, for motion.
  return { columns, rows, size, grid, rgb };
}
