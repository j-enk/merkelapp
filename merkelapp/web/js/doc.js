// Label documents: model, layout rules and SVG. All lengths in mm, font sizes in pt.
// The SVG produced here is what the editor shows AND what the server prints (resvg, 180 dpi).

export const DOT = 25.4 / 180;            // one print dot in mm
export const PT = 25.4 / 72;              // one point in mm
export const MARGIN = 2.0;                // free space before the first and after the last element (mm)
export const LINE = 1.17;                 // line height (× font size)
export const CAP = 0.36;                  // baseline below the line centre (× font size): centres capitals
export const GAP = 1.0;                   // gap between elements placed side by side
export const MIN_LENGTH = 6;

export let TAPES = {};                    // key -> {width, margin, printable, name}
export function setTapes(list) { TAPES = Object.fromEntries(list.map(t => [t.key, t])); }

let nextId = 1;
export const uid = () => Date.now().toString(36) + (nextId++).toString(36);
export const clone = o => JSON.parse(JSON.stringify(o));
const snapDot = v => Math.round(v / DOT) * DOT;

// ---------------------------------------------------------------- fonts (the server's font files)

const loaded = new Map();                 // "family|b|i" -> Promise
let onFontLoaded = () => {};
export function setFontListener(fn) { onFontLoaded = fn; }

export function ensureFont(family, bold = false, italic = false) {
  const key = `${family}|${bold ? 1 : 0}|${italic ? 1 : 0}`;
  if (loaded.has(key)) return loaded.get(key);
  const url = `/api/font?family=${encodeURIComponent(family)}&bold=${bold}&italic=${italic}`;
  const face = new FontFace(family, `url(${url})`, { weight: bold ? '700' : '400', style: italic ? 'italic' : 'normal' });
  const p = face.load().then(f => { document.fonts.add(f); measureCache.clear(); onFontLoaded(); return true; })
    .catch(() => false);
  loaded.set(key, p);
  return p;
}

const measureCache = new Map();
const ctx = document.createElement('canvas').getContext('2d');
// width in mm of `text` at `sizePt`
export function textWidth(text, family, sizePt, bold, italic) {
  const key = [text, family, sizePt, bold, italic].join('\u0001');
  let w = measureCache.get(key);
  if (w === undefined) {
    ensureFont(family, bold, italic);
    ctx.font = `${italic ? 'italic ' : ''}${bold ? '700 ' : '400 '}100px "${family}"`;
    w = ctx.measureText(text).width / 100 * sizePt * PT;
    measureCache.set(key, w);
  }
  return w;
}

// ---------------------------------------------------------------- codes (modules from the server)

const codes = new Map();                  // "qr|data" -> {size, rows} | {modules} | {error}
let onCode = () => {};
export function setCodeListener(fn) { onCode = fn; }
export function codeFor(kind, data) {
  if (!data) return { error: 'Tom' };
  const key = kind + '|' + data;
  if (!codes.has(key)) {
    codes.set(key, { pending: true });
    fetch(`/api/barcode?kind=${kind === 'qr' ? 'qr' : 'code128'}&data=${encodeURIComponent(data)}`)
      .then(async r => codes.set(key, r.ok ? await r.json() : { error: (await r.json()).detail }))
      .catch(e => codes.set(key, { error: String(e) }))
      .finally(() => onCode());
  }
  return codes.get(key);
}

// ---------------------------------------------------------------- creating elements

export function newDoc(tape) { return { tape, segments: [newSegment(tape)], cuts: [] }; }
export function newSegment(tape, withText = true) {
  const s = { length: null, items: [] };
  if (withText) s.items.push(newItem('text', tape, s, { text: '' }));
  return s;
}

export const CODE_GAP = 2.6;             // free space next to QR codes and barcodes (quiet zone, print check)
const isCode = t => t === 'qr' || t === 'barcode';
export function freeX(seg, type = null) {
  const items = seg.items.filter(i => i.type !== 'frame');
  if (!items.length) return MARGIN;
  const last = items.reduce((a, b) => (a.x + a.w >= b.x + b.w ? a : b));
  return last.x + last.w + (isCode(type) || isCode(last.type) ? CODE_GAP : GAP);
}

