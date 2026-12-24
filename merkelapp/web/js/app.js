// The web app (Preact + htm, no build step). One document (see doc.js) is edited in App(); everything else is shown from it.
//
//   App            state, undo, keyboard, printing, and the page itself
//   Canvas         the current label: selecting, dragging, resizing. RichEditor is the text editor on top of it
//   Inspector      settings of the selected element, or of the label when nothing is selected
//   Row, Library   the row of labels at the top; history and templates at the left
//   usePhone()     small screens get the same parts, arranged for a thumb; the look is at the end of style.css
//   dialogs        PrintPreview, BulkDialog and FillDialog (bulk.js does the work), KeysDialog, SymbolPicker, FontPicker; ContextMenu
//
// How a change travels: change(fn) / changeDoc(fn) clone the newest document, let fn alter the clone, lay it out and store
// it with setDoc (a step in the undo history, and the draft in localStorage). What follows from a change by itself, such as
// a code that arrives, a picture in print size or the printer's tape, goes through amendDoc: no step of its own, or Ctrl+Z
// would only undo that and it would come right back.

import { html, render, useState, useEffect, useLayoutEffect, useRef, useMemo, useCallback } from '../vendor/preact-htm.js';
import * as D from './doc.js';
import * as B from './bulk.js';
import { getJSON, postJSON, postFile, del, Live } from './api.js';

// ---------------------------------------------------------------- tape colours (from the printer status)

const TAPE_CSS = {
  'white': '#ffffff', 'clear': 'clear', 'red': '#e0453a', 'blue': '#2f6fdf', 'yellow': '#f8d33a', 'green': '#2fa35a',
  'black': '#1b1b1b', 'clear (white text)': 'clear', 'matte white': '#f4f3ef', 'matte clear': 'clear',
  'matte silver': '#c4c6c9', 'satin gold': '#d8b552', 'satin silver': '#cfd2d6', 'fluorescent orange': '#ff8a2b',
  'fluorescent yellow': '#e8f53b', 'white (heat-shrink tube)': '#ffffff',
};
const INK_CSS = { 'white': '#ffffff', 'red': '#d22d22', 'blue': '#1f55c4', 'black': '#111111', 'gold': '#b8902a' };
const COLOUR_NO = {
  'white': 'hvit', 'clear': 'klar', 'red': 'rød', 'blue': 'blå', 'yellow': 'gul', 'green': 'grønn', 'black': 'svart',
  'gold': 'gull', 'clear (white text)': 'klar', 'matte white': 'matt hvit', 'matte clear': 'matt klar',
  'matte silver': 'matt sølv', 'satin gold': 'satengull', 'satin silver': 'satengsølv',
  'fluorescent orange': 'neonoransje', 'fluorescent yellow': 'neongul', 'white (heat-shrink tube)': 'krympestrømpe',
};
/** Tape and text colour for the screen, from the printer status (null = white tape, black text). */
const colours = st => {
  const bg = TAPE_CSS[st?.tape_colour] || '#ffffff', ink = INK_CSS[st?.text_colour] || '#111111';
  return { bg: bg === 'clear' ? '#eef1f4' : bg, ink, clear: bg === 'clear' };
};

/** Settings and draft in this browser. set() returns false when it could not be stored (full, or private mode). */
const LS = {
  get(k, d) { try { const v = localStorage.getItem('merkelapp.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('merkelapp.' + k, JSON.stringify(v)); return true; } catch { return false; } },
};
/** Keep the row for the next visit. With many pictures it may be too large: then without the originals, which are only
    needed to change how dark a picture is. */
function saveDraft(doc) {
  if (LS.set('draft', doc)) return;
  const small = D.clone(doc);
  small.segments.forEach(s => s.items.forEach(i => { if (i.src) delete i.orig; }));
  LS.set('draft', small);
}

// the print image of a label (server render, black/white 180 dpi), cached per SVG
const pngCache = new Map();
function printPng(tape, svg) {
  const key = tape + '|' + svg;
  if (!pngCache.has(key)) {
    const p = postJSON('/api/render', { tape, svg }).then(b => URL.createObjectURL(b));
    p.catch(() => pngCache.delete(key));
    pngCache.set(key, p);
    if (pngCache.size > 300) pngCache.delete(pngCache.keys().next().value);
  }
  return pngCache.get(key);
}

/** Tape use for people: "6,5 cm", "32 cm", "1,4 m". */
const fmtTape = mm => { const cm = Math.round(mm / 10); return cm >= 100 ? `${(mm / 1000).toFixed(1).replace('.', ',')} m` : cm >= 10 ? `${cm} cm` : `${(mm / 10).toFixed(1).replace('.', ',')} cm`; };
const TYPE_NAMES = { text: 'Tekst', symbol: 'Symbol', icon: 'Ikon', qr: 'QR-kode', barcode: 'Strekkode', image: 'Bilde', frame: 'Ramme' };
const fmtTime = t => new Date(t * 1000).toLocaleString('nb-NO', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

// ---------------------------------------------------------------- small pieces

/** SVG text made by doc.js (which escapes everything that comes from a document). */
function Svg({ svg, cls, style }) {
  return html`<div class=${cls} style=${style} dangerouslySetInnerHTML=${{ __html: svg }}></div>`;
}

// must be the same as the @media rules at the end of style.css
const PHONE = matchMedia('(max-width: 820px), (max-height: 500px) and (pointer: coarse)');
const TOUCH = matchMedia('(pointer: coarse)');

/** True while the screen is small (also a phone on its side, and a narrow window on a PC). */
function usePhone() {
  const [on, setOn] = useState(PHONE.matches);
  useEffect(() => {
    const f = () => setOn(PHONE.matches);
    PHONE.addEventListener('change', f); f();
    return () => PHONE.removeEventListener('change', f);
  }, []);
  return on;
}

// iPhones zoom in on small text that gets the focus, and stay there. (They still let people zoom with two fingers)
if (/iPhone|iPad/.test(navigator.userAgent)) document.querySelector('meta[name=viewport]').content += ', maximum-scale=1';

/**
 * The height that is left above the keyboard of a phone, as --vh for style.css. Android makes the page smaller by itself
 * (interactive-widget in index.html), iPhones put the keyboard on top of it. Returns true when there is little room.
 */
function useRoom() {
  const [low, setLow] = useState(false);
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const f = () => {
      const h = Math.round(vv.height * vv.scale);          // not smaller because someone zoomed in
      document.documentElement.style.setProperty('--vh', h + 'px');
      setLow(h <= 580);
      if (PHONE.matches && vv.scale === 1) window.scrollTo(0, 0);      // iPhones push the page up as well
    };
    vv.addEventListener('resize', f); f();
    return () => vv.removeEventListener('resize', f);
  }, []);
  return low;
}

/**
 * Call it in the tap that starts editing. iPhones open the keyboard only when something gets the focus during the tap
 * itself, and the editor is not there until the next drawing: a hidden field holds the keyboard until then.
 */
function openKeyboard() { if (TOUCH.matches) document.querySelector('.kb-hold')?.focus({ preventScroll: true }); }

/** Line icon of the user interface (not the icons that are printed). */
function Icon({ name }) {
  const P = {
    text: 'M5 6h14M12 6v13M9 19h6', qr: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2zM14 18h2', barcode: 'M4 5v14M7 5v14M9 5v14M12 5v14M15 5v14M17 5v14M20 5v14',
    image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01', symbol: 'M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.3l6-.7z',
    icon: 'M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.3l6-.7z',
    frame: 'M4 6h16v12H4z', undo: 'M9 14L4 9l5-5M4 9h11a5 5 0 010 10h-3', redo: 'M15 14l5-5-5-5M20 9H9a5 5 0 000 10h3',
    plus: 'M12 5v14M5 12h14', trash: 'M5 7h14M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3', print: 'M7 9V3h10v6M7 17H4v-7h16v7h-3M7 14h10v7H7z',
    menu: 'M4 7h16M4 12h16M4 17h16', search: 'M11 18a7 7 0 110-14 7 7 0 010 14zM20 20l-4-4', scissors: 'M6 9a3 3 0 100-6 3 3 0 000 6zM6 21a3 3 0 100-6 3 3 0 000 6zM20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12',
    link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1', eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z',
    check: 'M5 12l5 5L20 7', warn: 'M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z', x: 'M6 6l12 12M18 6L6 18',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1', 'al-left': 'M4 6h16M4 10h10M4 14h16M4 18h10', 'al-center': 'M4 6h16M7 10h10M4 14h16M7 18h10',
    'al-right': 'M4 6h16M10 10h10M4 14h16M10 18h10', 'v-top': 'M4 4h16M8 8h8v7H8z', 'v-middle': 'M3 12h4M17 12h4M8 7h8v10H8z',
    'v-bottom': 'M4 20h16M8 9h8v7H8z', left: 'M15 18l-6-6 6-6', right: 'M9 18l6-6-6-6', bolt: 'M13 2L4 14h7l-1 8 9-12h-7z', chev: 'M6 9l6 6 6-6',
    clock: 'M12 21a9 9 0 110-18 9 9 0 010 18zM12 7v5l3 2', sliders: 'M4 8h8M18 8h2M4 16h2M12 16h8M15 5v6M9 13v6',
    more: 'M5 11a1 1 0 100 2 1 1 0 000-2zM12 11a1 1 0 100 2 1 1 0 000-2zM19 11a1 1 0 100 2 1 1 0 000-2z',
    restart: 'M3 12a9 9 0 109-9 9.75 9.75 0 00-6.74 2.74L3 8M3 3v5h5',
  }[name] || '';
  return html`<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d=${P}/></svg>`;
}

function Toasts({ toasts }) {
  return html`<div class="toasts">${toasts.map(t => html`<div class=${'toast ' + (t.kind || '')} key=${t.id}>${t.text}</div>`)}</div>`;
}

// ---------------------------------------------------------------- text editor on the label
// A contenteditable box showing the styled pieces (runs). Every edit is done on the model (beforeinput is cancelled)
// and the box is redrawn from it, so the box can never hold anything the label cannot print.

let activeEditor = null;          // the open editor: {id, insert(text), focus()}

const escH = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
// a font name inside a CSS string inside style='…'
const cssFont = s => escH(String(s).replace(/[\x00-\x1f]/g, ' ').replace(/["\\]/g, '\\$&')).replace(/'/g, '&#39;').replace(/"/g, '&quot;');
const spanCss = (st, z) => `font-family:"${cssFont(st.font)}";font-size:${st.size * D.PT * z}px;line-height:${D.LINE};` +
  `font-weight:${st.bold ? 700 : 400};font-style:${st.italic ? 'italic' : 'normal'};text-decoration:${st.underline ? 'underline' : 'none'}`;
const editorHtml = (it, z) => D.runsOf(it).map(r => `<span style='${spanCss(D.effStyle(it, r), z)}'>${escH(r.text)}</span>`).join('') + '<br>';

// between a place in the box (node, offset) and a position in the text
function textOffset(root, node, off) {
  const r = document.createRange();
  r.setStart(root, 0);
  try { r.setEnd(node, off); } catch { return 0; }
  return r.toString().length;
}
// the selection in the box as [start, end] in the text, or null when it is elsewhere
function getSel(root) {
  const s = getSelection();
  if (!s.rangeCount || !root.contains(s.anchorNode)) return null;
  const r = s.getRangeAt(0);
  return [textOffset(root, r.startContainer, r.startOffset), textOffset(root, r.endContainer, r.endOffset)];
}
function pointAt(root, pos) {
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) { if (pos <= n.data.length) return [n, pos]; pos -= n.data.length; }
  return [root, Math.max(0, root.childNodes.length - 1)];
}
// select text[a, b), or put the caret at a. (App has a setSel of its own, for the selected element)
function setSel(root, a, b = a) {
  const r = document.createRange();
  r.setStart(...pointAt(root, a)); r.setEnd(...pointAt(root, b));
  const s = getSelection(); s.removeAllRanges(); s.addRange(r);
}
const WORD = /[\p{L}\p{N}_-]/u;
// [start, end) of the word around the caret, null when it is not inside one: Ctrl+B styles the word
function wordAt(text, pos) {
  if (!WORD.test(text[pos - 1] || '') || !WORD.test(text[pos] || '')) return null;
  let a = pos, b = pos;
  while (a > 0 && WORD.test(text[a - 1])) a--;
  while (b < text.length && WORD.test(text[b])) b++;
  return [a, b];
}

/**
 * at: [x, y] where the text was clicked, for the caret. onText(item) gets a changed clone. onFormat([a, b], patch) styles
 * a selection. onPasteIcon(text) may take over what is pasted (returns true).
 */
function RichEditor({ item, z, ink, at, onText, onDone, onMenu, onFormat, onUndo, onPasteIcon }) {
  const el = useRef(null), last = useRef(null), sel = useRef([0, 0]), pending = useRef(null);
  const composing = useRef(0);           // while a word is being composed (phones, dead keys): the z it was drawn with, else 0
  const itemRef = useRef(item); itemRef.current = item;
  const sig = it => JSON.stringify([it.text, it.runs, it.font, it.size, it.bold, it.italic, it.underline, z]);

  const edit = (a, b, str) => {
    const it = D.clone(itemRef.current);
    const style = pending.current && pending.current.at === a && a === b ? pending.current.style : null;
    D.spliceText(it, a, b, str, style);
    pending.current = null;
    const pos = a + str.length;
    sel.current = [pos, pos];
    el.current.innerHTML = editorHtml(it, z); last.current = sig(it);
    setSel(el.current, pos);
    onText(it);
  };
  const toggle = key => {
    const now = getSel(el.current); if (now) sel.current = now;   // selectionchange may not have arrived yet
    const it = itemRef.current; let [a, b] = sel.current;
    if (a === b) {
      const w = wordAt(it.text, a);
      if (!w) {                                   // between words: the next typed text gets the style
        const cur = pending.current?.at === a ? pending.current.style : {};
        const st = { ...D.rangeStyle(it, a, a), ...cur };
        pending.current = { at: a, style: { ...cur, [key]: !st[key] } };
        return;
      }
      [a, b] = w;
    }
    onFormat([a, b], { [key]: !D.rangeStyle(it, a, b)[key] });
  };

  // redraw when the element changed from outside (format menu, undo, automatic size)
  useLayoutEffect(() => {
    const k = sig(item);
    if (k === last.current || composing.current) return;
    const before = el.current.textContent.length, L = item.text.length;
    el.current.innerHTML = editorHtml(item, z);
    last.current = k;
    // a caret at the end stays at the end (keys typed before the editor was ready are appended from outside)
    if (sel.current[0] === before && sel.current[1] === before) sel.current = [L, L];
    if (document.activeElement === el.current) setSel(el.current, Math.min(sel.current[0], L), Math.min(sel.current[1], L));
  });
  useEffect(() => {
    const root = el.current;
    if (last.current !== sig(itemRef.current)) { root.innerHTML = editorHtml(itemRef.current, z); last.current = sig(itemRef.current); }
    root.focus();
    let pos = itemRef.current.text.length;             // the newest text: keys may have arrived before this ran
    if (at) {                                     // caret where the text was clicked
      const c = document.caretPositionFromPoint?.(at[0], at[1]);
      const r = c ? null : document.caretRangeFromPoint?.(at[0], at[1]);
      const [node, off] = c ? [c.offsetNode, c.offset] : r ? [r.startContainer, r.startOffset] : [null, 0];
      if (node && root.contains(node)) pos = textOffset(root, node, off);
    }
    sel.current = [pos, pos]; setSel(root, pos);
    const onSelChange = () => {
      const s = getSel(root);
      if (!s) return;
      sel.current = s;
      if (pending.current && pending.current.at !== s[0]) pending.current = null;
    };
    document.addEventListener('selectionchange', onSelChange);
    activeEditor = { id: item.id, insert: str => { root.focus(); edit(...sel.current, str); },
                     focus: () => { root.focus(); setSel(root, ...sel.current); } };
    return () => { document.removeEventListener('selectionchange', onSelChange); if (activeEditor?.id === item.id) activeEditor = null; };
  }, []);

  // the browser changed the text by itself (composing): bring the document up to date with what is on the screen
  const sync = () => {
    const now = el.current.textContent, old = itemRef.current.text;
    if (now === old) return;
    let p = 0; while (p < now.length && p < old.length && now[p] === old[p]) p++;
    let q = 0; while (q < now.length - p && q < old.length - p && now[now.length - 1 - q] === old[old.length - 1 - q]) q++;
    const it = D.clone(itemRef.current);
    D.spliceText(it, p, old.length - q, now.slice(p, now.length - q), pending.current?.at === p ? pending.current.style : null);
    itemRef.current = it;
    onText(it);
  };
  const redraw = () => {
    const at = getSel(el.current) || sel.current;
    el.current.innerHTML = editorHtml(itemRef.current, z); last.current = sig(itemRef.current);
    sel.current = at; setSel(el.current, ...at);
  };
  const onInput = () => { sync(); if (!composing.current) redraw(); };

  const onBeforeInput = e => {
    // dead keys and phone keyboards compose a word in place, which must not be disturbed: see onInput
    if (/Composition/.test(e.inputType) || e.isComposing || !e.cancelable) return;
    e.preventDefault();
    const t = e.inputType, root = el.current, len = itemRef.current.text.length;
    let [a, b] = getSel(root) || sel.current;
    const tr = e.getTargetRanges?.()[0];
    if (tr) { a = textOffset(root, tr.startContainer, tr.startOffset); b = textOffset(root, tr.endContainer, tr.endOffset); }
    if (t.startsWith('delete')) {
      if (a === b) { if (t.includes('Backward')) a = Math.max(0, a - 1); else b = Math.min(len, b + 1); }
      if (a !== b) edit(a, b, '');
      return;
    }
    let str = null;
    if (t === 'insertText' || t === 'insertReplacementText') str = e.data ?? e.dataTransfer?.getData('text/plain') ?? '';
    else if (t === 'insertParagraph' || t === 'insertLineBreak') str = '\n';
    else if (t === 'insertFromPaste' || t === 'insertFromDrop') str = (e.dataTransfer?.getData('text/plain') || '').replace(/\r\n?/g, '\n');
    else if (t === 'formatBold') return toggle('bold');
    else if (t === 'formatItalic') return toggle('italic');
    else if (t === 'formatUnderline') return toggle('underline');
    if (str && t !== 'insertText' && onPasteIcon(str)) return;   // SVG code or "mdi:…": becomes an icon, not text
    if (str) edit(a, b, str);
  };
  const onCompositionEnd = () => {
    composing.current = 0;
    sync(); pending.current = null; redraw();
  };
  const onKeyDown = e => {
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key === 'Enter') return;        // print: handled by the window
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); onDone(); return; }
    const k = mod && !e.altKey ? { b: 'bold', i: 'italic', u: 'underline' }[e.key.toLowerCase()] : null;
    if (k) { e.preventDefault(); toggle(k); return; }
    if (mod && /^[zy]$/i.test(e.key)) { e.preventDefault(); onUndo(e.key.toLowerCase() === 'y' || e.shiftKey ? 1 : -1); }
  };

  // a word being composed is not drawn again when the label gets another scale: the editor is stretched instead
  const zd = composing.current || z;
  const minSize = Math.min(...D.runsOf(item).map(r => r.size ?? item.size));
  return html`<div ref=${el} class="inline" contenteditable="true" spellcheck="false"
    style=${{ left: item.x * z + 'px', top: D.textTop(item) * z + 'px', minWidth: item.w * zd + 'px',
              transform: zd === z ? '' : `scale(${z / zd})`, transformOrigin: '0 0',
              width: item.align === 'left' ? 'auto' : item.w * zd + 'px', textAlign: item.align, color: ink,
              fontFamily: `"${item.font}"`, fontSize: minSize * D.PT * zd + 'px', lineHeight: D.LINE }}
    onPointerDown=${e => e.stopPropagation()}
    onBeforeInput=${onBeforeInput} onInput=${onInput}
    oncompositionstart=${() => { composing.current = z; }} oncompositionend=${onCompositionEnd}
    onKeyDown=${onKeyDown}
    onContextMenu=${e => { e.preventDefault(); const r = getSel(el.current) || sel.current; onMenu(e.clientX, e.clientY, r[0] === r[1] ? null : r); }}
    onBlur=${e => { if (e.relatedTarget?.closest?.('.ctx')) return; onDone(); }}></div>`;
}

