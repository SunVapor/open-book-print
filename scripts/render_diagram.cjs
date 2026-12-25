const fs = require('fs');
const path = require('path');

const RENDER_DIR = process.env.OPEN_BOOK_RENDER_DIR || path.join(__dirname, '..', '.render');
const { renderMermaidSVG } = require(path.join(RENDER_DIR, 'node_modules/beautiful-mermaid'));
const { Resvg } = require(path.join(RENDER_DIR, 'node_modules/@resvg/resvg-js'));

const BACKGROUND = '#ffffff';
const FOREGROUND = '#111111';
const FONT_FAMILY = process.env.OPEN_BOOK_FONT || 'Songti SC';
// Resvg 只加载显式给出的字体文件，缺字会显示方框。默认按常见系统路径探测，
// 用 OPEN_BOOK_FONT_FILES 覆盖时以它为准。
const FONT_CANDIDATES = [
  '/System/Library/Fonts/Supplemental/Songti.ttc',
  '/System/Library/Fonts/STHeiti Light.ttc',
  '/Library/Fonts/Arial Unicode.ttf',
  '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
  '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
  '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
  '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf',
  'C:\\Windows\\Fonts\\simsun.ttc',
];
const FONT_FILES = process.env.OPEN_BOOK_FONT_FILES
  ? process.env.OPEN_BOOK_FONT_FILES.split(',').map((item) => item.trim()).filter(Boolean)
  : FONT_CANDIDATES.filter((item) => fs.existsSync(item));

function parseHex(color) {
  const value = color.trim().replace('#', '');
  if (value.length === 3) {
    return value.split('').map((part) => parseInt(part + part, 16));
  }
  return [0, 2, 4].map((index) => parseInt(value.slice(index, index + 2), 16));
}

function toHex(components) {
  return '#' + components.map((value) => Math.round(value).toString(16).padStart(2, '0')).join('');
}

function mix(colorA, percent, colorB) {
  const a = parseHex(colorA);
  const b = parseHex(colorB);
  const ratio = percent / 100;
  return toHex(a.map((value, index) => value * ratio + b[index] * (1 - ratio)));
}

function collectVariables(svg) {
  const variables = new Map();
  const declarations = svg.match(/--[a-zA-Z0-9_-]+\s*:\s*[^;}"']+/g) || [];
  for (const declaration of declarations) {
    const separator = declaration.indexOf(':');
    variables.set(declaration.slice(0, separator).trim(), declaration.slice(separator + 1).trim());
  }
  variables.set('--bg', BACKGROUND);
  variables.set('--fg', FOREGROUND);
  return variables;
}

function resolveColor(value, variables, depth = 0) {
  if (depth > 12) {
    throw new Error('CSS 变量解析层数过深：' + value);
  }
  const trimmed = value.trim();
  const varMatch = trimmed.match(/^var\(\s*(--[a-zA-Z0-9_-]+)\s*(?:,\s*(.*))?\)$/s);
  if (varMatch) {
    const defined = variables.get(varMatch[1]);
    if (defined !== undefined && !varMatch[2]) {
      return resolveColor(defined, variables, depth + 1);
    }
    if (varMatch[2]) {
      return resolveColor(varMatch[2], variables, depth + 1);
    }
    return FOREGROUND;
  }
  const mixMatch = trimmed.match(/^color-mix\(\s*in srgb\s*,\s*(.*?)\s+([\d.]+)%\s*,\s*(.*?)\s*\)$/s);
  if (mixMatch) {
    const left = resolveColor(mixMatch[1], variables, depth + 1);
    const right = resolveColor(mixMatch[3], variables, depth + 1);
    return mix(left, Number(mixMatch[2]), right);
  }
  const nested = trimmed.match(/^(.*?)\s+(var\(.*\))$/s);
  if (nested) {
    return resolveColor(nested[2], variables, depth + 1);
  }
  return trimmed;
}

// Resvg 不解析 CSS 自定义属性，var(--x) 会回退成黑色填充，节点整块变黑。
// 先把变量与 color-mix() 全部展开成字面色值，再交给 Resvg。
function inlineVariables(svg) {
  const variables = collectVariables(svg);
  let body = svg.replace(/<style>[\s\S]*?<\/style>/g, '');
  body = body.replace(/var\(\s*(--[a-zA-Z0-9_-]+)\s*(?:,\s*([^)]*))?\)/g, (whole, name, fallback) => {
    const defined = variables.get(name);
    if (defined === undefined && fallback === undefined) {
      return FOREGROUND;
    }
    return resolveColor(defined === undefined ? fallback : defined, variables);
  });
  body = body.replace(/<svg([^>]*?)style="[^"]*"/, '<svg$1');
  body = body.replace(/<svg([^>]*?)>/, `<svg$1 font-family="${FONT_FAMILY}">`);
  body = body.replace(
    /(<svg[^>]*>)/,
    `$1<rect x="0" y="0" width="100%" height="100%" fill="${BACKGROUND}" />`
  );
  return body;
}

const input = process.argv[2];
const output = process.argv[3];
const source = fs.readFileSync(input, 'utf8');
const raw = input.endsWith('.mmd')
  ? renderMermaidSVG(source, {
      bg: BACKGROUND,
      fg: FOREGROUND,
      font: FONT_FAMILY,
      padding: 8,
      layerSpacing: 12,
      nodeSpacing: 14,
    })
  : source;
const svg = inlineVariables(raw);
const renderer = new Resvg(svg, {
  font: {
    fontFiles: FONT_FILES,
    loadSystemFonts: false,
    defaultFontFamily: FONT_FAMILY,
  },
  fitTo: { mode: 'width', value: 1800 },
});
fs.writeFileSync(output, renderer.render().asPng());