export function newItem(type, tape, seg, props = {}) {
  const t = TAPES[tape];
  const base = { id: uid(), type, x: freeX(seg, type), y: t.margin, w: 10, h: t.printable };
  if (type === 'text') Object.assign(base, { text: 'Tekst', font: 'Liberation Sans', size: 12, bold: false,
    italic: false, underline: false, align: 'left', valign: 'middle', autoSize: true, autoWidth: true });
  if (type === 'symbol') Object.assign(base, { char: '⭐' });
  if (type === 'icon') Object.assign(base, { ref: '', nodes: [], stroke: false, weight: 2 });
  if (type === 'qr') Object.assign(base, { data: 'https://' });
  if (type === 'barcode') Object.assign(base, { data: '12345678', showText: true, module: 2 });
  if (type === 'image') Object.assign(base, { src: '', orig: '', threshold: 128, dither: false, ratio: 1 });
  if (type === 'frame') Object.assign(base, { x: 1, w: 10, stroke: 0.4, radius: 1.0, autoFit: true });
  return Object.assign(base, props);
}

// ---------------------------------------------------------------- layout

export function contentEnd(seg) {
  const ends = seg.items.filter(i => i.type !== 'frame').map(i => i.x + i.w + (isCode(i.type) ? CODE_GAP - MARGIN : 0));
  return ends.length ? Math.max(...ends) : MARGIN;
}
export const EMPTY_LENGTH = 30;          // an empty label is shown this long (room to start typing)
export function segLength(seg) {
  if (seg.length) return seg.length;
  if (seg.items.every(i => i.type === 'text' && !(i.text || '').trim())) return EMPTY_LENGTH;
  const fr = seg.items.filter(i => i.type === 'frame').map(i => i.x + i.w + 1);
  return Math.max(MIN_LENGTH, contentEnd(seg) + MARGIN, ...fr);
}
export const lines = text => (text || '').replace(/\n+$/, '').split('\n');

// ---------------------------------------------------------------- rich text
// A text element has a base style (font, size, bold, italic, underline) and optionally `runs`: [{text, ...overrides}]
// that together spell `text`. Overrides are stored only where they differ from the base; without any, `runs` is absent.

export const STYLE_KEYS = ['font', 'size', 'bold', 'italic', 'underline'];
export const runsOf = it => (it.runs && it.runs.length ? it.runs : [{ text: it.text || '' }]);
export const effStyle = (it, r) => Object.fromEntries(STYLE_KEYS.map(k => [k, r[k] ?? it[k]]));

export function normRuns(it) {
  const out = [];
  for (const r of runsOf(it)) {
    if (!r.text) continue;
    const o = { text: r.text };
    for (const k of STYLE_KEYS) if (r[k] !== undefined && r[k] !== it[k]) o[k] = r[k];
    const p = out[out.length - 1];
    if (p && STYLE_KEYS.every(k => p[k] === o[k])) p.text += o.text; else out.push(o);
  }
  it.text = out.map(r => r.text).join('');
  if (out.some(r => STYLE_KEYS.some(k => r[k] !== undefined))) it.runs = out; else delete it.runs;
  return it;
}

function splitRuns(runs, pos) {
  const out = []; let i = 0;
  for (const r of runs) {
    const e = i + r.text.length;
    if (pos > i && pos < e) out.push({ ...r, text: r.text.slice(0, pos - i) }, { ...r, text: r.text.slice(pos - i) });
    else out.push({ ...r });
    i = e;
  }
  return out;
}
const overrides = r => Object.fromEntries(STYLE_KEYS.filter(k => r[k] !== undefined).map(k => [k, r[k]]));

// replace text[start, end) with str; the new text takes the style of the character before (or `style` on top)
export function spliceText(it, start, end, str, style = null) {
  const runs = splitRuns(splitRuns(runsOf(it), start), end);
  const out = []; let pos = 0, inherit = null, at = -1;
  for (const r of runs) {
    const e = pos + r.text.length;
    if (e <= start) { out.push(r); if (r.text.length) inherit = r; }
    else if (pos >= end) { if (at < 0) { at = out.length; if (!inherit) inherit = r; } out.push(r); }
    pos = e;
  }
  if (at < 0) at = out.length;
  if (str) out.splice(at, 0, { ...(inherit ? overrides(inherit) : {}), ...(style || {}), text: str });
  it.runs = out;
  return normRuns(it);
}

