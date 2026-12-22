// Many labels from one: a pasted list or table (Excel, CSV) or a number series, put into the current label.
// Pure functions on the document model (doc.js); the dialog is BulkDialog in app.js.

import * as D from './doc.js';

export const MAX_LABELS = 100;            // at a time: every label is drawn and checked by the server
export const MAX_ROW_MM = 10000;          // the server's limit for one print job (rasterize.MAX_ROW)
const FIELD = /\{([\p{L}\p{N}][\p{L}\p{N} _.-]{0,39})\}/gu;
const norm = s => s.trim().toLowerCase();

// ---------------------------------------------------------------- the list

/** File bytes -> text: UTF-8, UTF-16 with BOM, or Windows-1252 (what Excel writes as "CSV"). */
export function decodeText(buf) {
  const b = new Uint8Array(buf);
  if (b[0] === 0xff && b[1] === 0xfe) return new TextDecoder('utf-16le').decode(b);
  if (b[0] === 0xfe && b[1] === 0xff) return new TextDecoder('utf-16be').decode(b);
  try { return new TextDecoder('utf-8', { fatal: true }).decode(b); } catch { return new TextDecoder('windows-1252').decode(b); }
}

/**
 * '\t' | ';' | ',' | '' (one column). A comma or semicolon in a pasted list is usually part of the text ("Salt, grovt"),
 * so a semicolon counts only when every line has one, and a comma only in a CSV file or when the first line names the fields.
 */
export function detectDelimiter(text, isFile = false, fields = []) {
  const ls = text.split(/\r?\n/).filter(l => l.trim());
  if (!ls.length) return '';
  if (ls.some(l => l.includes('\t'))) return '\t';
  const names = d => ls[0].split(d).some(c => fields.includes(norm(c.replace(/^"|"$/g, ''))));
  if (ls[0].includes(';') && (isFile || names(';') || (ls.length > 1 && ls.every(l => l.includes(';'))))) return ';';
  if (ls[0].includes(',') && (isFile || names(','))) return ',';
  return '';
}

/** Rows of cells; quoted cells may hold delimiters and line breaks ("" = a quote). Empty rows are dropped. */
export function parseTable(text, delim) {
  text = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').replace(/^sep=.\n/i, '');
  if (!delim) return text.split('\n').map(l => [l.trim()]).filter(r => r[0]);
  const rows = []; let row = [], cell = '', quoted = false, start = true;
  const endCell = () => { row.push(cell.trim()); cell = ''; start = true; };
  const endRow = () => { endCell(); if (row.some(Boolean)) rows.push(row); row = []; };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false;
    } else if (c === '"' && start) { quoted = true; start = false; }
    else if (c === delim) endCell();
    else if (c === '\n') endRow();
    else { cell += c; if (c !== ' ') start = false; }
  }
  endRow();
  return rows;
}

// ---------------------------------------------------------------- series

/** "1".."24", "01".."24", "A".."F", or a grid "A1".."D6" (A1, A2 … D6), as rows of one cell. Throws with a message for the user. */
export function series(from, to, before = '', after = '') {
  const parse = s => /^([A-Za-z]?)(\d{0,9})$/.exec(s.trim());
  const a = parse(from), b = parse(to);
  if (!a || !b || !a[0] || !b[0]) throw new Error('Skriv et tall, en bokstav eller begge deler, for eksempel 1, A eller A1.');
  if (!!a[1] !== !!b[1] || !!a[2] !== !!b[2]) throw new Error('Fra og til må være av samme slag, for eksempel A1 til D6.');
  const range = (x, y) => {
    if (Math.abs(y - x) >= MAX_LABELS) throw new Error(`Serien blir for lang (høyst ${MAX_LABELS} etiketter om gangen).`);
    return Array.from({ length: Math.abs(y - x) + 1 }, (_, i) => x + (y < x ? -i : i));
  };
  const upper = a[1] === a[1].toUpperCase(), code = c => c.toUpperCase().charCodeAt(0);
  const letters = a[1] ? range(code(a[1]), code(b[1])).map(c => { const l = String.fromCharCode(c); return upper ? l : l.toLowerCase(); }) : [''];
  const pad = /^0\d/.test(a[2]) || /^0\d/.test(b[2]) ? Math.max(a[2].length, b[2].length) : 0;
  const numbers = a[2] ? range(Number(a[2]), Number(b[2])).map(v => String(v).padStart(pad, '0')) : [''];
  if (letters.length * numbers.length > MAX_LABELS) throw new Error(`Serien blir for lang (høyst ${MAX_LABELS} etiketter om gangen).`);
  return letters.flatMap(l => numbers.map(v => [before + l + v + after]));
}