// ---------------------------------------------------------------- canvas

const HANDLES = ['tl', 't', 'tr', 'r', 'br', 'b', 'bl', 'l'];

/**
 * The current label, as large as fits (z = px per mm). The label is one SVG picture; invisible rectangles on top of it
 * (.hit) take the clicks. onChange(fn, key): see change() in App. exactPng: show this print image instead of the SVG.
 * note: more text after the size in the corner. children: buttons on top of the stage (phone).
 */
function Canvas({ seg, tape, sel, editing, colours: col, findings, exactPng, phone, note, children, onSelect, onChange, onEdit, onDropFiles, onMenu, onFormat, onUndo, onPasteIcon }) {
  const stage = useRef(null), clickAt = useRef(null);
  const [box, setBox] = useState({ w: 800, h: 300 });
  const t = D.TAPES[tape], L = D.segLength(seg), W = t.width;
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setBox({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(stage.current);
    return () => ro.disconnect();
  }, []);
  const z = Math.max(2, Math.min((box.w - (phone ? 32 : 64)) / Math.max(L, 30), (box.h - (phone ? 104 : 56)) / W, 28));
  const svg = useMemo(() => D.segmentSvg(seg, tape, { bg: col.bg, ink: col.ink, hide: editing }), [seg, tape, col.bg, col.ink, editing, D.segLength(seg)]);
  const editItem = seg.items.find(i => i.id === editing);

  const toMm = ev => { const r = stage.current.querySelector('.paper').getBoundingClientRect(); return [(ev.clientX - r.left) / z, (ev.clientY - r.top) / z]; };

  const startDrag = (ev, it, handle) => {
    if (ev.button === 2) { ev.stopPropagation(); return; }     // right button: context menu
    ev.preventDefault(); ev.stopPropagation();
    if (editing && editing !== it.id) onEdit(null);
    const wasSelected = sel === it.id;
    onSelect(it.id);
    const [sx, sy] = toMm(ev), orig = D.clone(it);
    let moved = false;
    const move = e => {
      const [x, y] = toMm(e); const dx = x - sx, dy = y - sy;
      if (!moved && Math.abs(dx) * z + Math.abs(dy) * z < 3) return;
      moved = true;
      onChange(s => {
        const o = s.items.find(i => i.id === it.id); if (!o) return;
        if (!handle) { o.x = Math.max(0, orig.x + dx); o.y = orig.y + dy; return; }
        resize(o, orig, handle, dx, dy);
      }, (handle ? 'resize' : 'move') + it.id);
    };
    const stop = () => {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', stop);         // the touch became something else (scroll, a call)
    };
    const up = e => {
      stop();
      if (!moved && !handle && wasSelected && it.type === 'text') { clickAt.current = [e.clientX, e.clientY]; openKeyboard(); onEdit(it.id); }
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', stop);
  };

  return html`
    <div class="stage" ref=${stage} onPointerDown=${() => { clickAt.current = null; onEdit(null); onSelect(null); }}
         onClick=${e => {                       // phone: a tap anywhere on an empty label starts the writing
           const t = phone && D.isEmpty(seg) && e.target.closest('.paper') && !e.target.closest('.inline') && seg.items.find(i => i.type === 'text');
           if (t) { openKeyboard(); onEdit(t.id); }
         }}
         onDragOver=${e => e.preventDefault()} onDrop=${e => { e.preventDefault(); onDropFiles(e.dataTransfer.files); }}>
      <div class=${'paper' + (col.clear ? ' clear' : '')} style=${{ width: L * z + 'px', height: W * z + 'px' }}>
        ${exactPng ? html`<img class="art exact" src=${exactPng}/>` : html`<${Svg} cls="art" svg=${svg}/>`}
        <div class="band" style=${{ top: t.margin * z + 'px', height: t.printable * z + 'px' }}></div>
        <svg class="overlay" viewBox=${`0 0 ${L} ${W}`} preserveAspectRatio="none">
          ${seg.items.map(it => html`
            <rect key=${it.id} class=${'hit hit-' + it.type + (it.id === sel && it.id !== editing ? ' sel' : '')} x=${it.x} y=${it.y} width=${it.w} height=${it.h}
              onPointerDown=${e => startDrag(e, it, null)}
              onDblClick=${e => { e.stopPropagation(); if (it.type === 'text') { clickAt.current = [e.clientX, e.clientY]; onEdit(it.id); } }}
              onContextMenu=${e => { e.preventDefault(); e.stopPropagation(); if (editing && editing !== it.id) onEdit(null); onSelect(it.id); onMenu(it.id, e.clientX, e.clientY, null); }}/>`)}
          ${TOUCH.matches && seg.items.filter(i => i.id === sel && i.id !== editing).map(it => handlesFor(it).map(h => {
            // a finger needs more than the visible handle, but the middle must stay free for moving
            const [hx, hy] = handlePos(it, h), w = Math.min(36 / z, it.w / 2), k = Math.min(36 / z, it.h / 2);
            return html`<rect key=${'g' + h} class="grab" x=${hx - w / 2} y=${hy - k / 2} width=${w} height=${k}
                         onPointerDown=${e => startDrag(e, it, h)}/>`;
          }))}
          ${seg.items.filter(i => i.id === sel && i.id !== editing).map(it => handlesFor(it).map(h => {
            const [hx, hy] = handlePos(it, h), s = 9 / z;
            return html`<rect key=${h} class=${'handle h-' + h} x=${hx - s / 2} y=${hy - s / 2} width=${s} height=${s}
                         onPointerDown=${e => startDrag(e, it, h)}/>`;
          }))}
        </svg>
        ${seg.items.map(it => { const f = findings?.[it.id]; return f && html`
          <div key=${'f' + it.id} class=${'badge ' + f.level} title=${f.messages.join('\n')}
               style=${{ left: (it.x + it.w) * z - 9 + 'px', top: it.y * z - 9 + 'px' }}>
            <${Icon} name=${f.level === 'ok' ? 'check' : f.level === 'warn' ? 'warn' : 'x'}/></div>`; })}
        ${editItem && html`<${RichEditor} key=${'ed' + editing} item=${editItem} z=${z} ink=${col.ink} at=${clickAt.current}
            onText=${it => onChange(s => { const o = s.items.find(i => i.id === it.id); if (o) { o.text = it.text; if (it.runs) o.runs = it.runs; else delete o.runs; } }, 'text' + it.id)}
            onDone=${() => { clickAt.current = null; onEdit(null); }}
            onMenu=${(x, y, range) => onMenu(editItem.id, x, y, range)}
            onFormat=${(range, patch) => onFormat(editItem.id, range, patch)} onUndo=${onUndo} onPasteIcon=${onPasteIcon}/>`}
      </div>
      <div class="ruler-note">${D.TAPES[tape].name} mm tape · ${L.toFixed(0)} mm lang${note}</div>
      ${children}
    </div>`;
}

// handles are named by the edges they move: t, b, l, r and the corners
function handlesFor(it) {
  if (it.type === 'barcode') return ['t', 'b', 'l', 'r'];
  if (it.type === 'qr' || it.type === 'symbol' || it.type === 'icon') return ['tl', 'tr', 'br', 'bl'];
  if (it.type === 'text') return ['tl', 'tr', 'br', 'bl'];
  return HANDLES;
}
// the middle of a handle in mm
function handlePos(it, h) {
  const x = h.includes('l') ? it.x : h.includes('r') ? it.x + it.w : it.x + it.w / 2;
  const y = h.includes('t') ? it.y : h.includes('b') ? it.y + it.h : it.y + it.h / 2;
  return [x, y];
}

/** Drag handle h by dx, dy (mm): sets o from orig, the element as it was when the drag began. Text gets another size,
    codes and symbols keep their shape, barcodes grow by whole dots per bar, pictures are stretched from the sides. */
function resize(o, orig, h, dx, dy) {
  let { x, y, w, h: hh } = orig;
  if (h.includes('l')) { x += dx; w -= dx; }
  if (h.includes('r')) w += dx;
  if (h.includes('t')) { y += dy; hh -= dy; }
  if (h.includes('b')) hh += dy;
  w = Math.max(1, w); hh = Math.max(1, hh);
  const corner = h.length === 2;
  if (o.type === 'text') {
    const k = Math.max(0.15, corner ? hh / orig.h : w / orig.w);
    o.size = Math.max(3, Math.round(orig.size * k * 2) / 2); o.autoSize = false;
    if (orig.runs) { o.runs = D.clone(orig.runs); D.scaleSizes(o, k); }
    o.h = orig.h * k; o.y = h.includes('t') ? orig.y + orig.h - o.h : orig.y;
    if (h.includes('l')) o.x = orig.x + orig.w - orig.w * k;
  } else if (o.type === 'qr' || o.type === 'symbol' || o.type === 'icon') {
    const s = Math.max(2, corner ? Math.max(w, hh) : hh);
    o.h = s; o.w = s; o.y = h.includes('t') ? orig.y + orig.h - s : orig.y; o.x = h.includes('l') ? orig.x + orig.w - s : orig.x;
  } else if (o.type === 'barcode') {
    if (h === 't' || h === 'b') { o.y = y; o.h = hh; }
    else {
      const m0 = orig.module || 2, m = Math.max(1, Math.round(m0 * w / orig.w));
      o.module = m;
      if (h === 'l') o.x = orig.x + orig.w - orig.w * m / m0;
    }
  } else if (o.type === 'image' && corner) {
    const k = hh / orig.h; o.h = orig.h * k; o.w = orig.w * k;
    o.y = h.includes('t') ? orig.y + orig.h - o.h : orig.y; o.x = h.includes('l') ? orig.x + orig.w - o.w : orig.x;
  } else {
    Object.assign(o, { x, y, w, h: hh });
    if (o.type === 'image') o.ratio = w / hh;
    if (o.type === 'frame') o.autoFit = false;
  }
}

// ---------------------------------------------------------------- inspector (selected element / label)

const H_ALIGN = [['left', 'Venstrejustert'], ['center', 'Midtstilt'], ['right', 'Høyrejustert']];
const V_ALIGN = [['top', 'Øverst'], ['middle', 'Midt på'], ['bottom', 'Nederst']];

/** A captioned group of controls in the inspector. */
const Grp = ({ cap, title, grow, children }) => html`
  <div class=${'grp' + (grow ? ' grow' : '')} title=${title}><span class="cap">${cap}</span><div class="ctl">${children}</div></div>`;

/** Settings of `item`, or of the label when it is null. findings: from the print check, per element id. */
function Inspector({ item, seg, fonts, onChange, onDelete, onArrange, onSymbol, onReplaceImage, onSegLength, onValign, onAuto, onMoreFonts, onDuplicate, phone, findings }) {
  if (!item) return html`
    <div class="inspector for-label">
      <${Grp} cap="Etikettlengde">
        <button class=${'chip' + (seg.length ? '' : ' on')} title="Så lang som innholdet" onClick=${() => onSegLength(null)}>Auto</button>
        <input type="number" min="5" max="1000" step="1" placeholder="–" title="Fast lengde i mm" value=${seg.length ? Math.round(seg.length) : ''}
               onChange=${e => onSegLength(e.target.value ? Number(e.target.value) : null)}/><span class="unit">mm</span>
      <//>
      <${Grp} cap="Elementer">
        <button class="btn" onClick=${onArrange} title="Still opp elementene etter hverandre, midt på tapen">Ordne automatisk</button>
      <//>
      <span class="hint">${phone ? 'Trykk på et element for å velge det, og en gang til for å skrive. Dra for å flytte.'
        : 'Klikk et element for å velge det, og klikk igjen for å skrive. Dra for å flytte, høyreklikk for flere valg.'}</span>
    </div>`;
  const set = (fn, key) => onChange(s => { const o = s.items.find(i => i.id === item.id); if (o) fn(o); }, key);
  const msgs = findings?.[item.id]?.messages || [];
  const st = item.type === 'text' ? D.rangeStyle(item) : {};
  let body;
  if (item.type === 'text') body = html`
    <${Grp} cap="Skrift">
      <${FontSelect} value=${st.font} fonts=${fonts} onMore=${onMoreFonts}
        onPick=${f => set(o => { D.styleRange(o, null, null, { font: f }); })}/>
    <//>
    <${Grp} cap="Størrelse">
      <button class=${'chip' + (item.autoSize ? ' on' : '')} title="Teksten fyller høyden på tapen" onClick=${() => onAuto(!item.autoSize)}>Auto</button>
      <input type="number" min="3" max="200" step="0.5" value=${st.size ?? ''} placeholder="–" title="Størrelse i punkt"
             onInput=${e => set(o => { D.styleRange(o, null, null, { size: Number(e.target.value) || o.size }); }, 'size' + item.id)}/><span class="unit">pt</span>
    <//>
    <${Grp} cap="Stil">
      <span class="seg">
        ${[['bold', 'F', 'Fet (Ctrl+B)'], ['italic', 'K', 'Kursiv (Ctrl+I)'], ['underline', 'U', 'Understreket (Ctrl+U)']].map(([k, l, tip]) => html`
          <button class=${'tog ' + k + (st[k] ? ' on' : '')} title=${tip}
                  onClick=${() => set(o => { D.styleRange(o, null, null, { [k]: !D.rangeStyle(o)[k] }); })}>${l}</button>`)}
      </span>
    <//>
    <${Grp} cap="Justering">
      <span class="seg">
        ${H_ALIGN.map(([k, tip]) => html`
          <button class=${'tog' + (item.align === k ? ' on' : '')} title=${tip} onClick=${() => set(o => { o.align = k; })}><${Icon} name=${'al-' + k}/></button>`)}
      </span>
      <span class="seg">
        ${V_ALIGN.map(([k, tip]) => html`
          <button class=${'tog' + ((item.valign || 'middle') === k ? ' on' : '')} title=${tip} onClick=${() => onValign(k)}><${Icon} name=${'v-' + k}/></button>`)}
      </span>
    <//>`;
  else if (item.type === 'qr' || item.type === 'barcode') body = html`
    <${Grp} cap=${item.type === 'qr' ? 'Innhold i QR-koden' : 'Innhold i strekkoden (Code 128)'} grow>
      <input class="grow mono" value=${item.data} placeholder=${item.type === 'qr' ? 'Lenke eller tekst' : 'Tall eller tekst'}
             onInput=${e => set(o => { o.data = e.target.value; }, 'data' + item.id)}/>
    <//>
    ${item.type === 'barcode' && html`<${Grp} cap="Tekst under">
      <label class="check"><input type="checkbox" checked=${item.showText} onChange=${e => set(o => { o.showText = e.target.checked; })}/> Vis</label><//>`}
    <${Grp} cap="Plassering"><${VPlace} item=${item} onValign=${onValign}/><//>`;
  else if (item.type === 'image') body = html`
    <${Grp} cap="Svart-hvitt" title="Hvor mørkt noe må være for å bli svart">
      <span class="unit">Lysere</span><input type="range" min="10" max="245" value=${item.threshold}
             onInput=${e => set(o => { o.threshold = Number(e.target.value); }, 'thr' + item.id)}/><span class="unit">Mørkere</span>
    <//>
    <${Grp} cap="Foto"><label class="check"><input type="checkbox" checked=${item.dither} onChange=${e => set(o => { o.dither = e.target.checked; })}/> Rastrer</label><//>
    <${Grp} cap="Bilde"><button class="btn" onClick=${onReplaceImage}>Bytt …</button><//>
    <${Grp} cap="Plassering"><${VPlace} item=${item} onValign=${onValign}/><//>`;
  else if (item.type === 'symbol') body = html`
    <${Grp} cap="Symbol"><span class="big-symbol">${item.char}</span><button class="btn" onClick=${onSymbol}>Bytt …</button><//>
    <${Grp} cap="Plassering"><${VPlace} item=${item} onValign=${onValign}/><//>`;
  else if (item.type === 'icon') body = html`
    <${Grp} cap="Ikon">
      <${IconPreview} nodes=${item.nodes} stroke=${item.stroke} weight=${item.weight} size=${26}/>
      <span class="mono muted">${item.ref}</span>
      <button class="btn" onClick=${onSymbol}>Bytt …</button>
    <//>
    ${item.stroke && html`<${Grp} cap="Strek"><span class="seg">${[[1.5, 'Tynn'], [2, 'Normal'], [2.75, 'Tykk']].map(([w, l]) => html`
      <button class=${'tog' + (item.weight === w ? ' on' : '')} onClick=${() => set(o => { o.weight = w; })}>${l}</button>`)}</span><//>`}
    <${Grp} cap="Plassering"><${VPlace} item=${item} onValign=${onValign}/><//>`;
  else if (item.type === 'frame') body = html`
    <${Grp} cap="Strek"><input type="number" min="0.1" max="3" step="0.1" value=${item.stroke}
           onInput=${e => set(o => { o.stroke = Math.max(0.1, Number(e.target.value) || 0.4); }, 'stroke' + item.id)}/><span class="unit">mm</span><//>
    <${Grp} cap="Runde hjørner"><input type="number" min="0" max="10" step="0.5" value=${item.radius}
           onInput=${e => set(o => { o.radius = Math.max(0, Number(e.target.value) || 0); }, 'rad' + item.id)}/><span class="unit">mm</span><//>
    <${Grp} cap="Størrelse"><label class="check"><input type="checkbox" checked=${item.autoFit} onChange=${e => set(o => { o.autoFit = e.target.checked; })}/> Rundt hele etiketten</label><//>`;
  return html`
    <div class=${'inspector for-' + item.type}>
      ${body}
      <div class="spacer"></div>
      ${phone && html`<button class="btn icon-only" title="Dupliser" onClick=${onDuplicate}><${Icon} name="copy"/></button>`}
      <button class="btn icon-only danger" title=${`Fjern ${TYPE_NAMES[item.type].toLowerCase()} (Delete)`} onClick=${onDelete}><${Icon} name="trash"/></button>
      ${msgs.length > 0 && html`<div class=${'msgs ' + findings[item.id].level}>${msgs.map(m => html`<div>${m}</div>`)}</div>`}
    </div>`;
}

/** Buttons that place an element at the top, middle or bottom of the tape. */
function VPlace({ item, onValign }) {
  return html`<span class="seg">${V_ALIGN.map(([k, tip]) => html`
    <button class="tog" title=${tip} onClick=${() => onValign(k)}><${Icon} name=${'v-' + k}/></button>`)}</span>`;
}

// ---------------------------------------------------------------- right-click menu (like PowerPoint: mini toolbar + list)

// font dropdown: names shown in their own font, the rest of the menu in the normal screen font
const SYMBOL_FONTS = /^(D050000L|Standard Symbols.*|Dingbats|Symbol|Webdings|Wingdings.*|OpenSymbol|Noto Music|Z003)$/;

/** onPick(family). onMore opens the Google Fonts dialog. */
function FontSelect({ value, fonts, onPick, onMore }) {
  const [open, setOpen] = useState(false), [q, setQ] = useState(''), [up, setUp] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    fonts.forEach(f => D.ensureFont(f));
    const down = e => { if (!ref.current?.contains(e.target)) setOpen(false); };
    window.addEventListener('pointerdown', down, true);
    return () => window.removeEventListener('pointerdown', down, true);
  }, [open]);
  const list = fonts.filter(f => f.toLowerCase().includes(q.toLowerCase()));
  const pick = f => { setOpen(false); setQ(''); onPick(f); };
  return html`
    <div class="font-select" ref=${ref}>
      <button class="font-btn" title="Skrift" onPointerDown=${e => e.preventDefault()} onClick=${() => {
        const r = ref.current.getBoundingClientRect();          // open upwards when there is no room below
        setUp(innerHeight - r.bottom < 400 && r.top > innerHeight - r.bottom); setOpen(!open);
      }}>
        <span>${value ?? '(flere skrifter)'}</span><${Icon} name="chev"/></button>
      ${open && html`<div class=${'font-pop' + (up ? ' up' : '')} onKeyDown=${e => {
          e.stopPropagation();
          if (e.key === 'Escape') setOpen(false);
          if (e.key === 'Enter' && list[0]) pick(list[0]);
        }}>
        <input class="font-q" autofocus placeholder="Søk …" value=${q} onInput=${e => setQ(e.target.value)}/>
        <div class="font-opts">
          ${list.map(f => html`<button class=${f === value ? 'on' : ''} style=${SYMBOL_FONTS.test(f) ? {} : { fontFamily: `"${f}", sans-serif` }}
                                       title=${SYMBOL_FONTS.test(f) ? 'Symbolfont' : f} onClick=${() => pick(f)}>${f}${SYMBOL_FONTS.test(f) ? html` <small>(symboler)</small>` : ''}</button>`)}
          ${!list.length && html`<div class="font-none">Ingen treff her.</div>`}
        </div>
        <button class="font-more" onClick=${() => { setOpen(false); onMore(); }}><${Icon} name="plus"/> Flere fonter fra Google …</button>
      </div>`}
    </div>`;
}