// set style keys for text[start, end); the whole text (or start == null) changes the base style
export function styleRange(it, start, end, patch) {
  const len = (it.text || '').length;
  if (start == null || (start <= 0 && end >= len) || start >= end) {
    Object.assign(it, patch);
    if (it.runs) for (const r of it.runs) for (const k of Object.keys(patch)) delete r[k];
  } else {
    const runs = splitRuns(splitRuns(runsOf(it), start), end);
    let pos = 0;
    for (const r of runs) { const e = pos + r.text.length; if (pos >= start && e <= end) Object.assign(r, patch); pos = e; }
    it.runs = runs;
  }
  if ('size' in patch) it.autoSize = false;
  return normRuns(it);
}

// style of text[start, end): value per key, or null where it is mixed
export function rangeStyle(it, start = null, end = null) {
  const len = (it.text || '').length;
  if (start == null) { start = 0; end = len; }
  if (start === end) { start = Math.max(0, start - 1); end = Math.min(len, start + 1); }
  const out = {}; let pos = 0, first = true;
  for (const r of runsOf(it)) {
    const e = pos + r.text.length;
    if ((e > start && pos < end) || (len === 0)) {
      const st = effStyle(it, r);
      for (const k of STYLE_KEYS) out[k] = first ? st[k] : out[k] === st[k] ? out[k] : null;
      first = false;
    }
    pos = e;
  }
  return first ? effStyle(it, {}) : out;
}

export function scaleSizes(it, k) {
  if (it.runs) for (const r of it.runs) if (r.size) r.size = Math.max(3, Math.round(r.size * k * 2) / 2);
}

// the displayed lines, each a list of {text, st} pieces (st = effective style); trailing empty lines are dropped
export function lineRuns(it) {
  const n = lines(it.text).length, out = [[]];
  for (const r of runsOf(it)) {
    const st = effStyle(it, r), parts = r.text.split('\n');
    parts.forEach((p, i) => {
      if (i > 0) out.push([]);
      if (p) out[out.length - 1].push({ text: p, st });
    });
    if (!r.text && !out[out.length - 1].length) out[out.length - 1].push({ text: '', st });
  }
  return out.slice(0, n).map(l => (l.length ? l : [{ text: '', st: effStyle(it, {}) }]));
}
export const lineHeights = it => lineRuns(it).map(l => Math.max(...l.map(p => p.st.size)) * PT * LINE);
const lineWidth = l => l.reduce((a, p) => a + textWidth(p.text, p.st.font, p.st.size, p.st.bold, p.st.italic), 0);

// natural width of an element (mm) or null = keep
function wantedWidth(it, tape) {
  const t = TAPES[tape];
  if (it.type === 'text' && it.autoWidth) {
    const w = Math.max(...lineRuns(it).map(lineWidth));
    return Math.max(3, w + 0.4);
  }
  if (it.type === 'symbol') return Math.max(2, textWidth(it.char, 'Noto Emoji', symbolSize(it), false, false) + 0.4);
  if (it.type === 'qr') {
    const c = codeFor('qr', it.data);
    if (c.size) {
      const k = Math.max(1, Math.floor((it.h + 1e-6) / DOT / c.size));   // whole dots per module
      return c.size * k * DOT;
    }
    return it.h;
  }
  if (it.type === 'barcode') {
    const c = codeFor('code128', it.data);
    return c.modules ? c.modules.length * (it.module || 2) * DOT : Math.max(it.w, 20);
  }
  if (it.type === 'image') return it.h * (it.ratio || 1);
  if (it.type === 'icon') return it.h;
  return null;
}

export const symbolSize = it => it.h / PT * 0.9;