// ---------------------------------------------------------------- filling the label

const KEY = { text: 'text', qr: 'data', barcode: 'data' };
const inOrder = seg => seg.items.filter(i => KEY[i.type]).sort((a, b) => a.x - b.x);

/** Field names in the label, in reading order and lower case: "{Navn} {hylle}" -> ["navn", "hylle"]. */
export function fieldsOf(seg) {
  const out = [];
  for (const it of inOrder(seg)) for (const m of (it[KEY[it.type]] || '').matchAll(FIELD)) if (!out.includes(norm(m[1]))) out.push(norm(m[1]));
  return out;
}

/** Where a value goes in a label without fields: the first text, else the first code. */
export const targetOf = seg => { const its = inOrder(seg); return its.find(i => i.type === 'text') || its[0] || null; };

/** Does the first row name the columns? Only when it names a field on the label: "Navn" may also be a label of its own. */
export const isHeader = (row, fields) => !!row && row.some(c => fields.includes(norm(c)));

// what each field is replaced with: field -> (row, index) => text. Fields that match nothing are left out.
function lookup(fields, header, columns) {
  const map = new Map(), names = header ? header.map(norm) : [];
  const free = fields.filter(f => f !== 'nr' && !/^\d+$/.test(f));       // without a header: the fields take the columns in order
  for (const f of fields) {
    const col = header ? names.indexOf(f) : free.indexOf(f);
    if (col >= 0 && col < columns) map.set(f, r => r[col] ?? '');
    else if (f === 'nr') map.set(f, (_r, i) => String(i + 1));
    else if (/^\d+$/.test(f) && Number(f) >= 1 && Number(f) <= columns) map.set(f, r => r[Number(f) - 1] ?? '');
  }
  return map;
}

/**
 * One label per row.
 * @param {D.Segment} template  the label that is copied (not changed)
 * @param {string[][]} rows     cells, from parseTable or series
 * @param {?string[]} header    column names, or null: the fields take the columns in order
 * @returns {{segments, missing}} missing: field names without a column (they stay as they are on the labels)
 */
export function makeLabels(template, tape, rows, header = null) {
  const fields = fieldsOf(template), columns = Math.max(0, header?.length || 0, ...rows.map(r => r.length));
  const map = lookup(fields, header, columns), t = D.TAPES[tape];
  const segments = rows.map((row, i) => {
    const seg = D.clone(template);
    if (!fields.length && !targetOf(seg)) seg.items.push(D.newItem('text', tape, seg, { text: '' }));
    const target = fields.length ? null : targetOf(seg);
    for (const it of seg.items) {
      const key = KEY[it.type], before = it[key];
      if (it === target) {
        it[key] = row.filter(Boolean).join(it.type === 'text' ? '\n' : ' ');
        delete it.runs;
      } else if (key && fields.length) {
        const hits = [...(before || '').matchAll(FIELD)].filter(m => map.has(norm(m[1]))).reverse();
        for (const m of hits) {
          const v = map.get(norm(m[1]))(row, i);
          if (it.type === 'text') D.spliceText(it, m.index, m.index + m[0].length, v, D.rangeStyle(it, m.index, m.index + 1));   // looks like the field did
          else it.data = it.data.slice(0, m.index) + v + it.data.slice(m.index + m[0].length);
        }
      }
      // another QR text has another number of modules: start from the full height again
      if (it.type === 'qr' && it.data !== before && it.h > t.printable * 0.7) { it.y = t.margin; it.h = t.printable; }
      if (it.type === 'image' && it.src) delete it.orig;                 // the original photo in every label would fill the memory
      it.id = D.uid();
    }
    return D.layout(seg, tape);
  });
  return { segments, missing: fields.filter(f => !map.has(f)) };
}

export const codesPending = segs => D.codesOf(segs).some(c => c.pending);
export const codeErrors = segs => D.codesOf(segs).filter(c => c.error).length;
/** Number of labels with a fixed length whose content no longer fits. */
export const tooLong = segs => segs.filter(s => s.length && D.contentEnd(s) > s.length + 0.05).length;