/** ctx: {id, x, y, range}; range = the selected part of the text, or null = the whole element. */
function ContextMenu({ ctx, item, fonts, onFormat, onSet, onAuto, onValign, onDuplicate, onDelete, onClose, onMoreFonts }) {
  const ref = useRef(null);
  const [pos, setPos] = useState({ left: ctx.x, top: ctx.y });
  useLayoutEffect(() => {                        // keep it inside the window
    const r = ref.current.getBoundingClientRect();
    setPos({ left: Math.max(8, Math.min(ctx.x, innerWidth - r.width - 8)), top: Math.max(8, Math.min(ctx.y, innerHeight - r.height - 8)) });
  }, [ctx.x, ctx.y]);
  const isText = item.type === 'text';
  const range = ctx.range;
  const st = isText ? D.rangeStyle(item, range?.[0] ?? null, range?.[1] ?? null) : {};
  const keep = e => e.preventDefault();          // buttons must not take the focus from the text being edited
  const size = st.size ?? item.size;
  const step = d => onFormat({ size: Math.max(3, Math.min(200, Math.round((size + d) * 2) / 2)) });
  return html`
    <div class="ctx menu" ref=${ref} style=${{ position: 'fixed', ...Object.fromEntries(Object.entries(pos).map(([k, v]) => [k, v + 'px'])) }}
         onKeyDown=${e => { if (e.key === 'Escape') { e.preventDefault(); onClose(true); } }}>
      <div class="ctx-head">${isText ? (range ? `Markert tekst · ${range[1] - range[0]} tegn` : 'Hele teksten') : TYPE_NAMES[item.type]}</div>
      <div class="ctx-grid">
        ${isText && html`
          <span class="ctx-label">Skrift</span>
          <${FontSelect} value=${st.font} fonts=${fonts} onPick=${f => onFormat({ font: f })} onMore=${onMoreFonts}/>
          <span class="ctx-label">Størrelse</span>
          <div class="ctx-line">
            <button class=${'chip' + (item.autoSize ? ' on' : '')} onPointerDown=${keep} title="Hele teksten fyller høyden på tapen"
                    onClick=${() => onAuto(!item.autoSize)}>Auto</button>
            <span class="ctx-size">
              <button onPointerDown=${keep} title="Mindre" onClick=${() => step(-1)}>−</button>
              <input type="number" min="3" max="200" step="0.5" value=${st.size ?? ''} placeholder="–" title="Størrelse i punkt"
                     onChange=${e => { const v = Number(e.target.value); if (v >= 3) onFormat({ size: v }); }}/>
              <button onPointerDown=${keep} title="Større" onClick=${() => step(1)}>+</button>
            </span>
            <span class="muted">pt</span>
          </div>
          <span class="ctx-label">Stil</span>
          <div class="ctx-line"><span class="seg">
            ${[['bold', 'F', 'Fet (Ctrl+B)'], ['italic', 'K', 'Kursiv (Ctrl+I)'], ['underline', 'U', 'Understreket (Ctrl+U)']].map(([k, l, tip]) => html`
              <button class=${'tog ' + k + (st[k] ? ' on' : '')} title=${tip} onPointerDown=${keep} onClick=${() => onFormat({ [k]: !st[k] })}>${l}</button>`)}
          </span></div>`}
        <span class="ctx-label">${isText ? 'Justering' : 'Plassering'}</span>
        <div class="ctx-line">
          ${isText && html`<span class="seg">
            ${H_ALIGN.map(([k, tip]) => html`
              <button class=${'tog' + (item.align === k ? ' on' : '')} title=${tip} onPointerDown=${keep} onClick=${() => onSet({ align: k })}><${Icon} name=${'al-' + k}/></button>`)}
          </span>`}
          <span class="seg">
            ${V_ALIGN.map(([k, tip]) => html`
              <button class=${'tog' + (isText && (item.valign || 'middle') === k ? ' on' : '')} title=${tip} onPointerDown=${keep} onClick=${() => onValign(k)}><${Icon} name=${'v-' + k}/></button>`)}
          </span>
        </div>
      </div>
      <div class="ctx-sep"></div>
      <button class="ctx-act" onPointerDown=${keep} onClick=${() => { onClose(); onDuplicate(); }}><${Icon} name="copy"/>Dupliser<small>Ctrl+D</small></button>
      <button class="ctx-act danger" onPointerDown=${keep} onClick=${() => { onClose(); onDelete(); }}><${Icon} name="trash"/>Fjern<small>Delete</small></button>
    </div>`;
}