// Re-apply the automatic rules: font size from the number of lines, widths from content, elements to the right
// move along, frames around the content. Mutates seg.
export function layout(seg, tape) {
  const t = TAPES[tape];
  const items = seg.items.filter(i => i.type !== 'frame').sort((a, b) => a.x - b.x);
  for (const it of items) {
    if (it.type === 'text' && it.autoSize) {
      const n = lines(it.text).length;
      it.size = Math.max(4, Math.round(t.printable / (n * LINE) / PT * 2) / 2);
      it.y = t.margin; it.h = t.printable;
    }
    if (it.type === 'text') {
      const need = lineHeights(it).reduce((a, b) => a + b, 0);
      if (it.h < need) { const c = it.y + it.h / 2; it.h = need; it.y = c - need / 2; }
    }
    if (it.type === 'qr') {
      const w = wantedWidth(it, tape);
      it.h = w;
    }
    if (it.type === 'qr' || it.type === 'barcode') { it.x = snapDot(it.x); it.y = snapDot(it.y); }
    const w = wantedWidth(it, tape);
    if (w == null || Math.abs(w - it.w) < 0.01) continue;
    const oldRight = it.x + it.w, delta = w - it.w;
    let anchor = it.x;
    if (it.type === 'text' && !it.autoSize && it.align === 'center') anchor = it.x - delta / 2;
    if (it.type === 'text' && it.align === 'right' && !it.autoSize) anchor = it.x - delta;
    it.x = Math.max(0, anchor); it.w = w;
    for (const o of items) if (o !== it && o.x >= oldRight - 0.2) o.x += delta;
  }
  for (const f of seg.items.filter(i => i.type === 'frame' && i.autoFit)) {
    f.x = 1; f.y = t.margin; f.h = t.printable; f.w = Math.max(4, contentEnd(seg) + MARGIN - 2);
  }
  return seg;
}

export function arrange(seg, tape) {
  const t = TAPES[tape];
  let x = MARGIN, prev = null;
  for (const it of seg.items.filter(i => i.type !== 'frame').sort((a, b) => a.x - b.x)) {
    if (prev) x += isCode(prev.type) || isCode(it.type) ? CODE_GAP : GAP;
    it.x = x; it.y = t.margin + Math.max(0, (t.printable - it.h) / 2);
    x += it.w; prev = it;
  }
  return layout(seg, tape);
}

// Different tape: everything scales with the printable height.
export function convertTape(doc, to) {
  const from = doc.tape;
  if (from === to || !TAPES[from] || !TAPES[to]) { doc.tape = to; return doc; }
  const a = TAPES[from], b = TAPES[to], k = b.printable / a.printable;
  for (const seg of doc.segments) {
    for (const it of seg.items) {
      it.x = MARGIN + (it.x - MARGIN) * k; it.w *= k;
      it.y = b.margin + (it.y - a.margin) * k; it.h *= k;
      if (it.type === 'text' && !it.autoSize) { it.size = Math.max(4, Math.round(it.size * k * 2) / 2); scaleSizes(it, k); }
      if (it.type === 'frame') it.stroke = Math.max(0.2, it.stroke * Math.min(1, k));
    }
    if (seg.length) seg.length *= k;
    layout(seg, to);
  }
  doc.tape = to;
  return doc;
}

export function isEmpty(seg) {
  return seg.items.every(i => i.type === 'text' && !(i.text || '').trim());
}

// ---------------------------------------------------------------- SVG

const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
// only embedded pictures: a document from elsewhere must not add markup, load addresses or point to files
const safeSrc = s => (typeof s === 'string' && /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(s) ? s : null);
const n = v => (Math.round(v * 1000) / 1000).toString();

// top of the text block inside the element's box (vertical alignment)
export function textTop(it, total = lineHeights(it).reduce((a, b) => a + b, 0)) {
  return it.valign === 'top' ? it.y : it.valign === 'bottom' ? it.y + it.h - total : it.y + it.h / 2 - total / 2;
}

// place an element at the top / middle / bottom of the printable band
export function placeV(it, tape, where) {
  const t = TAPES[tape];
  it.y = where === 'top' ? t.margin : where === 'bottom' ? t.margin + t.printable - it.h : t.margin + (t.printable - it.h) / 2;
  if (it.type === 'qr' || it.type === 'barcode') it.y = snapDot(it.y);
}

function textSvg(it, ink) {
  const ls = lineRuns(it), hs = lineHeights(it), total = hs.reduce((a, b) => a + b, 0);
  const [x, anchor] = it.align === 'center' ? [it.x + it.w / 2, 'middle'] : it.align === 'right' ? [it.x + it.w, 'end'] : [it.x, 'start'];
  let top = textTop(it, total);
  const spans = ls.map((l, i) => {
    const y = top + hs[i] / 2 + CAP * (hs[i] / LINE);
    top += hs[i];
    // underline is set per piece: a decoration on an outer element cannot be switched off inside it
    const pieces = l.map(p => {
      const a = [];
      if (p.st.font !== it.font) a.push(`font-family="${esc(p.st.font)}"`);
      if (p.st.size !== it.size) a.push(`font-size="${n(p.st.size * PT)}"`);
      if (!!p.st.bold !== !!it.bold) a.push(`font-weight="${p.st.bold ? 700 : 400}"`);
      if (!!p.st.italic !== !!it.italic) a.push(`font-style="${p.st.italic ? 'italic' : 'normal'}"`);
      if (p.st.underline) a.push('text-decoration="underline"');
      return `<tspan${a.length ? ' ' + a.join(' ') : ''}>${esc(p.text) || ' '}</tspan>`;
    }).join('');
    return `<tspan x="${n(x)}" y="${n(y)}">${pieces}</tspan>`;
  }).join('');
  return `<text xml:space="preserve" font-family="${esc(it.font)}" font-size="${n(it.size * PT)}" font-weight="${it.bold ? 700 : 400}"` +
    ` font-style="${it.italic ? 'italic' : 'normal'}" text-anchor="${anchor}" fill="${ink}">${spans}</text>`;
}

function qrSvg(it, ink) {
  const c = codeFor('qr', it.data);
  if (!c.rows) return placeholder(it, c.error ? '!' : '…');
  const s = Math.min(it.w, it.h) / c.size;
  let d = '';
  c.rows.forEach((row, r) => {
    for (let x = 0; x < row.length;) {
      if (row[x] !== '1') { x++; continue; }
      let e = x; while (e < row.length && row[e] === '1') e++;
      d += `M${n(it.x + x * s)} ${n(it.y + r * s)}h${n((e - x) * s)}v${n(s)}h${n(-(e - x) * s)}z`;
      x = e;
    }
  });
  return `<path d="${d}" fill="${ink}" shape-rendering="crispEdges"/>`;
}

function barcodeSvg(it, ink) {
  const c = codeFor('code128', it.data);
  if (!c.modules) return placeholder(it, c.error ? '!' : '…');
  const m = it.w / c.modules.length, th = it.showText ? Math.min(it.h * 0.24, 3.2) : 0;
  const bh = it.h - (th ? th * 1.1 : 0);
  let d = '';
  for (let x = 0; x < c.modules.length;) {
    if (c.modules[x] !== '1') { x++; continue; }
    let e = x; while (e < c.modules.length && c.modules[e] === '1') e++;
    d += `M${n(it.x + x * m)} ${n(it.y)}h${n((e - x) * m)}v${n(bh)}h${n(-(e - x) * m)}z`;
    x = e;
  }
  let out = `<path d="${d}" fill="${ink}" shape-rendering="crispEdges"/>`;
  if (th) out += `<text x="${n(it.x + it.w / 2)}" y="${n(it.y + it.h - th * 0.12)}" font-family="Liberation Mono"` +
    ` font-size="${n(th)}" text-anchor="middle" fill="${ink}">${esc(it.data)}</text>`;
  return out;
}

function placeholder(it, mark) {
  return `<rect x="${n(it.x)}" y="${n(it.y)}" width="${n(it.w)}" height="${n(it.h)}" fill="none" stroke="#c33"` +
    ` stroke-width="0.2" stroke-dasharray="0.6 0.4"/><text x="${n(it.x + it.w / 2)}" y="${n(it.y + it.h / 2 + 1)}"` +
    ` font-size="3" text-anchor="middle" fill="#c33" font-family="Liberation Sans">${mark}</text>`;
}

// vector icons (24×24 nodes from the collections); only drawing elements and geometry attributes are written
const ICON_TAGS = new Set(['path', 'circle', 'rect', 'line', 'ellipse', 'polyline', 'polygon']);
const ICON_ATTRS = new Set(['d', 'cx', 'cy', 'r', 'rx', 'ry', 'x', 'y', 'width', 'height', 'x1', 'y1', 'x2', 'y2', 'points',
  'transform', 'fill-rule', 'clip-rule', 'fill', 'stroke', 'stroke-width']);