// ---------------------------------------------------------------- Google Fonts

const FONT_CATS = { 'Sans Serif': 'Uten seriffer', 'Serif': 'Med seriffer', 'Display': 'Dekor', 'Handwriting': 'Håndskrift',
                    'Monospace': 'Fast bredde' };
const previewLinks = new Set();
function googlePreview(family, text) {          // the font from Google just for the preview (only the letters shown)
  const key = family + '|' + text;
  if (previewLinks.has(key)) return;
  previewLinks.add(key);
  const l = document.createElement('link');
  l.rel = 'stylesheet';
  l.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(family)}&text=${encodeURIComponent(text + family)}`;
  document.head.appendChild(l);
}

/** Google Fonts: search, download and remove. onUse(family) sets the font on the text the dialog was opened for. */
function FontPicker({ sample, current, onUse, onClose, onChanged, toast }) {
  const [q, setQ] = useState(''), [cat, setCat] = useState(''), [res, setRes] = useState(null), [err, setErr] = useState('');
  const [text, setText] = useState(sample || 'Kabel A – Stue 2 · Æøå 123');
  const [busy, setBusy] = useState(null);
  const load = () => getJSON(`/api/fonts/google?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&limit=60`)
    .then(r => { setRes(r); setErr(''); }).catch(e => setErr(e.message));
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [q, cat]);
  const add = async f => {
    setBusy(f.family);
    try {
      await postJSON('/api/fonts/google', { family: f.family });
      await onChanged();
      await D.ensureFont(f.family);
      onUse(f.family);
      toast(`«${f.family}» er lagt til.`, 'ok');
      load();
    } catch (e) { toast(e.message, 'error', 6000); }
    finally { setBusy(null); }
  };
  const remove = async f => {
    await del('/api/fonts/google?family=' + encodeURIComponent(f.family));
    await onChanged(); load();
  };
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal wide" onPointerDown=${e => e.stopPropagation()} onKeyDown=${e => { if (e.key === 'Escape') onClose(); }}>
        <div class="modal-head"><b>Flere fonter</b><button class="btn icon-only" onClick=${onClose}><${Icon} name="x"/></button></div>
        <div class="icon-tabs">
          <button class=${'chip' + (cat === '' ? ' on' : '')} onClick=${() => setCat('')}>Alle</button>
          ${Object.entries(FONT_CATS).map(([k, l]) => html`<button class=${'chip' + (cat === k ? ' on' : '')} onClick=${() => setCat(k)}>${l}</button>`)}
        </div>
        <div class="font-search">
          <label class="search"><${Icon} name="search"/><input autofocus placeholder="Søk etter font: Roboto, Oswald, Caveat …" value=${q} onInput=${e => setQ(e.target.value)}/></label>
          <label class="search sample"><input title="Prøvetekst" value=${text} onInput=${e => setText(e.target.value)}/></label>
        </div>
        <div class="picker-note">${err || (res ? `${res.total} fonter fra Google Fonts, de mest brukte først. Lagt til fonter brukes både på skjermen og i utskriften.` : 'Henter …')}</div>
        <div class="font-list">
          ${(res?.fonts || []).map(f => { googlePreview(f.family, text); return html`
            <div class=${'font-row' + (f.family === current ? ' cur' : '')} key=${f.family}>
              <div class="font-name"><b>${f.family}</b><small>${FONT_CATS[f.category] || f.category}${f.styles.includes('700') ? ' · fet' : ''}${f.styles.some(s => s.endsWith('i')) ? ' · kursiv' : ''}</small></div>
              <div class="font-sample" style=${{ fontFamily: `"${f.family}", sans-serif` }}>${text}</div>
              ${f.installed ? html`
                <button class="btn" onClick=${() => onUse(f.family)}>Bruk</button>
                <button class="btn icon-only ghost" title="Fjern fonten" onClick=${() => remove(f)}><${Icon} name="trash"/></button>`
              : html`<button class="btn primary" disabled=${busy} onClick=${() => add(f)}>${busy === f.family ? 'Henter …' : 'Legg til'}</button>`}
            </div>`; })}
        </div>
        <div class="picker-foot">Fontene lastes ned fra Google Fonts (fritt lisensiert, stort sett SIL Open Font License) og lagres på serveren.</div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- print preview: the pieces exactly as they come out

/** urls: print image per label (null while it is made). onPrint is called once per click; Ctrl+Enter is handled by App. */
function PrintPreview({ doc, urls, colours: col, copies, mirror, chain, findings, printing, onPrint, onClose }) {
  const t = D.TAPES[doc.tape];
  const pieces = [[0]];
  for (let i = 1; i < doc.segments.length; i++) { if (doc.cuts[i - 1]) pieces.push([i]); else pieces[pieces.length - 1].push(i); }
  const len = i => D.segLength(doc.segments[i]);
  const total = doc.segments.reduce((a, _s, i) => a + len(i), 0);
  const H = 76, k = H / t.width;                    // px per mm
  const multiply = col.ink === '#111111';           // black ink: show the white of the print image as tape colour
  const n = pieces.length * copies;
  const printBtn = useRef(null);
  useLayoutEffect(() => { printBtn.current.focus(); }, []);      // at once: Enter prints, Tab goes to the others
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal preview" onPointerDown=${e => e.stopPropagation()}>
        <div class="modal-head"><b>Forhåndsvisning</b><button class="btn icon-only" onClick=${onClose}><${Icon} name="x"/></button></div>
        <p class="preview-info">
          ${n} ${n === 1 ? 'etikett' : 'etiketter'} på ${t.name} mm tape · ${fmtTape(total)} tape${copies > 1 ? ` per kopi (${copies} kopier)` : ''}
          ${mirror ? ' · speilvendt' : ''}${chain ? ' · siste klippes ved neste utskrift' : ''}</p>
        <div class="preview-strip">
          ${pieces.map((p, pi) => html`
            ${pi > 0 && html`<div class="preview-cut" title="Klippes her"><${Icon} name="scissors"/></div>`}
            <div class="preview-piece" style=${{ background: col.bg, transform: mirror ? 'scaleX(-1)' : '' }}>
              ${p.map(i => urls[i] ? html`<img src=${urls[i]} style=${{ width: len(i) * k + 'px', height: H + 'px', mixBlendMode: multiply ? 'multiply' : 'normal' }}/>`
                : html`<div class="preview-wait" style=${{ width: len(i) * k + 'px', height: H + 'px' }}>…</div>`)}
            </div>`)}
        </div>
        ${findings.length > 0 && html`<div class="preview-findings">${findings.map(f => html`<div class=${f.level}><${Icon} name=${f.level === 'error' ? 'x' : 'warn'}/>
          ${doc.segments.length > 1 ? `Etikett ${f.seg + 1}: ` : ''}${f.message}</div>`)}</div>`}
        <div class="preview-actions">
          <span class="muted">Svart-hvitt i 180 dpi, slik skriveren får det.</span>
          <div class="spacer"></div>
          <button class="btn" onClick=${onClose}>Avbryt</button>
          <button class="btn primary" ref=${printBtn} disabled=${printing} onClick=${onPrint}><${Icon} name="print"/>Skriv ut</button>
        </div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- many labels from a list, a table or a series

/**
 * "Flere etiketter": template is the label that is copied, otherLength the length of the rest of the row, rev a counter
 * that goes up when a font or code has arrived (the labels are then laid out again). onUse(segments).
 */
function BulkDialog({ template, tape, colours: col, otherLength, rev, onUse, onClose }) {
  const [mode, setMode] = useState('list');
  const [text, setText] = useState(''), [isFile, setIsFile] = useState(false);
  const [delim, setDelim] = useState('auto'), [head, setHead] = useState(null);      // null = automatic
  const [ser, setSer] = useState({ before: '', from: '1', to: '10', after: '' });
  const file = useRef(null);
  const fields = useMemo(() => B.fieldsOf(template), [template]);
  const target = B.targetOf(template);

  const table = useMemo(() => {
    if (mode === 'series') { try { return { rows: B.series(ser.from, ser.to, ser.before, ser.after) }; } catch (e) { return { rows: [], error: e.message }; } }
    const all = B.parseTable(text, delim === 'auto' ? B.detectDelimiter(text, isFile, fields) : delim);
    const hasHead = head ?? B.isHeader(all[0], fields);
    return { header: hasHead ? all[0] : null, hasHead, rows: hasHead ? all.slice(1) : all };
  }, [mode, text, isFile, delim, head, ser, fields]);
  const tooMany = table.rows.length > B.MAX_LABELS;
  const made = useMemo(() => B.makeLabels(template, tape, table.rows.slice(0, B.MAX_LABELS), table.header), [template, tape, table, rev]);
  const segs = made.segments, n = segs.length;
  const total = segs.reduce((a, s) => a + D.segLength(s), 0);
  const svgs = useMemo(() => segs.map(s => D.segmentSvg(s, tape, { bg: col.bg, ink: col.ink })), [segs, col.bg, col.ink]);
  const pending = B.codesPending(segs), badCodes = B.codeErrors(segs), long = B.tooLong(segs);
  const tooMuchTape = total + otherLength > B.MAX_ROW_MM;

  const problems = [
    table.error,
    tooMany && `Listen har ${table.rows.length} rader. Høyst ${B.MAX_LABELS} etiketter om gangen: del den opp.`,
    tooMuchTape && `Raden blir lengre enn ${B.MAX_ROW_MM / 1000} meter. Del den opp.`,
  ].filter(Boolean);
  const warnings = [
    n > 0 && made.missing.length > 0 && `Fant ingen kolonne for ${made.missing.map(f => `{${f}}`).join(', ')}.`,
    badCodes > 0 && `${badCodes} ${badCodes === 1 ? 'kode' : 'koder'} kan ikke lages av teksten i listen.`,
    long > 0 && `${long} ${long === 1 ? 'etikett får' : 'etiketter får'} ikke plass på den faste lengden.`,
  ].filter(Boolean);
  const where = fields.length ? `Feltene ${fields.map(f => `{${f}}`).join(', ')} på etiketten fylles ut.`
    : target?.type === 'qr' ? 'Hver rad blir innholdet i QR-koden.' : target?.type === 'barcode' ? 'Hver rad blir innholdet i strekkoden.'
    : target?.text?.trim() ? `Hver rad erstatter teksten «${target.text.split('\n')[0].slice(0, 30)}». Resten av etiketten blir lik.` : 'Hver rad blir teksten på en etikett.';
  const ready = n > 0 && !problems.length && !pending;
  const use = () => { if (ready) onUse(segs); };
  const openFile = async f => { if (!f) return; setText(B.decodeText(await f.arrayBuffer())); setIsFile(true); setDelim('auto'); setHead(null); };
  const serField = (k, cap, w) => html`<label class="field">${cap}<input class="mono" name=${k} style=${{ width: w + 'px' }} value=${ser[k]} onInput=${e => setSer({ ...ser, [k]: e.target.value })}/></label>`;

  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal wide bulk" onPointerDown=${e => e.stopPropagation()}
           onKeyDown=${e => { e.stopPropagation(); if (e.key === 'Escape') onClose(); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); use(); } }}>
        <div class="modal-head"><b>Flere etiketter</b><button class="btn icon-only" title="Lukk" onClick=${onClose}><${Icon} name="x"/></button></div>
        <div class="bulk-body">
          <div class="bulk-line">
            <button class=${'chip' + (mode === 'list' ? ' on' : '')} onClick=${() => setMode('list')}>Liste eller tabell</button>
            <button class=${'chip' + (mode === 'series' ? ' on' : '')} onClick=${() => setMode('series')}>Nummerserie</button>
          </div>
          ${mode === 'list' ? html`
            <textarea autofocus rows="7" spellcheck="false" placeholder=${'Én etikett per linje. Lim inn en liste, eller celler fra Excel.\n\nSalt\nPepper\nKanel'}
              value=${text} onInput=${e => { setText(e.target.value); if (!e.target.value) setIsFile(false); }}
              onDragOver=${e => e.preventDefault()} onDrop=${e => { const f = e.dataTransfer.files[0]; if (f) { e.preventDefault(); openFile(f); } }}></textarea>
            <div class="bulk-line">
              <button class="btn" onClick=${() => file.current.click()}>Åpne CSV-fil …</button>
              <input type="file" ref=${file} accept=".csv,.tsv,.txt,text/csv,text/plain" hidden onChange=${e => { openFile(e.target.files[0]); e.target.value = ''; }}/>
              <label class="field">Kolonner deles av <select value=${delim} onChange=${e => setDelim(e.target.value)}>
                <option value="auto">Automatisk</option><option value=";">Semikolon</option><option value=",">Komma</option>
                <option value=${'\t'}>Tabulator</option><option value="">Ingenting (én kolonne)</option></select></label>
              <label class="check"><input type="checkbox" checked=${!!table.hasHead} onChange=${e => setHead(e.target.checked)}/> Første linje er overskrifter</label>
            </div>`
          : html`<div class="bulk-line">
              ${serField('before', 'Tekst foran', 130)}${serField('from', 'Fra', 64)}${serField('to', 'Til', 64)}${serField('after', 'Tekst bak', 130)}
            </div><div class="hint">Tall (1 til 24 eller 01 til 24), bokstaver (A til F) eller begge deler (A1 til D6).</div>`}
          <div class="hint">${where}${fields.length ? '' : ' Vil du fylle ut flere steder, skriv felt som {navn} og {hylle} på etiketten først, også i QR-koden. {nr} teller 1, 2, 3 …'}</div>
          ${problems.map(m => html`<div class="bulk-msg error"><${Icon} name="x"/>${m}</div>`)}
          ${warnings.map(m => html`<div class="bulk-msg warn"><${Icon} name="warn"/>${m}</div>`)}
          <div class="bulk-list">${svgs.map((svg, i) => html`<${Svg} key=${i} cls="thumb-svg" svg=${svg} style=${{ width: D.segLength(segs[i]) / D.TAPES[tape].width * 40 + 'px' }}/>`)}</div>
        </div>
        <div class="preview-actions">
          <span class="muted">${n ? `${n} ${n === 1 ? 'etikett' : 'etiketter'} · ${fmtTape(total)} tape. Erstatter etiketten du står på (kan angres).` : ''}</span>
          <div class="spacer"></div>
          <button class="btn" onClick=${onClose}>Avbryt</button>
          <button class="btn primary" disabled=${!ready} onClick=${use}>${pending ? 'Lager koder …' : n ? `Lag ${n} ${n === 1 ? 'etikett' : 'etiketter'}` : 'Lag etiketter'}</button>
        </div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- a template with fields

const capital = s => s.charAt(0).toUpperCase() + s.slice(1);

/** Ask for the fields of a template. template: the label, already for the tape. onUse(label), onEdit(): use it with the fields in it. */
function FillDialog({ title, template, tape, colours: col, rev, onUse, onEdit, onClose }) {
  const fields = useMemo(() => B.fieldsOf(template), [template]);
  const [values, setValues] = useState({});
  const form = useRef(null);
  useEffect(() => { form.current.querySelector('input')?.focus(); }, []);
  const fill = names => B.makeLabels(template, tape, [names.map(f => values[f] || '')], names).segments[0];
  const seg = useMemo(() => fill(fields.filter(f => values[f])), [template, tape, values, rev]);     // empty fields still show their name
  const segs = [seg], bad = B.codeErrors(segs), pending = B.codesPending(segs), long = B.tooLong(segs);
  const some = fields.some(f => (values[f] || '').trim());
  const use = () => { if (some && !pending) onUse(fill(fields)); };
  const enter = (e, i) => {                       // Enter: the next field, and after the last one the label
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const next = form.current.querySelectorAll('input')[i + 1];
    if (next) next.focus(); else use();
  };
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal fill" onPointerDown=${e => e.stopPropagation()} onKeyDown=${e => { e.stopPropagation(); if (e.key === 'Escape') onClose(); }}>
        <div class="modal-head"><b>${title}</b><button class="btn icon-only" title="Lukk" onClick=${onClose}><${Icon} name="x"/></button></div>
        <div class="bulk-body" ref=${form}>
          <div class="fill-show"><${Svg} cls="thumb-svg" svg=${D.segmentSvg(seg, tape, { bg: col.bg, ink: col.ink })}
            style=${{ aspectRatio: `${D.segLength(seg)} / ${D.TAPES[tape].width}` }}/></div>
          ${fields.map((f, i) => html`<label class="fill-field" key=${f}><span>${capital(f)}</span>
            <input name=${f} autocomplete="off" enterkeyhint=${i < fields.length - 1 ? 'next' : 'done'} value=${values[f] || ''}
              onInput=${e => setValues({ ...values, [f]: e.target.value })} onKeyDown=${e => enter(e, i)}/></label>`)}
          ${bad > 0 && html`<div class="bulk-msg warn"><${Icon} name="warn"/>Koden kan ikke lages av denne teksten.</div>`}
          ${long > 0 && html`<div class="bulk-msg warn"><${Icon} name="warn"/>Teksten får ikke plass på den faste lengden.</div>`}
        </div>
        <div class="preview-actions">
          <button class="btn" title="Sett inn malen med feltene i, for å endre utseendet eller fylle dem fra en liste" onClick=${onEdit}>Rediger malen</button>
          <div class="spacer"></div>
          <button class="btn primary" disabled=${!some || pending} onClick=${use}>Lag etikett</button>
        </div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- keys for Claude and the command line

const selectAll = e => e.currentTarget.select();
/** Text to copy. The clipboard cannot be written to over plain http, so the text is only selected. */
const CopyLine = ({ caption, value }) => html`<label class="copy-line"><span>${caption}</span><input class="mono" readonly value=${value} onFocus=${selectAll} onClick=${selectAll}/></label>`;

/** Make and delete keys, allow printing, and write the rules Claude gets. */
function KeysDialog({ toast, onClose }) {
  const [data, setData] = useState(null), [rules, setRules] = useState('');
  const [name, setName] = useState(''), [may, setMay] = useState(false), [made, setMade] = useState(null);
  const load = () => getJSON('/api/keys').then(d => { setData(d); return d; });
  const attempt = p => p.catch(e => toast(e.message, 'error'));
  useEffect(() => { attempt(load().then(d => setRules(d.rules))); }, []);
  const create = () => attempt(postJSON('/api/keys', { name: name || 'Claude', print: may }).then(k => { setMade(k); setName(''); setMay(false); return load(); }));
  const allow = (k, print) => attempt(postJSON('/api/keys/' + k.id, { print }, 'PATCH').then(load, e => { load(); throw e; }));
  const remove = k => { if (confirm(`Slette nøkkelen «${k.name}»? Den slutter å virke med en gang.`)) attempt(del('/api/keys/' + k.id).then(() => { if (made?.id === k.id) setMade(null); return load(); })); };
  const saveRules = () => attempt(postJSON('/api/keys/rules', { rules }, 'PUT').then(() => { toast('Reglene er lagret.', 'ok'); return load(); }));
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal wide keys" onPointerDown=${e => e.stopPropagation()} onKeyDown=${e => { e.stopPropagation(); if (e.key === 'Escape') onClose(); }}>
        <div class="modal-head"><b>Claude og kommandolinje</b><button class="btn icon-only" title="Lukk" onClick=${onClose}><${Icon} name="x"/></button></div>
        ${data && html`<div class="bulk-body">
          <div class="hint">Med en nøkkel kan Claude eller kommandoen <code>merkelapp</code> på en annen maskin lage etiketter her. Uten «Kan skrive ut» kan de bare lage og vise dem.</div>
          ${!data.mcp && html`<div class="bulk-msg warn"><${Icon} name="warn"/><span>Claude kan ikke koble til ennå: serveren mangler MCP. Installer med <code>pip install "merkelapp[mcp]"</code>.</span></div>`}
          <div class="bulk-line">
            <label class="field">Navn <input name="key-name" placeholder="Claude på PC-en" value=${name} onInput=${e => setName(e.target.value)} onKeyDown=${e => e.key === 'Enter' && create()}/></label>
            <label class="check"><input type="checkbox" checked=${may} onChange=${e => setMay(e.target.checked)}/> Kan skrive ut</label>
            <button class="btn" onClick=${create}>Lag nøkkel</button>
          </div>
          ${made && html`<div class="key-new">
            <b>Nøkkelen vises bare nå. Kopier det du trenger:</b>
            <${CopyLine} caption="Nøkkel" value=${made.key}/>
            ${data.mcp && html`<${CopyLine} caption="Claude Code" value=${`claude mcp add --transport http merkelapp ${location.origin}/mcp --header "Authorization: Bearer ${made.key}"`}/>`}
            ${!/^(localhost|127\.|\[::1)/.test(location.hostname) && html`<${CopyLine} caption="Kommandolinje, installer (Mac og Linux)" value=${`mkdir -p ~/.local/bin && curl -fo ~/.local/bin/merkelapp ${location.origin}/cli && chmod +x ~/.local/bin/merkelapp`}/>`}
            <${CopyLine} caption="Kommandolinje, koble til (spør om nøkkelen)" value=${`merkelapp connect ${location.origin}`}/>
          </div>`}
          ${data.keys.map(k => html`<div class="key-row" key=${k.id}><b>${k.name}</b><small class="muted">${fmtTime(k.created)}</small><div class="spacer"></div>
            <label class="check"><input type="checkbox" checked=${k.print} onChange=${e => allow(k, e.target.checked)}/> Kan skrive ut</label>
            <button class="btn icon-only" title=${`Slett nøkkelen ${k.name}`} onClick=${() => remove(k)}><${Icon} name="trash"/></button></div>`)}
          <label class="rules"><b>Faste regler for etikettene</b><span class="hint">Claude får disse hver gang, sammen med malene dine.</span>
            <textarea rows="5" value=${rules} onInput=${e => setRules(e.target.value)}></textarea></label>
          <div class="bulk-line"><button class="btn" disabled=${rules === data.rules} onClick=${saveRules}>Lagre reglene</button></div>
          <div class="hint">Teksten og bildet av etiketter Claude lager, og titler fra historikken når Claude søker i den, sendes til Claude som en del av samtalen.</div>
        </div>`}
      </div>
    </div>`;
}