const iconAttr = (k, v, ink) => (k === 'fill' || k === 'stroke') ? (v === 'none' ? 'none' : ink) : v;   // one colour: the ink
export function iconBody(nodes, stroke, ink, weight = 2) {
  const body = (nodes || []).filter(([t]) => ICON_TAGS.has(t))
    .map(([t, a]) => `<${t} ${Object.entries(a || {}).filter(([k]) => ICON_ATTRS.has(k)).map(([k, v]) => `${k}="${esc(iconAttr(k, v, ink))}"`).join(' ')}/>`).join('');
  const paint = stroke ? `fill="none" stroke="${ink}" stroke-width="${n(weight)}" stroke-linecap="round" stroke-linejoin="round"` : `fill="${ink}"`;
  return `<g ${paint}>${body}</g>`;
}
// SVG code (e.g. "Copy SVG" on lucide.dev) -> {nodes, stroke, weight, viewBox, ref}, or null when it is not an icon
export function parseSvgIcon(text) {
  const src = (text || '').trim();
  if (!/^(<\?xml[^>]*>\s*)?<svg[\s>]/i.test(src)) return null;
  const doc = new DOMParser().parseFromString(src, 'image/svg+xml');
  const root = doc.documentElement;
  if (!root || root.nodeName.toLowerCase() !== 'svg' || doc.querySelector('parsererror')) return null;
  const nodes = [];
  const walk = (el, inherited) => {
    for (const c of el.children) {
      const tag = c.nodeName.toLowerCase();
      const attrs = Object.fromEntries([...c.attributes].map(a => [a.name, a.value]));
      if (tag === 'g') { walk(c, { ...inherited, ...pick(attrs, ['fill', 'stroke', 'stroke-width', 'fill-rule']) }); continue; }
      if (!ICON_TAGS.has(tag)) continue;
      const a = { ...inherited };
      for (const [k, v] of Object.entries(attrs)) if (ICON_ATTRS.has(k)) a[k] = v;
      nodes.push([tag, a]);
    }
  };
  const pick = (o, keys) => Object.fromEntries(keys.filter(k => o[k] != null).map(k => [k, o[k]]));
  walk(root, {});
  if (!nodes.length) return null;
  const w = parseFloat(root.getAttribute('width')) || 24, h = parseFloat(root.getAttribute('height')) || 24;
  const viewBox = (root.getAttribute('viewBox') || `0 0 ${w} ${h}`).trim();
  const sv = root.getAttribute('stroke');
  const stroke = !!sv && sv !== 'none' && root.getAttribute('fill') === 'none';
  const cls = root.getAttribute('class') || '';
  const names = [...cls.matchAll(/\b(lucide|tabler-icon)-([a-z0-9-]+)/g)].filter(m => !m[2].endsWith('-icon'));
  const m = names[names.length - 1];
  const ref = m ? (m[1] === 'lucide' ? 'lucide:' : 'tabler:') + m[2] : 'svg';
  return { nodes, stroke, weight: parseFloat(root.getAttribute('stroke-width')) || 2, viewBox, ref };
}
export const ICON_REF = /^(mdi|lucide|tabler|tabler-filled):[a-z0-9-]+$/;

function iconSvg(it, ink) {
  if (!it.nodes?.length) return placeholder(it, 'ikon');
  const vb = /^[-\d.\s,]+$/.test(it.viewBox || '') ? it.viewBox : '0 0 24 24';
  return `<svg x="${n(it.x)}" y="${n(it.y)}" width="${n(it.w)}" height="${n(it.h)}" viewBox="${vb}" overflow="visible">` +
    `${iconBody(it.nodes, it.stroke, ink, it.weight)}</svg>`;
}