// ---------------------------------------------------------------- row of labels

/** exact: print images per label ("Som utskrift"), or null = drawn from the document. */
function Row({ doc, cur, colours: col, exact, phone, onSelect, onCut, onAdd, onBulk, onMenu, onRestart }) {
  const strip = useRef(null);
  // keep the current label in sight when the row is longer than the screen
  useEffect(() => { strip.current.querySelector('.thumb.cur')?.scrollIntoView({ block: 'nearest', inline: 'nearest' }); }, [cur, doc.segments.length, D.segLength(doc.segments[cur] || doc.segments[0])]);
  return html`
    <div class="row">
      <div class="row-scroll" ref=${strip}>
        ${doc.segments.map((s, i) => html`
          ${i > 0 && html`<button class=${'cut' + (doc.cuts[i - 1] ? ' on' : '')} key=${'c' + i}
               title=${doc.cuts[i - 1] ? 'Klippes her. Klikk for å la etikettene henge sammen.' : 'Henger sammen. Klikk for å klippe her.'}
               onClick=${() => onCut(i - 1)}><${Icon} name=${doc.cuts[i - 1] ? 'scissors' : 'link'}/></button>`}
          <button class=${'thumb' + (i === cur ? ' cur' : '')} key=${'s' + i} title=${`Etikett ${i + 1} – høyreklikk for flere valg`}
                  onClick=${() => onSelect(i)} onContextMenu=${e => { e.preventDefault(); onMenu(i, e.clientX, e.clientY); }}>
            ${exact && exact[i] ? html`<img class="thumb-img" src=${exact[i]} style=${{ width: (D.segLength(s) / D.TAPES[doc.tape].width) * 40 + 'px' }}/>`
              : html`<${Svg} cls="thumb-svg" svg=${D.segmentSvg(s, doc.tape, { bg: col.bg, ink: col.ink })}
                    style=${{ width: (D.segLength(s) / D.TAPES[doc.tape].width) * 40 + 'px' }}/>`}
          </button>`)}
        <button class="add-seg" onClick=${onAdd} title="Legg til en etikett til i rekken"><${Icon} name="plus"/><span>Legg til etikett</span></button>
        ${!phone && html`<button class="add-many" onClick=${onBulk} title="Lag mange like etiketter fra en liste, Excel, CSV eller en nummerserie"><${Icon} name="copy"/> Flere etiketter …</button>`}
      </div>
      ${phone ? html`<button class="btn ghost icon-only" title="Valg for etiketten"
          onClick=${e => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); onMenu(cur, r.right, r.bottom + 6); }}><${Icon} name="more"/></button>`
      : html`<button class="btn ghost restart" onClick=${onRestart} title="Fjern alt og begynn med en tom etikett (kan angres med Ctrl+Z)"><${Icon} name="restart"/> Start på nytt</button>`}
    </div>`;
}

// ---------------------------------------------------------------- library (history, templates)

/** History and templates; on a phone a page of its own (open, onClose). The server searches the history (it can be long), templates are filtered here. */
function Library({ open, onClose, tab, setTab, history, templates, search, setSearch, tape, rev, colours: col, onOpen, onAppend, onReprint, onDelete, onTemplate, onDeleteTemplate }) {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  // laid out here: the widths in the built-in templates are not known, and a font may have arrived
  const drawn = useMemo(() => templates.filter(t => D.TAPES[t.doc.tape]).map(t => ({ ...t, label: D.layout(D.clone(t.doc.segments[0]), t.doc.tape) })), [templates, rev]);
  const tpl = drawn.filter(t => words.every(w => t.title.toLowerCase().includes(w)));
  return html`
    <aside class=${'library' + (open ? ' open' : '')}>
      <div class="tabs">
        <button class=${tab === 'history' ? 'on' : ''} onClick=${() => setTab('history')}>Historikk</button>
        <button class=${tab === 'templates' ? 'on' : ''} onClick=${() => setTab('templates')}>Maler</button>
        <button class="lib-close" title="Lukk" onClick=${onClose}><${Icon} name="x"/></button>
      </div>
      <label class="search"><${Icon} name="search"/><input placeholder="Søk …" value=${search} onInput=${e => setSearch(e.target.value)}/></label>
      <div class="list">
        ${tab === 'history' ? (history.length ? history.map(e => html`
          <div class="entry" key=${e.id} onClick=${() => onOpen(e)}>
            <img src=${`/api/history/${e.id}/png`} loading="lazy"/>
            <div class="meta"><b>${e.title}</b><small>${D.TAPES[e.tape]?.name || e.tape} mm · ${fmtTime(e.time)}${e.segments > 1 ? ` · ${e.segments} etiketter` : ''}</small></div>
            <div class="acts">
              <button title="Skriv ut igjen" onClick=${ev => { ev.stopPropagation(); onReprint(e); }}><${Icon} name="print"/></button>
              <button title="Legg til i rekken" onClick=${ev => { ev.stopPropagation(); onAppend(e); }}><${Icon} name="plus"/></button>
              <button title="Slett" onClick=${ev => { ev.stopPropagation(); onDelete(e); }}><${Icon} name="trash"/></button>
            </div>
          </div>`) : html`<p class="empty">${search ? 'Fant ingenting.' : 'Ingen utskrifter ennå. Alt du skriver ut havner her.'}</p>`)
        : tpl.map(t => html`
          <div class="entry" key=${t.id} onClick=${() => onTemplate(t)}>
            <${Svg} cls="tpl-svg" svg=${D.segmentSvg(t.label, t.doc.tape, { bg: col.bg, ink: col.ink })}/>
            <div class="meta"><b>${t.title}</b><small>${D.TAPES[t.tape]?.name || t.tape} mm${t.builtin ? '' : ' · egen'}${B.fieldsOf(t.doc.segments[0]).length ? ' · fylles ut' : ''}</small></div>
            ${!t.builtin && html`<div class="acts"><button title="Slett mal" onClick=${ev => { ev.stopPropagation(); onDeleteTemplate(t); }}><${Icon} name="trash"/></button></div>`}
          </div>`)}
      </div>
    </aside>`;
}

// ---------------------------------------------------------------- symbol picker

/** One of the printable icons, for lists and the inspector. */
function IconPreview({ nodes, stroke, weight = 2, size = 26 }) {
  return html`<svg class="icon-prev" width=${size} height=${size} viewBox="0 0 24 24"
    dangerouslySetInnerHTML=${{ __html: D.iconBody(nodes, stroke, 'currentColor', weight) }}></svg>`;
}

const ICON_TABS = [['', 'Alle ikoner'], ['mdi', 'Material (Home Assistant)'], ['tabler', 'Tabler'], ['lucide', 'Lucide'],
                   ['tabler-filled', 'Tabler fylt'], ['emoji', 'Emoji']];

// onPick({type: 'icon', ref, nodes, stroke} | {type: 'symbol', char})
function SymbolPicker({ onPick, onClose }) {
  const [q, setQ] = useState(''), [list, setList] = useState([]), [tab, setTab] = useState(LS.get('iconTab', ''));
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setBusy(true);
    const t = setTimeout(() => {
      const url = tab === 'emoji' ? '/api/symbols?q=' + encodeURIComponent(q)
        : `/api/icons?q=${encodeURIComponent(q)}&set=${tab}`;
      getJSON(url).then(setList).catch(() => setList([])).finally(() => setBusy(false));
    }, 160);
    return () => clearTimeout(t);
  }, [q, tab]);
  const choose = k => { setTab(k); LS.set('iconTab', k); };
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal wide" onPointerDown=${e => e.stopPropagation()}>
        <div class="modal-head"><b>Velg ikon</b><button class="btn icon-only" onClick=${onClose}><${Icon} name="x"/></button></div>
        <div class="icon-tabs">${ICON_TABS.map(([k, l]) => html`<button class=${'chip' + (tab === k ? ' on' : '')} onClick=${() => choose(k)}>${l}</button>`)}</div>
        <label class="search"><${Icon} name="search"/><input autofocus placeholder="Søk: stikkontakt, lys, wifi, router, mdi:home …" value=${q}
          onInput=${e => setQ(e.target.value)} onKeyDown=${e => { if (e.key === 'Escape') onClose(); }}/></label>
        <div class="picker-note">${busy ? 'Søker …' : q ? `${list.length}${list.length >= 240 ? '+' : ''} treff` : tab === 'emoji' ? 'Emoji' : 'Vanlige ikoner – søk for å finne flere (norsk eller engelsk)'}</div>
        <div class="symbols">${tab === 'emoji'
          ? list.map(s => html`<button title=${s.name} onClick=${() => onPick({ type: 'symbol', char: s.char })}>${s.char}</button>`)
          : list.map(i => html`<button key=${i.ref} title=${i.ref} onClick=${() => onPick({ type: 'icon', ref: i.ref, nodes: i.nodes, stroke: i.stroke })}>
              <${IconPreview} nodes=${i.nodes} stroke=${i.stroke}/></button>`)}</div>
        <div class="picker-foot">Material Design Icons (Apache-2.0) · Tabler (MIT) · Lucide (ISC)</div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- app