function itemSvg(it, ink) {
  switch (it.type) {
    case 'icon': return iconSvg(it, ink);
    case 'text': return textSvg(it, ink);
    case 'symbol': {
      const fs = symbolSize(it) * PT;
      return `<text x="${n(it.x + it.w / 2)}" y="${n(it.y + it.h / 2 + 0.36 * fs)}" font-family="Noto Emoji"` +
        ` font-size="${n(fs)}" text-anchor="middle" fill="${ink}">${esc(it.char)}</text>`;
    }
    case 'qr': return qrSvg(it, ink);
    case 'barcode': return barcodeSvg(it, ink);
    case 'image': return safeSrc(it.src) ? `<image href="${safeSrc(it.src)}" x="${n(it.x)}" y="${n(it.y)}" width="${n(it.w)}"` +
      ` height="${n(it.h)}" preserveAspectRatio="none" image-rendering="pixelated"/>` : placeholder(it, 'bilde');
    case 'frame': {
      const s = it.stroke;
      return `<rect x="${n(it.x + s / 2)}" y="${n(it.y + s / 2)}" width="${n(Math.max(0, it.w - s))}"` +
        ` height="${n(Math.max(0, it.h - s))}" rx="${n(it.radius || 0)}" fill="none" stroke="${ink}" stroke-width="${n(s)}"/>`;
    }
  }
  return '';
}

// opts: {print: true} = black on white for the printer; else tape/ink colours; hide = id not drawn (being typed)
export function segmentSvg(seg, tape, opts = {}) {
  const t = TAPES[tape], L = segLength(seg), W = t.width;
  const ink = opts.print ? '#000' : (opts.ink || '#111');
  const bg = opts.print ? '#fff' : (opts.bg || '#fff');
  const body = seg.items.filter(i => i.id !== opts.hide).map(i => itemSvg(i, ink)).join('');
  const px = v => n(v / DOT);
  const size = opts.print ? `width="${px(L)}" height="${px(W)}"` : `width="100%" height="100%"`;
  return `<svg xmlns="http://www.w3.org/2000/svg" ${size} viewBox="0 0 ${n(L)} ${n(W)}" preserveAspectRatio="xMinYMin meet">` +
    `<rect width="${n(L)}" height="${n(W)}" fill="${bg}"/>${body}</svg>`;
}

// what the print check needs to know about each element
export function checkItems(seg) {
  return seg.items.map(it => {
    const o = { id: it.id, kind: it.type, x: it.x, y: it.y, w: it.w, h: it.h };
    if (it.type === 'qr') { const c = codeFor('qr', it.data); Object.assign(o, { data: it.data, modules: c.size || 1 }); }
    if (it.type === 'barcode') {
      const c = codeFor('code128', it.data);
      const th = it.showText ? Math.min(it.h * 0.24, 3.2) * 1.1 : 0;
      Object.assign(o, { data: it.data, modules: c.modules ? c.modules.length : 1, h: it.h - th });
    }
    if (it.type === 'symbol') o.char = it.char;
    if (it.type === 'text') o.size = Math.min(...runsOf(it).map(r => r.size ?? it.size));
    return o;
  });
}

// ---------------------------------------------------------------- images: black/white like the printer

export function loadImageFile(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = rej;
    r.readAsDataURL(file);
  });
}

export async function processImage(it) {
  if (!it.orig) return it;
  const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = it.orig; });
  it.ratio = img.width / img.height;
  const w = Math.max(1, Math.round(it.w / DOT)), h = Math.max(1, Math.round(it.h / DOT));
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
  g.drawImage(img, 0, 0, w, h);
  const d = g.getImageData(0, 0, w, h), p = d.data;
  const lum = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) lum[i] = 0.299 * p[i * 4] + 0.587 * p[i * 4 + 1] + 0.114 * p[i * 4 + 2];
  const thr = it.threshold ?? 128;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x, old = lum[i], v = old < thr ? 0 : 255;
    lum[i] = v;
    if (it.dither) {                          // Floyd–Steinberg
      const e = old - v;
      if (x + 1 < w) lum[i + 1] += e * 7 / 16;
      if (y + 1 < h) { if (x > 0) lum[i + w - 1] += e * 3 / 16; lum[i + w] += e * 5 / 16; if (x + 1 < w) lum[i + w + 1] += e / 16; }
    }
  }
  for (let i = 0; i < w * h; i++) { const v = lum[i] < 128 ? 0 : 255; p[i * 4] = p[i * 4 + 1] = p[i * 4 + 2] = v; p[i * 4 + 3] = v ? 0 : 255; }
  g.putImageData(d, 0, 0);
  it.src = c.toDataURL('image/png');
  return it;
}