/** The whole app. Event handlers read the document from docRef: the `doc` they closed over may be a render old. */
function App() {
  const [info, setInfo] = useState(null);
  const [status, setStatus] = useState({ connected: false, summary: 'Ser etter skriveren …' });
  const [online, setOnline] = useState(false);
  const [doc, setDocState] = useState(null);
  const [cur, setCur] = useState(0);
  const [sel, setSel] = useState(null);
  const [editing, setEditing] = useState(null);
  const [tapeMode, setTapeMode] = useState(LS.get('tapeMode', 'auto'));
  const [fonts, setFonts] = useState(['Liberation Sans']);
  const [history, setHistory] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [tab, setTab] = useState('history');
  const [search, setSearch] = useState('');
  const [checks, setChecks] = useState([]);
  const [printing, setPrinting] = useState(false);
  const [printMsg, setPrintMsg] = useState('');
  const [toasts, setToasts] = useState([]);
  const [copies, setCopies] = useState(1);
  const [chain, setChain] = useState(false);
  const [mirror, setMirror] = useState(false);
  const [exact, setExact] = useState(false);
  const [exactPngs, setExactPngs] = useState([]);
  const [preview, setPreview] = useState(false);
  const [previewFirst, setPreviewFirst] = useState(LS.get('previewFirst', false));
  const [menu, setMenu] = useState(null);
  const phone = usePhone(), low = useRoom();
  const [libOpen, setLibOpen] = useState(false);        // phone: the library covers the page
  const [ctx, setCtx] = useState(null);                 // right-click menu: {id, x, y, range}
  const [fontPicker, setFontPicker] = useState(null);    // {id, range}: where a chosen font goes
  const [symbolFor, setSymbolFor] = useState(null);     // 'new' | item id
  const [rev, bump] = useState(0);                     // counts fonts and codes that have arrived
  const [bulk, setBulk] = useState(null);               // the label that "Flere etiketter" starts from
  const [fill, setFill] = useState(null);               // the template whose fields are asked for
  const [keysOpen, setKeysOpen] = useState(false);
  const undo = useRef({ stack: [], i: -1, key: null, at: 0 });     // documents as JSON; i = the current one
  const docRef = useRef(null);          // always the newest document (event handlers must not see old ones)
  const curRef = useRef(0);
  curRef.current = cur;
  const goSeg = i => { curRef.current = i; setCur(i); };
  const live = useRef(null);
  const fileInput = useRef(null), lbxInput = useRef(null);
  const replaceFor = useRef(null);      // id of the picture that the next chosen file replaces
  const printBusy = useRef(false);      // set at once, unlike the state `printing`: two quick clicks are one job

  const toast = useCallback((text, kind = '', ms = 3500) => {
    const id = Math.random();
    setToasts(t => [...t, { id, text, kind }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), ms);
  }, []);

  // ---- start
  useEffect(() => {
    D.setFontListener(() => bump(v => v + 1));
    D.setCodeListener(() => { if (docRef.current) amendDoc(d => d.segments.forEach(s => D.layout(s, d.tape))); bump(v => v + 1); });
    getJSON('/api/info').then(i => {
      D.setTapes(i.tapes); setInfo(i); setStatus(i.status);
      const saved = LS.get('draft', null);
      const tape = saved?.tape && D.TAPES[saved.tape] ? saved.tape : (i.status?.tape || LS.get('lastTape', 12));
      const d = saved && D.TAPES[saved.tape] ? saved : D.newDoc(tape);
      setDoc(d, null, true);
      const made = new URLSearchParams(location.search).get('etikett');       // the link Claude gives to its labels
      if (made) {
        window.history.replaceState(null, '', '/');
        return getJSON('/api/labels/' + encodeURIComponent(made)).then(shown => { setDoc(shown); toast('Her er etikettene. Raden du hadde fra før får du tilbake med «Angre».', '', 6000); }, e => toast(e.message, 'error', 8000));
      }
      setEditing(d.segments[0].items.find(x => x.type === 'text' && !x.text)?.id || null);
    }).catch(e => toast('Får ikke kontakt med serveren: ' + e.message, 'error', 8000));
    reloadFonts();
    reloadLibrary();
    live.current = new Live(m => {
      if (m.type === 'status') setStatus(m.status);
    }, setOnline);
  }, []);

  const reloadFonts = () => getJSON('/api/fonts').then(setFonts).catch(() => {});
  const reloadLibrary = () => {
    getJSON('/api/history?search=' + encodeURIComponent(search)).then(setHistory).catch(() => {});
    getJSON('/api/templates').then(setTemplates).catch(() => {});
  };
  useEffect(() => { const t = setTimeout(() => getJSON('/api/history?search=' + encodeURIComponent(search)).then(setHistory).catch(() => {}), 200); return () => clearTimeout(t); }, [search]);

  // ---- document + undo
  // a new step. Changes with the same key right after each other (typing, dragging) are one step. reset: forget the history
  function setDoc(d, key = null, reset = false) {
    const u = undo.current, json = JSON.stringify(d), now = Date.now();
    if (reset) { u.stack = [json]; u.i = 0; }
    else if (key && key === u.key && now - u.at < 1500 && u.i > 0) u.stack[u.i] = json;
    else if (json !== u.stack[u.i]) { u.stack = u.stack.slice(0, u.i + 1); u.stack.push(json); if (u.stack.length > 200) u.stack.shift(); u.i = u.stack.length - 1; }
    u.key = key; u.at = now;
    docRef.current = d;
    setDocState(d);
    saveDraft(d);
  }
  // alter the document without a step of its own: the current step is replaced, "Gjør om" is kept
  function amendDoc(fn) {
    const u = undo.current, d = D.clone(docRef.current);
    fn(d);
    u.stack[u.i] = JSON.stringify(d);
    docRef.current = d; setDocState(d); saveDraft(d);
  }
  // undo (-1) and redo (1)
  const step = dir => {
    const u = undo.current, j = u.i + dir;
    if (j < 0 || j >= u.stack.length) return;
    u.i = j; u.key = null;
    const d = JSON.parse(u.stack[j]);
    docRef.current = d; setDocState(d); saveDraft(d);
    goSeg(Math.min(curRef.current, d.segments.length - 1)); setEditing(null);
  };

  // change the current segment: fn(seg, doc)
  const change = useCallback((fn, key = null) => {
    const d = D.clone(docRef.current);
    const s = d.segments[Math.min(curRef.current, d.segments.length - 1)];
    fn(s, d);
    D.layout(s, d.tape);
    setDoc(d, key);
  }, []);
  // change the whole document: fn(doc)
  const changeDoc = (fn, key = null) => {
    const d = D.clone(docRef.current); fn(d); d.segments.forEach(s => D.layout(s, d.tape)); setDoc(d, key); return d;
  };

  // ---- tape: follow the printer unless chosen
  const tape = tapeMode === 'auto' ? (status?.connected && status.tape && D.TAPES[status.tape] ? status.tape : doc?.tape) : tapeMode;
  useEffect(() => {
    if (!doc || !tape || tape === doc.tape) return;
    amendDoc(d => D.convertTape(d, tape));
    LS.set('lastTape', tape);
    setBulk(b => b && D.clone(docRef.current.segments[curRef.current]));      // the dialog's template follows along
  }, [tape, doc && doc.tape]);

  // ---- images: made again in print size after changes of size or threshold, in all labels (the tape changes them all)
  const staleImages = d => d.segments.flatMap(s => s.items).filter(i => i.type === 'image' && i.orig && i._key !== D.imageKey(i));
  async function refreshImages() {
    const done = new Map(), key = i => i.id + '|' + D.imageKey(i);      // old documents may hold the same id twice
    for (const it of staleImages(docRef.current)) {
      const c = D.clone(it);
      try { await D.processImage(c); } catch { c._key = D.imageKey(c); }       // unreadable: do not try for ever
      done.set(key(it), c);
    }
    if (done.size) amendDoc(d => d.segments.forEach(s => s.items.forEach(o => {
      const c = done.get(key(o));                    // none when it was resized meanwhile: it is made once more
      if (c) Object.assign(o, { src: c.src, _key: c._key });
    })));
  }
  useEffect(() => {
    if (!doc || !staleImages(doc).length) return;
    const t = setTimeout(refreshImages, 120);
    return () => clearTimeout(t);
  }, [doc]);

  // ---- print check (server renders exactly as printed and reads the codes back)
  useEffect(() => {
    if (!doc) return;
    let alive = true;                               // a slow answer (many labels) must not replace a newer one
    const t = setTimeout(() => {
      postJSON('/api/check', { tape: doc.tape, segments: doc.segments.map(s => ({ svg: D.segmentSvg(s, doc.tape, { print: true }), items: D.checkItems(s) })) })
        .then(r => { if (alive) setChecks(r.segments); }).catch(() => {});
    }, 500);
    return () => { alive = false; clearTimeout(t); };
  }, [doc]);

  // ---- "Som utskrift" and the preview: the server's print images
  useEffect(() => {
    if ((!exact && !preview) || !doc) { setExactPngs([]); return; }
    let alive = true;
    const t = setTimeout(() => Promise.all(doc.segments.map(s => printPng(doc.tape, D.segmentSvg(s, doc.tape, { print: true })).catch(() => null)))
      .then(urls => { if (alive) setExactPngs(urls); }), 150);
    return () => { alive = false; clearTimeout(t); };
  }, [exact, preview, doc]);
  const exactPng = exactPngs[cur] || null;

  // findings of the current label per element: {id: {level, messages}}
  const findings = useMemo(() => {
    const per = {};
    for (const f of checks[cur] || []) {
      const p = per[f.id] || (per[f.id] = { level: 'ok', messages: [] });
      p.messages.push(f.message);
      if (f.level === 'error' || (f.level === 'warn' && p.level === 'ok')) p.level = f.level;
    }
    return per;
  }, [checks, cur]);
  const allFindings = checks.flatMap((c, i) => c.filter(f => f.level !== 'ok').map(f => ({ ...f, seg: i })));

  // ---- right-click menu: closes on a click elsewhere
  useEffect(() => {
    if (!ctx) return;
    const down = e => { if (!e.target.closest?.('.ctx')) setCtx(null); };
    window.addEventListener('pointerdown', down, true);
    return () => window.removeEventListener('pointerdown', down, true);
  }, [!!ctx]);

  // ---- keyboard: the listeners are registered once and call the newest handlers (set while rendering), so
  // keys pressed right after a click (before effects run) see the current state
  const keyRef = useRef(null), pasteRef = useRef(null);
  useEffect(() => {
    const k = e => keyRef.current?.(e), p = e => pasteRef.current?.(e);
    window.addEventListener('keydown', k); window.addEventListener('paste', p);
    return () => { window.removeEventListener('keydown', k); window.removeEventListener('paste', p); };
  }, []);
  // phone: the settings of the text while it is written, not those of the label
  useEffect(() => { if (phone && editing && !sel) setSel(editing); }, [phone, editing, sel]);
  const dialogOpen = !!(preview || bulk || fill || keysOpen || symbolFor || fontPicker || (phone && libOpen));
  const closeDialogs = () => { setPreview(false); setBulk(null); setFill(null); setKeysOpen(false); setSymbolFor(null); setFontPicker(null); setLibOpen(false); };
  {
    const onKey = e => {
      if (dialogOpen) {                             // the label behind it must not get the keys
        if (e.key === 'Escape') closeDialogs();
        if (preview && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); doPrint(null, true); }
        return;
      }
      const inField = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key === 'Enter') { e.preventDefault(); doPrint(); return; }
      if (inField) return;
      if (mod && (e.key === 'z' || e.key === 'Z')) { e.preventDefault(); step(e.shiftKey ? 1 : -1); return; }
      if (mod && e.key === 'y') { e.preventDefault(); step(1); return; }
      const segNow = doc?.segments[cur];
      // typing goes to: the selected text, the text being edited, or the empty text of a new label
      const item = segNow?.items.find(i => i.id === sel)
        || segNow?.items.find(i => i.id === editing)
        || (segNow && D.isEmpty(segNow) ? segNow.items.find(i => i.type === 'text') : null);
      if (mod && e.key === 'd' && item) { e.preventDefault(); duplicateItem(item); return; }
      if (!item) return;
      if ((e.key === 'Delete' || e.key === 'Backspace') && item.id === sel) { e.preventDefault(); removeItem(item.id); return; }
      if (e.key === 'Escape') { if (ctx) setCtx(null); else setSel(null); return; }
      const mv = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (mv && item.id === sel) { e.preventDefault(); const s = e.shiftKey ? 2 : 0.25; change(sg => { const o = sg.items.find(i => i.id === sel); o.x += mv[0] * s; o.y += mv[1] * s; }, 'nudge' + sel); return; }
      if (item.type === 'text' && (e.key === 'Enter' || e.key === 'F2')) { e.preventDefault(); setEditing(item.id); return; }
      if (item.type === 'text' && e.key.length === 1 && !mod && !e.altKey) {
        e.preventDefault();
        if (activeEditor && activeEditor.id === item.id) { activeEditor.insert(e.key); return; }   // already editing
        change(sg => { const o = sg.items.find(i => i.id === item.id); if (o) D.spliceText(o, o.text.length, o.text.length, e.key); }, 'text' + item.id);
        setSel(item.id); setEditing(item.id);
      }
    };
    const onPaste = e => {
      if (dialogOpen || /INPUT|TEXTAREA/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable) return;
      const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
      if (files.length) { e.preventDefault(); addImages(files); return; }
      if (pasteIcon(e.clipboardData?.getData('text/plain') || '')) e.preventDefault();
    };
    keyRef.current = onKey; pasteRef.current = onPaste;
  }

  const fillLabel = useMemo(() => (fill && doc ? templateLabel(fill) : null), [fill, doc?.tape]);
  if (!doc || !info) return html`<div class="loading">Merkelapp …</div><${Toasts} toasts=${toasts}/>`;

  const seg = doc.segments[cur] || doc.segments[0];
  const item = seg.items.find(i => i.id === sel);
  const col = colours(status?.connected ? status : null);
  const pieces = 1 + doc.cuts.filter(Boolean).length;
  const empty = doc.segments.every(D.isEmpty);
  const usedTape = empty ? 0 : doc.segments.reduce((a, s) => a + D.segLength(s), 0) * copies;
  const mismatch = status?.connected && status.tape && status.tape !== doc.tape;
  // why printing is not possible now ('' = it is): the printer itself, or this row on it
  const notReady = !online ? 'Ingen kontakt med serveren' : !status?.connected ? 'Skriveren er ikke tilkoblet' : !status.ok ? status.summary : '';
  const blocked = notReady ? notReady : mismatch ? `Skriveren har ${D.TAPES[status.tape]?.name} mm tape` : empty ? 'Etiketten er tom' : '';

  // ---- actions
  // add an element to the current label; icons and pictures without content open their picker first
  function addItem(type, props = {}) {
    if ((type === 'symbol' && !props.char) || (type === 'icon' && !props.ref)) { setSymbolFor('new'); return; }
    if (type === 'image' && !props.orig) { replaceFor.current = null; fileInput.current.click(); return; }
    let id;
    change(s => {
      if (type !== 'text' && type !== 'frame') s.items = s.items.filter(i => !(i.type === 'text' && !i.text.trim()));
      const it = D.newItem(type, doc.tape, s, props);
      if (type === 'image') { it.w = it.h * (props.ratio || 1); }
      id = it.id; s.items.push(it);
    });
    setSel(id);
    if (type === 'text') { openKeyboard(); setEditing(id); }
  }
  // pasted SVG code or an icon name (mdi:lock, lucide:lock): add it as an icon. Returns true when it was one.
  function pasteIcon(text) {
    const t = text.trim();
    const parsed = D.parseSvgIcon(t);
    if (parsed) { setEditing(null); addItem('icon', parsed); toast('SVG-koden er lagt inn som ikon.'); return true; }
    if (D.ICON_REF.test(t)) {
      setEditing(null);
      getJSON(`/api/icons?q=${encodeURIComponent(t)}&limit=1`).then(([i]) => {
        if (i && i.ref === t) addItem('icon', { ref: i.ref, nodes: i.nodes, stroke: i.stroke });
        else toast(`Fant ikke ikonet ${t}.`, 'error');
      }).catch(e => toast(e.message, 'error'));
      return true;
    }
    return false;
  }
  // pictures from the file dialog, the clipboard or a drop. SVG files become icons
  async function addImages(files) {
    for (const f of files) {
      if (!f.type.startsWith('image/')) continue;
      if (f.type === 'image/svg+xml' && !replaceFor.current && pasteIcon(await f.text())) continue;
      const rid = replaceFor.current; replaceFor.current = null;
      let pic;
      try { pic = await D.loadImageFile(f); } catch (e) { toast(`${f.name}: ${e.message}`, 'error', 6000); continue; }
      if (rid) change(s => { const o = s.items.find(i => i.id === rid); if (o) { Object.assign(o, pic); o.w = o.h * o.ratio; o._key = null; } });
      else addItem('image', pic);
    }
  }
  const formatText = (id, range, patch, key = null) => change(s => {
    const o = s.items.find(i => i.id === id);
    if (o && o.type === 'text') D.styleRange(o, range?.[0] ?? null, range?.[1] ?? null, patch);
  }, key);
  const setItem = (id, patch) => change(s => { const o = s.items.find(i => i.id === id); if (o) Object.assign(o, patch); });
  // text: alignment inside its box (and the box moves when it is smaller than the tape); others: placed on the tape
  const valign = (id, where) => change(s => {
    const o = s.items.find(i => i.id === id); if (!o) return;
    if (o.type === 'text') o.valign = where;
    D.placeV(o, doc.tape, where);
  });
  // automatic size: the whole text fills the tape (sizes set on parts of it are dropped)
  const autoSize = (id, on) => change(s => {
    const o = s.items.find(i => i.id === id); if (!o) return;
    o.autoSize = on;
    if (on && o.runs) { o.runs.forEach(r => delete r.size); D.normRuns(o); }
  });
  const openCtx = (id, x, y, range) => setCtx({ id, x, y, range });
  const closeCtx = (refocus = false) => { setCtx(null); if (refocus) activeEditor?.focus(); };

  function removeItem(id) { change(s => { s.items = s.items.filter(i => i.id !== id); }); setSel(null); setEditing(null); }
  function duplicateItem(it) {
    const c = D.clone(it); c.id = D.uid();
    change(s => { c.x = D.freeX(s); s.items.push(c); }); setSel(c.id);
  }
  function selectSeg(i) { goSeg(i); setSel(null); setEditing(null); }
  // a new label after the current one, empty unless given
  function addSegment(segment = null) {
    const d = changeDoc(dd => { dd.segments.splice(cur + 1, 0, segment || D.newSegment(dd.tape)); dd.cuts.splice(cur, 0, true); });
    goSeg(cur + 1); setSel(null);
    const t = d.segments[cur + 1].items.find(i => i.type === 'text' && !i.text);
    if (t) openKeyboard();
    setEditing(t ? t.id : null);
  }
  function openBulk() { setMenu(null); setEditing(null); setSel(null); setBulk(D.clone(docRef.current.segments[cur])); }
  function useBulk(segs) {                                  // the current label becomes many
    changeDoc(dd => { dd.segments.splice(cur, 1, ...segs); dd.cuts.splice(cur, 0, ...Array(segs.length - 1).fill(true)); });
    setBulk(null); setSel(null); setEditing(null);
    toast(`${segs.length} ${segs.length === 1 ? 'etikett' : 'etiketter'} er klare. Se over dem og skriv ut.`, 'ok');
  }
  // the right-click menu of a label in the row
  function segMenu(i, x, y) { setMenu({ i, x: Math.max(8, Math.min(x, innerWidth - 230)), y }); }
  function segAction(act, i) {
    setMenu(null);
    if (act === 'dup') { const d = changeDoc(dd => { const c = D.clone(dd.segments[i]); c.items.forEach(it => { it.id = D.uid(); }); dd.segments.splice(i + 1, 0, c); dd.cuts.splice(i, 0, true); }); goSeg(i + 1); }
    if (act === 'left' && i > 0) { changeDoc(dd => { [dd.segments[i - 1], dd.segments[i]] = [dd.segments[i], dd.segments[i - 1]]; }); goSeg(i - 1); }
    if (act === 'right' && i < doc.segments.length - 1) { changeDoc(dd => { [dd.segments[i + 1], dd.segments[i]] = [dd.segments[i], dd.segments[i + 1]]; }); goSeg(i + 1); }
    if (act === 'del') {
      if (doc.segments.length === 1) { newRow(); return; }
      changeDoc(dd => { dd.segments.splice(i, 1); dd.cuts.splice(Math.max(0, i - 1), 1); });
      goSeg(i < cur ? cur - 1 : Math.min(cur, doc.segments.length - 2));     // stay on the label you were on
    }
    setSel(null); setEditing(null);
  }
  function restart() {
    setMenu(null); setCtx(null);
    if (doc.segments.length === 1 && D.isEmpty(doc.segments[0])) return;
    newRow();
    toast('Startet på nytt. Angre henter tilbake det du hadde.');
  }
  function newRow() {
    const d = D.newDoc(doc.tape); setDoc(d); goSeg(0); setSel(null); openKeyboard();
    setEditing(d.segments[0].items[0].id);
  }
  // show a document from the history or a file, adapted to the tape. append: after the row, unless that is empty
  function openDoc(d2, append = false) {
    const d = D.clone(d2), now = docRef.current;
    append = append && !now.segments.every(D.isEmpty);
    // the ids are kept when it is opened as it is: printed again, it is the same entry in the history
    d.segments.forEach(s => s.items.forEach(it => { if (append || !it.id) it.id = D.uid(); }));
    if (d.tape !== now.tape) D.convertTape(d, now.tape);
    d.segments.forEach(s => D.layout(s, d.tape));
    if (append) {
      changeDoc(dd => { dd.segments.push(...d.segments); dd.cuts.push(true, ...d.cuts); });
      goSeg(now.segments.length);
    } else { setDoc(d); goSeg(0); }
    setSel(null); setEditing(null);
  }
  async function openHistory(e, append = false) {
    try { const full = await getJSON('/api/history/' + e.id); openDoc(full.doc, append); } catch (err) { toast(err.message, 'error'); }
  }
  // the label of a template, for the tape that is used now
  function templateLabel(t) {
    const s = D.clone(t.doc);
    if (s.tape !== doc.tape) D.convertTape(s, doc.tape);
    return s.segments[0];
  }
  function useTemplate(t) {
    const label = templateLabel(t);
    if (!B.fieldsOf(label).length) return insertTemplate(t, label);
    openKeyboard(); setEditing(null); setFill(t);
  }
  function insertTemplate(t, segIn) {
    setFill(null);
    segIn.items.forEach(it => { it.id = D.uid(); });
    if (D.isEmpty(seg)) { changeDoc(dd => { dd.segments[cur] = segIn; }); setSel(null); setEditing(null); }
    else addSegment(segIn);
    toast(`Mal: ${t.title}`);
  }
  async function saveTemplate() {
    setMenu(null);
    const title = prompt('Navn på malen:');
    if (!title) return;
    try {
      await postJSON('/api/templates', { title, doc: { tape: doc.tape, segments: [doc.segments[cur]], cuts: [] } });
      reloadLibrary(); setTab('templates'); toast('Mal lagret.', 'ok');
    } catch (e) { toast(e.message, 'error'); }
  }
  async function importLbx(files) {
    for (const f of files) {
      try {
        openDoc(await postFile('/api/import', f), true);
        toast(`Importert: ${f.name}`, 'ok');
      } catch (e) { toast(e.message, 'error', 6000); }
    }
  }
  async function exportPng() {
    setMenu(null);
    try {
      const d = await printable();
      const b = await postJSON('/api/render', { tape: d.tape, svg: D.segmentSvg(d.segments[curRef.current], d.tape, { print: true }) });
      const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'etikett.png'; a.click();
    } catch (e) { toast(e.message, 'error'); }
  }
  // delete something in the library
  async function remove(url) {
    try { await del(url); } catch (e) { toast(e.message, 'error'); }
    reloadLibrary();
  }

  // the row (or a document from the history) with its codes and pictures in place. Rejects when a code cannot be made:
  // it would be printed as a box with a "!"
  async function printable(saved = null) {
    if (!saved) await refreshImages();
    const err = await D.codesReady((saved || docRef.current).segments);
    if (err) throw new Error(err);
    return saved || docRef.current;                 // the newest: it was laid out again when the codes came
  }

  // print the row, or `saved` as it is. fromPreview: the user has seen the preview
  async function doPrint(saved = null, fromPreview = false) {
    const why = saved ? notReady : blocked;
    if (printBusy.current) return;
    if (why) { toast(why, 'error'); return; }
    if (!saved && previewFirst && !fromPreview) { setEditing(null); setPreview(true); return; }
    setPreview(false);
    const errs = saved ? [] : allFindings.filter(f => f.level === 'error');
    if (errs.length && !confirm(`Utskriftskontrollen fant problemer:\n\n${errs.map(f => '• ' + f.message).join('\n')}\n\nSkrive ut likevel?`)) return;
    printBusy.current = true;
    setPrinting(true); setPrintMsg(''); setEditing(null);
    try {
      const d = await printable(saved);
      const msg = await live.current.print({
        tape: d.tape, segments: d.segments.map(s => D.segmentSvg(s, d.tape, { print: true })), cuts: d.cuts,
        copies, chain, mirror, doc: d,
      }, m => setPrintMsg(m));
      toast(msg, 'ok'); reloadLibrary();
    } catch (e) { toast((e.unknown ? '' : 'Ikke skrevet ut: ') + e.message, 'error', 8000); }
    finally { printBusy.current = false; setPrinting(false); }
  }
  // "Skriv ut igjen" in the history
  async function reprint(e) {
    if (notReady) { toast(notReady, 'error'); return; }
    try {
      const full = await getJSON('/api/history/' + e.id);
      if (full.doc.tape !== status.tape) { toast(`Denne er laget for ${D.TAPES[full.doc.tape]?.name} mm tape. Åpne den for å tilpasse.`, 'error', 6000); return; }
      await doPrint(full.doc);
    } catch (err) { toast(err.message, 'error'); }
  }

  const tapeName = D.TAPES[doc.tape]?.name;
  const labels = phone ? pieces * copies : pieces;      // the number of copies is not in sight on a phone: count them too
  const lib = fn => e => { setLibOpen(false); fn(e); };
  // parts that have another place on a phone
  const tapeSelect = html`<label class="tape-select">Tape
          <select value=${tapeMode} onChange=${e => { const v = e.target.value === 'auto' ? 'auto' : Number(e.target.value); setTapeMode(v); LS.set('tapeMode', v); }}>
            <option value="auto">Auto${status?.tape ? ` (${D.TAPES[status.tape]?.name} mm)` : ''}</option>
            ${info.tapes.map(t => html`<option value=${t.key}>${t.name} mm</option>`)}
          </select></label>`;
  const viewButtons = html`
            <button class=${'tool' + (exact ? ' on' : '')} title="Vis nøyaktig slik skriveren skriver det (svart/hvitt, 180 dpi)" onClick=${() => setExact(!exact)}><${Icon} name="eye"/><span>Som utskrift</span></button>
            ${phone && html`<div class="spacer"></div>`}
            <button class="btn icon-only" title="Angre (Ctrl+Z)" disabled=${undo.current.i <= 0} onClick=${() => step(-1)}><${Icon} name="undo"/></button>
            <button class="btn icon-only" title="Gjør om (Ctrl+Shift+Z)" disabled=${undo.current.i >= undo.current.stack.length - 1} onClick=${() => step(1)}><${Icon} name="redo"/></button>`;
  const setCount = v => setCopies(Math.min(200, Math.max(1, Math.round(Number(v)) || 1)));
  const count = html`<input type="number" min="1" max="200" value=${copies} onInput=${e => setCount(e.target.value)}/>`;
  const printOptions = html`
            ${phone ? html`<div class="field count"><span>Antall</span>
                <button class="btn icon-only" title="Færre" onClick=${() => setCount(copies - 1)}>−</button>${count}<button class="btn icon-only" title="Flere" onClick=${() => setCount(copies + 1)}>+</button></div>`
              : html`<label class="field" title="Hvor mange ganger hele rekken skrives ut">Antall ${count}</label>`}
            <label class="check" title="Ikke mat ut og klipp etter siste etikett. Sparer tape når du skriver ut flere ganger på rad: den siste klippes ved neste utskrift."><input type="checkbox" checked=${chain} onChange=${e => setChain(e.target.checked)}/> Ikke klipp siste</label>
            <label class="check" title="Vis nøyaktig hva som skrives ut før det sendes til skriveren"><input type="checkbox" checked=${previewFirst} onChange=${e => { setPreviewFirst(e.target.checked); LS.set('previewFirst', e.target.checked); }}/> Forhåndsvis</label>
            <label class="check" title="Speilvendt utskrift, for klar tape som skal leses fra baksiden"><input type="checkbox" checked=${mirror} onChange=${e => setMirror(e.target.checked)}/> Speilvend</label>`;
  const level = allFindings.some(f => f.level === 'error') ? 'error' : allFindings.length ? 'warn' : 'ok';
  const stColour = status?.connected && status.tape_colour ? `${COLOUR_NO[status.tape_colour] || status.tape_colour} tape, ${COLOUR_NO[status.text_colour] || status.text_colour} skrift` : '';
  return html`
    <div class=${'app' + (low ? ' low' : '')} onClick=${() => menu && setMenu(null)}>
      <header class="top">
        <div class="brand"><span class="logo"></span>Merkelapp</div>
        <div class=${'printer' + (status?.connected ? (status.ok ? ' ok' : ' bad') : '')} title=${status?.summary}
             onClick=${() => live.current.askStatus()}>
          <span class="dot"></span>
          ${status?.connected ? html`
            <span>${status.model}</span>
            ${status.ok ? html`<span class="tape-chip" style=${{ background: colours(status).clear ? 'repeating-linear-gradient(45deg,#e9edf1 0 4px,#fff 4px 8px)' : colours(status).bg, color: colours(status).ink }}
                                 title=${stColour}>${D.TAPES[status.tape]?.name} mm</span>
                          <span class="muted">${stColour}</span>` : html`<span class="warn-text">${status.summary}</span>`}`
          : html`<span class="muted">${online ? status?.summary : 'Ingen kontakt med serveren …'}</span>`}
        </div>
        <div class="tape-use" title="Så mye tape hele raden bruker, medregnet antall kopier. Skriveren mater i tillegg fram litt tape før den første etiketten.">Tapeforbruk <b>${fmtTape(usedTape)}</b></div>
        <div class="spacer"></div>
        ${phone ? html`<button class="btn icon-only" title="Historikk og maler" onClick=${() => { setEditing(null); setLibOpen(true); }}><${Icon} name="clock"/></button>` : tapeSelect}
        <div class="menu-wrap">
          <button class="btn icon-only" title="Meny" onClick=${e => { e.stopPropagation(); setMenu(menu === 'main' ? null : 'main'); }}><${Icon} name="menu"/></button>
          ${menu === 'main' && html`<div class="menu right">
            ${phone && html`<div class="menu-tape" onClick=${e => e.stopPropagation()}>${tapeSelect}</div>`}
            <button onClick=${restart}>Start på nytt</button>
            <button onClick=${openBulk}>Flere etiketter …</button>
            <button onClick=${() => { setMenu(null); lbxInput.current.click(); }}>Åpne P-touch-fil (.lbx) …</button>
            <button onClick=${() => { setMenu(null); setEditing(null); setPreview(true); }}>Forhåndsvisning …</button>
            <button onClick=${exportPng}>Last ned som bilde (PNG)</button>
            <button onClick=${saveTemplate}>Lagre som mal …</button>
            <button onClick=${() => { setMenu(null); setEditing(null); setKeysOpen(true); }}>Claude og kommandolinje …</button>
          </div>`}
        </div>
      </header>

      ${phone && menu && html`<div class="shade"></div>`}
      <div class="body">
        <${Library} open=${phone && libOpen} onClose=${() => setLibOpen(false)}
          tab=${tab} setTab=${setTab} history=${history} templates=${templates} search=${search} setSearch=${setSearch}
          tape=${doc.tape} rev=${rev} colours=${col} onOpen=${lib(e => openHistory(e))} onAppend=${lib(e => openHistory(e, true))} onReprint=${lib(reprint)}
          onDelete=${e => remove('/api/history/' + e.id)} onTemplate=${lib(useTemplate)}
          onDeleteTemplate=${t => { if (confirm(`Slette malen «${t.title}»?`)) remove('/api/templates/' + t.id); }}/>

        <main class="work">
          <${Row} phone=${phone} doc=${doc} cur=${cur} colours=${col} exact=${exact ? exactPngs : null} onSelect=${selectSeg} onAdd=${() => addSegment()} onBulk=${openBulk} onMenu=${segMenu} onRestart=${restart}
            onCut=${i => changeDoc(d => { d.cuts[i] = !d.cuts[i]; })}/>
          ${menu && typeof menu === 'object' && html`<div class="menu" style=${{ left: menu.x + 'px', top: menu.y + 'px', position: 'fixed' }}>
            <button onClick=${() => segAction('dup', menu.i)}>Dupliser</button>
            <button disabled=${menu.i === 0} onClick=${() => segAction('left', menu.i)}>Flytt til venstre</button>
            <button disabled=${menu.i === doc.segments.length - 1} onClick=${() => segAction('right', menu.i)}>Flytt til høyre</button>
            <button class="danger" onClick=${() => segAction('del', menu.i)}>Fjern etiketten</button></div>`}

          <div class="toolbar">
            ${['text', 'qr', 'barcode', 'image', 'icon', 'frame'].map(k => html`
              <button class="tool" onClick=${() => addItem(k)}><${Icon} name=${k}/>${TYPE_NAMES[k]}</button>`)}
            ${!phone && html`<div class="spacer"></div>${viewButtons}`}
          </div>

          <${Canvas} phone=${phone} seg=${seg}
            note=${phone && (doc.segments.length > 1 || copies > 1) ? ` · ${fmtTape(usedTape)} til sammen` : ''}
            tape=${doc.tape} sel=${sel} editing=${editing} colours=${col} findings=${findings}
            exactPng=${exact ? exactPng : null} onSelect=${setSel} onChange=${change} onEdit=${setEditing}
            onMenu=${openCtx} onFormat=${(id, range, patch) => formatText(id, range, patch)} onUndo=${step} onPasteIcon=${pasteIcon}
            onDropFiles=${files => { const f = [...files]; replaceFor.current = null; addImages(f.filter(x => x.type.startsWith('image/'))); importLbx(f.filter(x => /\.lbx$/i.test(x.name))); }}>
            ${phone && html`<div class="view-tools" onPointerDown=${e => e.stopPropagation()}>${viewButtons}</div>`}
          <//>

          <${Inspector} key=${item?.type} phone=${phone} onDuplicate=${() => duplicateItem(item)} item=${item} seg=${seg} fonts=${fonts} onChange=${change} findings=${findings}
            onDelete=${() => removeItem(sel)} onArrange=${() => change(s => D.arrange(s, doc.tape))}
            onSymbol=${() => setSymbolFor(sel)} onReplaceImage=${() => { replaceFor.current = sel; fileInput.current.click(); }}
            onSegLength=${v => change(s => { s.length = v == null ? null : Math.min(1000, Math.max(5, v)); })} onValign=${k => valign(sel, k)}
            onMoreFonts=${() => setFontPicker({ id: sel, range: null })} onAuto=${on => autoSize(sel, on)}/>

          <footer class="bottom">
            <div class="check-wrap">
              <button class=${'checksum ' + level} disabled=${!allFindings.length}
                   onClick=${e => { e.stopPropagation(); setMenu(menu === 'checks' ? null : 'checks'); }}
                   title="Utskriftskontrollen ser på utskriftsbildet: om kodene kan leses, om noe er utenfor tapen, om teksten er for liten">
                <${Icon} name=${{ error: 'x', warn: 'warn', ok: 'check' }[level]}/>
                ${phone ? allFindings.length || 'Klar' : allFindings.length ? `${allFindings.length} ting å se på før utskrift` : 'Klar til utskrift'}
              </button>
              ${menu === 'checks' && allFindings.length > 0 && html`<div class="menu checks-list">
                ${allFindings.map(f => html`<button class=${f.level} onClick=${() => { setMenu(null); goSeg(f.seg); setSel(f.id); setEditing(null); }}>
                  <${Icon} name=${f.level === 'error' ? 'x' : 'warn'}/>
                  <span>${doc.segments.length > 1 ? html`<b>Etikett ${f.seg + 1}: </b>` : ''}${f.message}</span></button>`)}
              </div>`}
            </div>
            ${phone ? html`<div class="check-wrap">
              <button class=${'btn icon-only' + (copies > 1 || chain || mirror || previewFirst ? ' on' : '')} title="Valg for utskriften"
                      onClick=${e => { e.stopPropagation(); setMenu(menu === 'print' ? null : 'print'); }}><${Icon} name="sliders"/></button>
              ${menu === 'print' && html`<div class="menu print-options" onClick=${e => e.stopPropagation()}>${printOptions}</div>`}
            </div>` : html`<div class="spacer"></div>${printOptions}`}
            <button class="btn primary" disabled=${printing || !!blocked} title=${blocked || 'Skriv ut (Ctrl+Enter)'} onClick=${() => doPrint()}>
              <${Icon} name="print"/>${printing ? (printMsg || 'Skriver ut …') : labels > 1 ? `Skriv ut ${labels} etiketter` : 'Skriv ut'}
            </button>
          </footer>
          ${mismatch && html`<div class="notice">Skriveren har ${D.TAPES[status.tape]?.name} mm tape, etiketten er ${tapeName} mm.
            <button class="btn ghost" onClick=${() => { setTapeMode('auto'); LS.set('tapeMode', 'auto'); }}>Tilpass til ${D.TAPES[status.tape]?.name} mm</button></div>`}
        </main>
      </div>

      <input class="kb-hold" tabindex="-1" aria-hidden="true"/>
      <input type="file" ref=${fileInput} accept="image/*" hidden onChange=${e => { addImages([...e.target.files]); e.target.value = ''; }}/>
      <input type="file" ref=${lbxInput} accept=".lbx" hidden multiple onChange=${e => { importLbx([...e.target.files]); e.target.value = ''; }}/>
      ${symbolFor && html`<${SymbolPicker} onClose=${() => setSymbolFor(null)} onPick=${p => {
        const props = p.type === 'icon' ? { ref: p.ref, nodes: p.nodes, stroke: p.stroke } : { char: p.char };
        if (symbolFor === 'new') addItem(p.type, props);
        else change(s => {                    // replace: keep the place and size, switch between emoji and icon
          const o = s.items.find(i => i.id === symbolFor); if (!o) return;
          if (o.type !== p.type) { delete o.char; delete o.ref; delete o.nodes; o.type = p.type; if (p.type === 'icon') o.weight = 2; }
          Object.assign(o, props);
        });
        setSymbolFor(null);
      }}/>`}
      ${bulk && html`<${BulkDialog} template=${bulk} tape=${doc.tape} colours=${col} rev=${rev} onUse=${useBulk} onClose=${() => setBulk(null)}
        otherLength=${doc.segments.reduce((a, s, i) => a + (i === cur ? 0 : D.segLength(s)), 0)}/>`}
      ${fill && html`<${FillDialog} key=${fill.id + doc.tape} title=${fill.title} template=${fillLabel} tape=${doc.tape} colours=${col} rev=${rev}
        onUse=${s => insertTemplate(fill, s)} onEdit=${() => insertTemplate(fill, templateLabel(fill))} onClose=${() => setFill(null)}/>`}
      ${keysOpen && html`<${KeysDialog} toast=${toast} onClose=${() => setKeysOpen(false)}/>`}
      ${preview && html`<${PrintPreview} doc=${doc} urls=${exactPngs} colours=${col} copies=${copies} mirror=${mirror} chain=${chain}
        findings=${allFindings} printing=${printing} onClose=${() => setPreview(false)} onPrint=${() => doPrint(null, true)}/>`}
      ${ctx && seg.items.some(i => i.id === ctx.id) && html`<${ContextMenu} key=${ctx.id + ctx.x + ',' + ctx.y} ctx=${ctx}
        item=${seg.items.find(i => i.id === ctx.id)} fonts=${fonts} onClose=${closeCtx}
        onFormat=${patch => formatText(ctx.id, ctx.range, patch, 'fmt' + ctx.id + Object.keys(patch).join())}
        onSet=${patch => setItem(ctx.id, patch)} onValign=${k => valign(ctx.id, k)} onAuto=${on => autoSize(ctx.id, on)}
        onDuplicate=${() => duplicateItem(seg.items.find(i => i.id === ctx.id))} onDelete=${() => removeItem(ctx.id)}
        onMoreFonts=${() => { setFontPicker({ id: ctx.id, range: ctx.range }); setCtx(null); }}/>`}
      ${fontPicker && html`<${FontPicker} toast=${toast} onChanged=${reloadFonts}
        current=${seg.items.find(i => i.id === fontPicker.id)?.font}
        sample=${(seg.items.find(i => i.id === fontPicker.id)?.text || '').split('\n')[0]}
        onClose=${() => setFontPicker(null)}
        onUse=${f => { if (fontPicker.id) formatText(fontPicker.id, fontPicker.range, { font: f }); setFontPicker(null); }}/>`}
      <${Toasts} toasts=${toasts}/>
    </div>`;
}

render(html`<${App}/>`, document.getElementById('app'));
