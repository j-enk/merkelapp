import { html, render, useState, useEffect, useRef, useMemo, useCallback } from '../vendor/preact-htm.js';
import * as D from './doc.js';
import { getJSON, postJSON, del, Live } from './api.js';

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
const colours = st => {
  const bg = TAPE_CSS[st?.tape_colour] || '#ffffff', ink = INK_CSS[st?.text_colour] || '#111111';
  return { bg: bg === 'clear' ? '#eef1f4' : bg, ink, clear: bg === 'clear' };
};

const LS = {
  get(k, d) { try { const v = localStorage.getItem('merkelapp.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('merkelapp.' + k, JSON.stringify(v)); } catch { /* private mode */ } },
};

const TYPE_NAMES = { text: 'Tekst', symbol: 'Symbol', qr: 'QR-kode', barcode: 'Strekkode', image: 'Bilde', frame: 'Ramme' };
const fmtTime = t => new Date(t * 1000).toLocaleString('nb-NO', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

// ---------------------------------------------------------------- small pieces

function Svg({ svg, cls, style }) {
  return html`<div class=${cls} style=${style} dangerouslySetInnerHTML=${{ __html: svg }}></div>`;
}

function Icon({ name }) {
  const P = {
    text: 'M5 6h14M12 6v13M9 19h6', qr: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2zM14 18h2', barcode: 'M4 5v14M7 5v14M9 5v14M12 5v14M15 5v14M17 5v14M20 5v14',
    image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01', symbol: 'M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.3l6-.7z',
    frame: 'M4 6h16v12H4z', undo: 'M9 14L4 9l5-5M4 9h11a5 5 0 010 10h-3', redo: 'M15 14l5-5-5-5M20 9H9a5 5 0 000 10h3',
    plus: 'M12 5v14M5 12h14', trash: 'M5 7h14M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3', print: 'M7 9V3h10v6M7 17H4v-7h16v7h-3M7 14h10v7H7z',
    menu: 'M4 7h16M4 12h16M4 17h16', search: 'M11 18a7 7 0 110-14 7 7 0 010 14zM20 20l-4-4', scissors: 'M6 9a3 3 0 100-6 3 3 0 000 6zM6 21a3 3 0 100-6 3 3 0 000 6zM20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12',
    link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1', eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z',
    check: 'M5 12l5 5L20 7', warn: 'M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z', x: 'M6 6l12 12M18 6L6 18',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1', left: 'M15 18l-6-6 6-6', right: 'M9 18l6-6-6-6', bolt: 'M13 2L4 14h7l-1 8 9-12h-7z',
  }[name] || '';
  return html`<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d=${P}/></svg>`;
}

function Toasts({ toasts }) {
  return html`<div class="toasts">${toasts.map(t => html`<div class=${'toast ' + (t.kind || '')} key=${t.id}>${t.text}</div>`)}</div>`;
}

// ---------------------------------------------------------------- canvas

const HANDLES = ['tl', 't', 'tr', 'r', 'br', 'b', 'bl', 'l'];

function Canvas({ seg, tape, sel, editing, colours: col, findings, exactPng, onSelect, onChange, onEdit, onDropFiles }) {
  const stage = useRef(null), ta = useRef(null);
  const [box, setBox] = useState({ w: 800, h: 300 });
  const t = D.TAPES[tape], L = D.segLength(seg), W = t.width;
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setBox({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(stage.current);
    return () => ro.disconnect();
  }, []);
  const z = Math.max(2, Math.min((box.w - 64) / Math.max(L, 30), (box.h - 56) / W, 28));
  const svg = useMemo(() => D.segmentSvg(seg, tape, { bg: col.bg, ink: col.ink, hide: editing }), [seg, tape, col.bg, col.ink, editing, D.segLength(seg)]);
  const editItem = seg.items.find(i => i.id === editing);

  useEffect(() => { if (editItem && ta.current && document.activeElement !== ta.current) { ta.current.focus(); const v = ta.current.value.length; ta.current.setSelectionRange(v, v); } }, [editing]);

  const toMm = ev => { const r = stage.current.querySelector('.paper').getBoundingClientRect(); return [(ev.clientX - r.left) / z, (ev.clientY - r.top) / z]; };

  const startDrag = (ev, it, handle) => {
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
    const up = () => {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up);
      if (!moved && !handle && wasSelected && it.type === 'text') onEdit(it.id);
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
  };

  const lh = editItem ? editItem.size * D.PT * D.LINE : 0;
  const nLines = editItem ? D.lines(editItem.text).length : 0;
  return html`
    <div class="stage" ref=${stage} onPointerDown=${() => { onEdit(null); onSelect(null); }}
         onDragOver=${e => e.preventDefault()} onDrop=${e => { e.preventDefault(); onDropFiles(e.dataTransfer.files); }}>
      <div class=${'paper' + (col.clear ? ' clear' : '')} style=${{ width: L * z + 'px', height: W * z + 'px' }}>
        ${exactPng ? html`<img class="art exact" src=${exactPng}/>` : html`<${Svg} cls="art" svg=${svg}/>`}
        <div class="band" style=${{ top: t.margin * z + 'px', height: t.printable * z + 'px' }}></div>
        <svg class="overlay" viewBox=${`0 0 ${L} ${W}`} preserveAspectRatio="none">
          ${seg.items.map(it => html`
            <rect key=${it.id} class=${'hit ' + it.type + (it.id === sel ? ' sel' : '')} x=${it.x} y=${it.y} width=${it.w} height=${it.h}
              onPointerDown=${e => startDrag(e, it, null)}
              onDblClick=${e => { e.stopPropagation(); if (it.type === 'text') onEdit(it.id); }}/>`)}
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
        ${editItem && html`
          <textarea ref=${ta} key=${'ta' + editing} class="inline" spellcheck="false" defaultValue=${editItem.text}
            style=${{ left: editItem.x * z + 'px', top: (editItem.y + editItem.h / 2 - nLines * lh / 2) * z + 'px',
                      width: (Math.max(editItem.w, 3) + 3) * z + 'px', height: nLines * lh * z + 4 + 'px',
                      fontFamily: `"${editItem.font}"`, fontSize: editItem.size * D.PT * z + 'px', lineHeight: lh * z + 'px',
                      fontWeight: editItem.bold ? 700 : 400, fontStyle: editItem.italic ? 'italic' : 'normal',
                      textDecoration: editItem.underline ? 'underline' : 'none', textAlign: editItem.align, color: col.ink }}
            onPointerDown=${e => e.stopPropagation()}
            onInput=${e => { const v = e.target.value; onChange(s => { const o = s.items.find(i => i.id === editing); if (o) o.text = v; }, 'text' + editing); }}
            onKeyDown=${e => { if (e.key === 'Escape') { e.preventDefault(); onEdit(null); } e.stopPropagation(); }}
            onBlur=${() => onEdit(null)}/>`}
      </div>
      <div class="ruler-note">${D.TAPES[tape].name} mm tape · ${L.toFixed(0)} mm lang</div>
    </div>`;
}

function handlesFor(it) {
  if (it.type === 'barcode') return ['t', 'b', 'l', 'r'];
  if (it.type === 'qr' || it.type === 'symbol') return ['tl', 'tr', 'br', 'bl'];
  if (it.type === 'text') return ['tl', 'tr', 'br', 'bl'];
  return HANDLES;
}
function handlePos(it, h) {
  const x = h.includes('l') ? it.x : h.includes('r') ? it.x + it.w : it.x + it.w / 2;
  const y = h.includes('t') ? it.y : h.includes('b') ? it.y + it.h : it.y + it.h / 2;
  return [x, y];
}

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
    o.h = orig.h * k; o.y = h.includes('t') ? orig.y + orig.h - o.h : orig.y;
    if (h.includes('l')) o.x = orig.x + orig.w - orig.w * k;
  } else if (o.type === 'qr' || o.type === 'symbol') {
    const s = Math.max(2, corner ? Math.max(w, hh) : hh);
    o.h = s; o.w = s; o.y = h.includes('t') ? orig.y + orig.h - s : orig.y; o.x = h.includes('l') ? orig.x + orig.w - s : orig.x;
  } else if (o.type === 'barcode') {
    if (h === 't' || h === 'b') { o.y = y; o.h = hh; }
    else { const m = Math.max(1, Math.round(orig.module * w / orig.w)); o.module = m; if (h === 'l') o.x = orig.x + orig.w - orig.w * m / orig.module; }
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

function Inspector({ item, seg, fonts, onChange, onDelete, onArrange, onSymbol, onReplaceImage, onSegLength, findings }) {
  if (!item) return html`
    <div class="inspector">
      <label class="field">Lengde
        <span class="seg-len">
          <button class=${'chip' + (seg.length ? '' : ' on')} onClick=${() => onSegLength(null)}>Auto</button>
          <input type="number" min="5" max="1000" step="1" placeholder="mm" value=${seg.length ? Math.round(seg.length) : ''}
                 onChange=${e => onSegLength(e.target.value ? Number(e.target.value) : null)}/> mm
        </span></label>
      <button class="btn ghost" onClick=${onArrange}>Ordne pent</button>
      <span class="hint">Klikk et element for å endre det. Klikk en valgt tekst for å skrive, dra for å flytte.</span>
    </div>`;
  const set = (fn, key) => onChange(s => { const o = s.items.find(i => i.id === item.id); if (o) fn(o); }, key);
  const msgs = findings?.[item.id]?.messages || [];
  let body;
  if (item.type === 'text') body = html`
    <input class="grow" list="fontlist" value=${item.font} title="Font"
           onChange=${e => set(o => { o.font = e.target.value || 'Liberation Sans'; })}/>
    <datalist id="fontlist">${fonts.map(f => html`<option value=${f}/>`)}</datalist>
    <span class="size">
      <button class=${'chip' + (item.autoSize ? ' on' : '')} title="Fyll tapen" onClick=${() => set(o => { o.autoSize = !o.autoSize; })}>Auto</button>
      <input type="number" min="3" max="200" step="0.5" value=${item.size} title="Skriftstørrelse (pt)"
             onInput=${e => set(o => { o.size = Number(e.target.value) || o.size; o.autoSize = false; }, 'size' + item.id)}/> pt
    </span>
    <span class="seg">
      ${[['bold', 'F', 'Fet'], ['italic', 'K', 'Kursiv'], ['underline', 'U', 'Understreket']].map(([k, l, tip]) => html`
        <button class=${'tog ' + k + (item[k] ? ' on' : '')} title=${tip} onClick=${() => set(o => { o[k] = !o[k]; })}>${l}</button>`)}
    </span>
    <span class="seg">
      ${[['left', '⇤', 'Venstre'], ['center', '↔', 'Midtstilt'], ['right', '⇥', 'Høyre']].map(([k, l, tip]) => html`
        <button class=${'tog' + (item.align === k ? ' on' : '')} title=${tip} onClick=${() => set(o => { o.align = k; })}>${l}</button>`)}
    </span>`;
  else if (item.type === 'qr' || item.type === 'barcode') body = html`
    <input class="grow mono" value=${item.data} placeholder=${item.type === 'qr' ? 'Lenke eller tekst' : 'Data (Code 128)'}
           onInput=${e => set(o => { o.data = e.target.value; }, 'data' + item.id)}/>
    ${item.type === 'barcode' && html`<label class="check"><input type="checkbox" checked=${item.showText}
         onChange=${e => set(o => { o.showText = e.target.checked; })}/> Vis tekst</label>`}`;
  else if (item.type === 'image') body = html`
    <label class="field">Terskel <input type="range" min="10" max="245" value=${item.threshold}
           onInput=${e => set(o => { o.threshold = Number(e.target.value); }, 'thr' + item.id)}/></label>
    <label class="check"><input type="checkbox" checked=${item.dither} onChange=${e => set(o => { o.dither = e.target.checked; })}/> Raster (foto)</label>
    <button class="btn ghost" onClick=${onReplaceImage}>Bytt bilde …</button>`;
  else if (item.type === 'symbol') body = html`
    <span class="big-symbol">${item.char}</span><button class="btn ghost" onClick=${onSymbol}>Velg symbol …</button>`;
  else if (item.type === 'frame') body = html`
    <label class="field">Strek <input type="number" min="0.1" max="3" step="0.1" value=${item.stroke}
           onInput=${e => set(o => { o.stroke = Number(e.target.value) || 0.4; }, 'stroke' + item.id)}/> mm</label>
    <label class="field">Hjørner <input type="number" min="0" max="10" step="0.5" value=${item.radius}
           onInput=${e => set(o => { o.radius = Number(e.target.value) || 0; }, 'rad' + item.id)}/> mm</label>
    <label class="check"><input type="checkbox" checked=${item.autoFit} onChange=${e => set(o => { o.autoFit = e.target.checked; })}/> Rundt alt</label>`;
  return html`
    <div class="inspector">
      <span class="kind">${TYPE_NAMES[item.type]}</span>
      ${body}
      <button class="btn icon-only danger" title="Fjern (Delete)" onClick=${onDelete}><${Icon} name="trash"/></button>
      ${msgs.length > 0 && html`<div class=${'msgs ' + findings[item.id].level}>${msgs.map(m => html`<div>${m}</div>`)}</div>`}
    </div>`;
}

// ---------------------------------------------------------------- row of labels

function Row({ doc, cur, colours: col, onSelect, onCut, onAdd, onMenu }) {
  return html`
    <div class="row">
      <div class="row-scroll">
        ${doc.segments.map((s, i) => html`
          ${i > 0 && html`<button class=${'cut' + (doc.cuts[i - 1] ? ' on' : '')} key=${'c' + i}
               title=${doc.cuts[i - 1] ? 'Klippes her – klikk for å la dem henge sammen' : 'Henger sammen – klikk for å klippe her'}
               onClick=${() => onCut(i - 1)}><${Icon} name=${doc.cuts[i - 1] ? 'scissors' : 'link'}/></button>`}
          <button class=${'thumb' + (i === cur ? ' cur' : '')} key=${'s' + i} title=${`Etikett ${i + 1} – høyreklikk for flere valg`}
                  onClick=${() => onSelect(i)} onContextMenu=${e => { e.preventDefault(); onMenu(i, e.clientX, e.clientY); }}>
            <${Svg} cls="thumb-svg" svg=${D.segmentSvg(s, doc.tape, { bg: col.bg, ink: col.ink })}
                    style=${{ width: (D.segLength(s) / D.TAPES[doc.tape].width) * 40 + 'px' }}/>
          </button>`)}
        <button class="add-seg" onClick=${onAdd} title="Ny etikett i rekken"><${Icon} name="plus"/> Etikett</button>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- library (history, templates)

function Library({ tab, setTab, history, templates, search, setSearch, tape, colours: col, onOpen, onAppend, onReprint, onDelete, onTemplate, onDeleteTemplate }) {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const tpl = templates.filter(t => words.every(w => t.title.toLowerCase().includes(w)));
  return html`
    <aside class="library">
      <div class="tabs">
        <button class=${tab === 'history' ? 'on' : ''} onClick=${() => setTab('history')}>Tidligere</button>
        <button class=${tab === 'templates' ? 'on' : ''} onClick=${() => setTab('templates')}>Maler</button>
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
            <${Svg} cls="tpl-svg" svg=${D.segmentSvg(t.doc.segments[0], t.doc.tape, { bg: col.bg, ink: col.ink })}/>
            <div class="meta"><b>${t.title}</b><small>${D.TAPES[t.tape]?.name || t.tape} mm${t.builtin ? '' : ' · egen'}</small></div>
            ${!t.builtin && html`<div class="acts"><button title="Slett mal" onClick=${ev => { ev.stopPropagation(); onDeleteTemplate(t); }}><${Icon} name="trash"/></button></div>`}
          </div>`)}
      </div>
    </aside>`;
}

// ---------------------------------------------------------------- symbol picker

function SymbolPicker({ onPick, onClose }) {
  const [q, setQ] = useState(''), [list, setList] = useState([]);
  useEffect(() => { const t = setTimeout(() => getJSON('/api/symbols?q=' + encodeURIComponent(q)).then(setList).catch(() => {}), 150); return () => clearTimeout(t); }, [q]);
  return html`
    <div class="modal-bg" onPointerDown=${onClose}>
      <div class="modal" onPointerDown=${e => e.stopPropagation()}>
        <div class="modal-head"><b>Velg symbol</b><button class="btn icon-only" onClick=${onClose}><${Icon} name="x"/></button></div>
        <label class="search"><${Icon} name="search"/><input autofocus placeholder="Søk (engelsk): plug, wifi, arrow, heart …" value=${q} onInput=${e => setQ(e.target.value)}/></label>
        <div class="symbols">${list.map(s => html`<button title=${s.name} onClick=${() => onPick(s.char)}>${s.char}</button>`)}</div>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- app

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
  const [exactPng, setExactPng] = useState(null);
  const [menu, setMenu] = useState(null);
  const [symbolFor, setSymbolFor] = useState(null);     // 'new' | item id
  const [, bump] = useState(0);
  const undo = useRef({ stack: [], i: -1, key: null, at: 0 });
  const docRef = useRef(null);          // always the newest document (event handlers must not see old ones)
  const curRef = useRef(0);
  curRef.current = cur;
  const goSeg = i => { curRef.current = i; setCur(i); };
  const live = useRef(null);
  const fileInput = useRef(null), lbxInput = useRef(null);
  const replaceFor = useRef(null);

  const toast = useCallback((text, kind = '', ms = 3500) => {
    const id = Math.random();
    setToasts(t => [...t, { id, text, kind }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), ms);
  }, []);

  // ---- start
  useEffect(() => {
    D.setFontListener(() => bump(v => v + 1));
    D.setCodeListener(() => { if (docRef.current) { docRef.current = relayout(docRef.current); setDocState(docRef.current); } bump(v => v + 1); });
    getJSON('/api/info').then(i => {
      D.setTapes(i.tapes); setInfo(i); setStatus(i.status);
      const saved = LS.get('draft', null);
      const tape = saved?.tape && D.TAPES[saved.tape] ? saved.tape : (i.status?.tape || LS.get('lastTape', 12));
      const d = saved && D.TAPES[saved.tape] ? saved : D.newDoc(tape);
      setDoc(d, null, true);
      setEditing(d.segments[0].items.find(x => x.type === 'text' && !x.text)?.id || null);
    }).catch(e => toast('Får ikke kontakt med serveren: ' + e.message, 'error', 8000));
    getJSON('/api/fonts').then(setFonts).catch(() => {});
    reloadLibrary();
    live.current = new Live(m => {
      if (m.type === 'status') setStatus(m.status);
    }, setOnline);
  }, []);

  const reloadLibrary = () => {
    getJSON('/api/history?search=' + encodeURIComponent(search)).then(setHistory).catch(() => {});
    getJSON('/api/templates').then(setTemplates).catch(() => {});
  };
  useEffect(() => { const t = setTimeout(() => getJSON('/api/history?search=' + encodeURIComponent(search)).then(setHistory).catch(() => {}), 200); return () => clearTimeout(t); }, [search]);

  // ---- document + undo
  const relayout = d => { const c = D.clone(d); c.segments.forEach(s => D.layout(s, c.tape)); return c; };
  function setDoc(d, key = null, reset = false) {
    const u = undo.current, json = JSON.stringify(d), now = Date.now();
    if (reset) { u.stack = [json]; u.i = 0; }
    else if (key && key === u.key && now - u.at < 1500 && u.i > 0) u.stack[u.i] = json;
    else if (json !== u.stack[u.i]) { u.stack = u.stack.slice(0, u.i + 1); u.stack.push(json); if (u.stack.length > 200) u.stack.shift(); u.i = u.stack.length - 1; }
    u.key = key; u.at = now;
    docRef.current = d;
    setDocState(d);
    LS.set('draft', d);
  }
  const step = dir => {
    const u = undo.current, j = u.i + dir;
    if (j < 0 || j >= u.stack.length) return;
    u.i = j; u.key = null;
    const d = JSON.parse(u.stack[j]);
    docRef.current = d; setDocState(d); LS.set('draft', d);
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
  const changeDoc = (fn, key = null) => {
    const d = D.clone(docRef.current); fn(d); d.segments.forEach(s => D.layout(s, d.tape)); setDoc(d, key); return d;
  };

  // ---- tape: follow the printer unless chosen
  const tape = tapeMode === 'auto' ? (status?.connected && status.tape && D.TAPES[status.tape] ? status.tape : doc?.tape) : tapeMode;
  useEffect(() => {
    if (doc && tape && tape !== doc.tape) { changeDoc(d => D.convertTape(d, tape)); LS.set('lastTape', tape); }
  }, [tape, doc && doc.tape]);

  // ---- images: re-threshold after size/threshold changes
  useEffect(() => {
    if (!doc) return;
    const seg = doc.segments[cur];
    const todo = seg?.items.filter(i => i.type === 'image' && i.orig && i._key !== `${i.w.toFixed(2)}|${i.h.toFixed(2)}|${i.threshold}|${i.dither}`);
    if (!todo?.length) return;
    const t = setTimeout(async () => {
      for (const it of todo) {
        const c = D.clone(it); await D.processImage(c);
        c._key = `${it.w.toFixed(2)}|${it.h.toFixed(2)}|${it.threshold}|${it.dither}`;
        change(s => { const o = s.items.find(i => i.id === it.id); if (o) Object.assign(o, { src: c.src, ratio: c.ratio, _key: c._key }); }, 'img' + it.id);
      }
    }, 120);
    return () => clearTimeout(t);
  }, [doc, cur]);

  // ---- print check (server renders exactly as printed and reads the codes back)
  useEffect(() => {
    if (!doc) return;
    const t = setTimeout(() => {
      postJSON('/api/check', { tape: doc.tape, segments: doc.segments.map(s => ({ svg: D.segmentSvg(s, doc.tape, { print: true }), items: D.checkItems(s) })) })
        .then(r => setChecks(r.segments)).catch(() => {});
    }, 500);
    return () => clearTimeout(t);
  }, [doc]);

  useEffect(() => {
    if (!exact || !doc) { setExactPng(null); return; }
    const t = setTimeout(() => postJSON('/api/render', { tape: doc.tape, svg: D.segmentSvg(doc.segments[cur], doc.tape, { print: true }) })
      .then(b => setExactPng(URL.createObjectURL(b))).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [exact, doc, cur]);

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

  // ---- keyboard: the listeners are registered once and call the newest handlers (set while rendering), so
  // keys pressed right after a click (before effects run) see the current state
  const keyRef = useRef(null), pasteRef = useRef(null);
  useEffect(() => {
    const k = e => keyRef.current?.(e), p = e => pasteRef.current?.(e);
    window.addEventListener('keydown', k); window.addEventListener('paste', p);
    return () => { window.removeEventListener('keydown', k); window.removeEventListener('paste', p); };
  }, []);
  {
    const onKey = e => {
      const inField = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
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
      if (e.key === 'Escape') { setSel(null); return; }
      const mv = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (mv && item.id === sel) { e.preventDefault(); const s = e.shiftKey ? 2 : 0.25; change(sg => { const o = sg.items.find(i => i.id === sel); o.x += mv[0] * s; o.y += mv[1] * s; }, 'nudge' + sel); return; }
      if (item.type === 'text' && (e.key === 'Enter' || e.key === 'F2')) { e.preventDefault(); setEditing(item.id); return; }
      if (item.type === 'text' && e.key.length === 1 && !mod && !e.altKey) {
        e.preventDefault();
        const t = document.querySelector('textarea.inline');
        if (t && item.id === editing) {          // already editing: the character belongs in the text field
          t.focus();
          t.setRangeText(e.key, t.selectionStart, t.selectionEnd, 'end');
          t.dispatchEvent(new Event('input', { bubbles: true }));
          return;
        }
        change(sg => { const o = sg.items.find(i => i.id === item.id); if (o) o.text += e.key; }, 'text' + item.id);
        setSel(item.id); setEditing(item.id);
      }
    };
    const onPaste = e => {
      if (/INPUT|TEXTAREA/.test(document.activeElement?.tagName)) return;
      const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
      if (files.length) { e.preventDefault(); addImages(files); }
    };
    keyRef.current = onKey; pasteRef.current = onPaste;
  }

  if (!doc || !info) return html`<div class="loading">Merkelapp …</div><${Toasts} toasts=${toasts}/>`;

  const seg = doc.segments[cur] || doc.segments[0];
  const item = seg.items.find(i => i.id === sel);
  const col = colours(status?.connected ? status : null);
  const pieces = 1 + doc.cuts.filter(Boolean).length;
  const empty = doc.segments.every(D.isEmpty);
  const mismatch = status?.connected && status.tape && status.tape !== doc.tape;
  const blocked = !online ? 'Ingen kontakt med serveren' : !status?.connected ? 'Skriveren er ikke tilkoblet'
    : !status.ok ? status.summary : mismatch ? `Skriveren har ${D.TAPES[status.tape]?.name} mm tape` : empty ? 'Etiketten er tom' : '';

  // ---- actions
  function addItem(type, props = {}) {
    if (type === 'symbol' && !props.char) { setSymbolFor('new'); return; }
    if (type === 'image' && !props.orig) { replaceFor.current = null; fileInput.current.click(); return; }
    let id;
    change(s => {
      if (type !== 'text' && type !== 'frame') s.items = s.items.filter(i => !(i.type === 'text' && !i.text.trim()));
      const it = D.newItem(type, doc.tape, s, props);
      if (type === 'image') { it.w = it.h * (props.ratio || 1); }
      id = it.id; s.items.push(it);
    });
    setSel(id);
    if (type === 'text') setEditing(id);
  }
  async function addImages(files) {
    for (const f of files) {
      if (!f.type.startsWith('image/')) continue;
      const orig = await D.loadImageFile(f);
      const img = await new Promise(r => { const i = new Image(); i.onload = () => r(i); i.src = orig; });
      if (replaceFor.current) {
        const rid = replaceFor.current; replaceFor.current = null;
        change(s => { const o = s.items.find(i => i.id === rid); if (o) { o.orig = orig; o.ratio = img.width / img.height; o.w = o.h * o.ratio; o._key = null; } });
      } else addItem('image', { orig, ratio: img.width / img.height });
    }
  }
  function removeItem(id) { change(s => { s.items = s.items.filter(i => i.id !== id); }); setSel(null); setEditing(null); }
  function duplicateItem(it) {
    const c = D.clone(it); c.id = D.uid();
    change(s => { c.x = D.freeX(s); s.items.push(c); }); setSel(c.id);
  }
  function selectSeg(i) { goSeg(i); setSel(null); setEditing(null); }
  function addSegment(segment = null) {
    const d = changeDoc(dd => { dd.segments.splice(cur + 1, 0, segment || D.newSegment(dd.tape)); dd.cuts.splice(cur, 0, true); });
    goSeg(cur + 1); setSel(null);
    const t = d.segments[cur + 1].items.find(i => i.type === 'text' && !i.text);
    setEditing(t ? t.id : null);
  }
  function segMenu(i, x, y) { setMenu({ i, x, y }); }
  function segAction(act, i) {
    setMenu(null);
    if (act === 'dup') { const d = changeDoc(dd => { const c = D.clone(dd.segments[i]); c.items.forEach(it => { it.id = D.uid(); }); dd.segments.splice(i + 1, 0, c); dd.cuts.splice(i, 0, true); }); goSeg(i + 1); }
    if (act === 'left' && i > 0) { changeDoc(dd => { [dd.segments[i - 1], dd.segments[i]] = [dd.segments[i], dd.segments[i - 1]]; }); goSeg(i - 1); }
    if (act === 'right' && i < doc.segments.length - 1) { changeDoc(dd => { [dd.segments[i + 1], dd.segments[i]] = [dd.segments[i], dd.segments[i + 1]]; }); goSeg(i + 1); }
    if (act === 'del') {
      if (doc.segments.length === 1) { newRow(); return; }
      changeDoc(dd => { dd.segments.splice(i, 1); dd.cuts.splice(Math.max(0, i - 1), 1); });
      goSeg(Math.max(0, Math.min(cur, doc.segments.length - 2)));
    }
    setSel(null); setEditing(null);
  }
  function newRow() {
    const d = D.newDoc(doc.tape); setDoc(d); goSeg(0); setSel(null);
    setEditing(d.segments[0].items[0].id);
  }
  function openDoc(d2, append = false) {
    const d = D.clone(d2);
    d.segments.forEach(s => s.items.forEach(it => { it.id = it.id || D.uid(); }));
    if (d.tape !== doc.tape) D.convertTape(d, doc.tape);
    d.segments.forEach(s => D.layout(s, d.tape));
    if (append && !doc.segments.every(D.isEmpty)) {
      changeDoc(dd => { dd.segments.push(...d.segments); dd.cuts.push(true, ...d.cuts); });
      goSeg(doc.segments.length);
    } else { setDoc(d); goSeg(0); }
    setSel(null); setEditing(null);
  }
  async function openHistory(e, append = false) {
    try { const full = await getJSON('/api/history/' + e.id); openDoc(full.doc, append); } catch (err) { toast(err.message, 'error'); }
  }
  function useTemplate(t) {
    const s = D.clone(t.doc);
    if (s.tape !== doc.tape) D.convertTape(s, doc.tape);
    const segIn = s.segments[0]; segIn.items.forEach(it => { it.id = D.uid(); });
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
      const fd = new FormData(); fd.append('file', f);
      const r = await fetch('/api/import', { method: 'POST', body: fd });
      if (!r.ok) { toast((await r.json()).detail, 'error', 6000); continue; }
      openDoc(await r.json(), !D.isEmpty(seg));
      toast(`Importert: ${f.name}`, 'ok');
    }
  }
  async function exportPng() {
    setMenu(null);
    const b = await postJSON('/api/render', { tape: doc.tape, svg: D.segmentSvg(seg, doc.tape, { print: true }) });
    const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'etikett.png'; a.click();
  }

  async function doPrint(d = doc) {
    if (printing) return;
    if (blocked && d === doc) { toast(blocked, 'error'); return; }
    const errs = allFindings.filter(f => f.level === 'error');
    if (d === doc && errs.length && !confirm(`Utskriftskontrollen fant problemer:\n\n${errs.map(f => '• ' + f.message).join('\n')}\n\nSkrive ut likevel?`)) return;
    setPrinting(true); setPrintMsg(''); setEditing(null);
    try {
      const msg = await live.current.print({
        tape: d.tape, segments: d.segments.map(s => D.segmentSvg(s, d.tape, { print: true })), cuts: d.cuts,
        copies, chain, mirror, doc: d,
      }, m => setPrintMsg(m));
      toast(msg, 'ok'); reloadLibrary();
    } catch (e) { toast('Ikke skrevet ut: ' + e.message, 'error', 8000); }
    finally { setPrinting(false); }
  }
  async function reprint(e) {
    try {
      const full = await getJSON('/api/history/' + e.id);
      if (full.doc.tape !== status.tape) { toast(`Denne er laget for ${D.TAPES[full.doc.tape]?.name} mm tape. Åpne den for å tilpasse.`, 'error', 6000); return; }
      await doPrint(full.doc);
    } catch (err) { toast(err.message, 'error'); }
  }

  const tapeName = D.TAPES[doc.tape]?.name;
  const stColour = status?.connected && status.tape_colour ? `${COLOUR_NO[status.tape_colour] || status.tape_colour} / ${COLOUR_NO[status.text_colour] || status.text_colour}` : '';
  return html`
    <div class="app" onClick=${() => menu && setMenu(null)}>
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
        <div class="spacer"></div>
        <label class="tape-select">Tape
          <select value=${tapeMode} onChange=${e => { const v = e.target.value === 'auto' ? 'auto' : Number(e.target.value); setTapeMode(v); LS.set('tapeMode', v); }}>
            <option value="auto">Auto${status?.tape ? ` (${D.TAPES[status.tape]?.name} mm)` : ''}</option>
            ${info.tapes.map(t => html`<option value=${t.key}>${t.name} mm</option>`)}
          </select></label>
        <div class="menu-wrap">
          <button class="btn icon-only" onClick=${e => { e.stopPropagation(); setMenu(menu === 'main' ? null : 'main'); }}><${Icon} name="menu"/></button>
          ${menu === 'main' && html`<div class="menu right">
            <button onClick=${() => { setMenu(null); newRow(); }}>Ny etikett</button>
            <button onClick=${() => { setMenu(null); lbxInput.current.click(); }}>Importer .lbx (P-touch) …</button>
            <button onClick=${exportPng}>Last ned PNG</button>
            <button onClick=${saveTemplate}>Lagre som mal …</button>
          </div>`}
        </div>
      </header>

      <div class="body">
        <${Library} tab=${tab} setTab=${setTab} history=${history} templates=${templates} search=${search} setSearch=${setSearch}
          tape=${doc.tape} colours=${col} onOpen=${e => openHistory(e)} onAppend=${e => openHistory(e, true)} onReprint=${reprint}
          onDelete=${async e => { await del('/api/history/' + e.id); reloadLibrary(); }} onTemplate=${useTemplate}
          onDeleteTemplate=${async t => { if (confirm(`Slette malen «${t.title}»?`)) { await del('/api/templates/' + t.id); reloadLibrary(); } }}/>

        <main class="work">
          <${Row} doc=${doc} cur=${cur} colours=${col} onSelect=${selectSeg} onAdd=${() => addSegment()} onMenu=${segMenu}
            onCut=${i => changeDoc(d => { d.cuts[i] = !d.cuts[i]; })}/>
          ${menu && typeof menu === 'object' && html`<div class="menu" style=${{ left: menu.x + 'px', top: menu.y + 'px', position: 'fixed' }}>
            <button onClick=${() => segAction('dup', menu.i)}>Dupliser</button>
            <button disabled=${menu.i === 0} onClick=${() => segAction('left', menu.i)}>Flytt til venstre</button>
            <button disabled=${menu.i === doc.segments.length - 1} onClick=${() => segAction('right', menu.i)}>Flytt til høyre</button>
            <button class="danger" onClick=${() => segAction('del', menu.i)}>Fjern etiketten</button></div>`}

          <div class="toolbar">
            ${['text', 'qr', 'barcode', 'image', 'symbol', 'frame'].map(k => html`
              <button class="tool" onClick=${() => addItem(k)}><${Icon} name=${k}/>${TYPE_NAMES[k]}</button>`)}
            <div class="spacer"></div>
            <button class=${'tool' + (exact ? ' on' : '')} title="Vis nøyaktig slik skriveren skriver det (svart/hvitt, 180 dpi)" onClick=${() => setExact(!exact)}><${Icon} name="eye"/>Som utskrift</button>
            <button class="btn icon-only" title="Angre (Ctrl+Z)" disabled=${undo.current.i <= 0} onClick=${() => step(-1)}><${Icon} name="undo"/></button>
            <button class="btn icon-only" title="Gjør om (Ctrl+Shift+Z)" disabled=${undo.current.i >= undo.current.stack.length - 1} onClick=${() => step(1)}><${Icon} name="redo"/></button>
          </div>

          <${Canvas} seg=${seg} tape=${doc.tape} sel=${sel} editing=${editing} colours=${col} findings=${findings}
            exactPng=${exact ? exactPng : null} onSelect=${setSel} onChange=${change} onEdit=${setEditing}
            onDropFiles=${files => { const f = [...files]; addImages(f.filter(x => x.type.startsWith('image/'))); importLbx(f.filter(x => x.name.endsWith('.lbx'))); }}/>

          <${Inspector} item=${item} seg=${seg} fonts=${fonts} onChange=${change} findings=${findings}
            onDelete=${() => removeItem(sel)} onArrange=${() => change(s => D.arrange(s, doc.tape))}
            onSymbol=${() => setSymbolFor(sel)} onReplaceImage=${() => { replaceFor.current = sel; fileInput.current.click(); }}
            onSegLength=${v => change(s => { s.length = v; })}/>

          <footer class="bottom">
            <div class=${'checksum ' + (allFindings.some(f => f.level === 'error') ? 'error' : allFindings.length ? 'warn' : 'ok')}
                 title=${allFindings.map(f => `Etikett ${f.seg + 1}: ${f.message}`).join('\n')}>
              <${Icon} name=${allFindings.some(f => f.level === 'error') ? 'x' : allFindings.length ? 'warn' : 'check'}/>
              ${allFindings.length ? `${allFindings.length} ${allFindings.length === 1 ? 'merknad' : 'merknader'} fra utskriftskontrollen` : 'Utskriftskontroll: ser bra ut'}
            </div>
            <div class="spacer"></div>
            <label class="field">Kopier <input type="number" min="1" max="200" value=${copies} onInput=${e => setCopies(Math.max(1, Number(e.target.value) || 1))}/></label>
            <label class="check" title="Ikke mat ut og klipp etter siste etikett (sparer tape ved neste utskrift)"><input type="checkbox" checked=${chain} onChange=${e => setChain(e.target.checked)}/> Kjede</label>
            <label class="check" title="Speilvendt (for klar tape)"><input type="checkbox" checked=${mirror} onChange=${e => setMirror(e.target.checked)}/> Speil</label>
            <button class="btn primary" disabled=${printing || !!blocked} title=${blocked || 'Skriv ut (Ctrl+Enter)'} onClick=${() => doPrint()}>
              <${Icon} name="print"/>${printing ? (printMsg || 'Skriver ut …') : pieces > 1 ? `Skriv ut ${pieces} biter` : 'Skriv ut'}
            </button>
          </footer>
          ${mismatch && html`<div class="notice">Skriveren har ${D.TAPES[status.tape]?.name} mm tape, etiketten er ${tapeName} mm.
            <button class="btn ghost" onClick=${() => { setTapeMode('auto'); LS.set('tapeMode', 'auto'); }}>Tilpass til ${D.TAPES[status.tape]?.name} mm</button></div>`}
        </main>
      </div>

      <input type="file" ref=${fileInput} accept="image/*" hidden onChange=${e => { addImages([...e.target.files]); e.target.value = ''; }}/>
      <input type="file" ref=${lbxInput} accept=".lbx" hidden multiple onChange=${e => { importLbx([...e.target.files]); e.target.value = ''; }}/>
      ${symbolFor && html`<${SymbolPicker} onClose=${() => setSymbolFor(null)} onPick=${ch => {
        if (symbolFor === 'new') addItem('symbol', { char: ch });
        else change(s => { const o = s.items.find(i => i.id === symbolFor); if (o) o.char = ch; });
        setSymbolFor(null);
      }}/>`}
      <${Toasts} toasts=${toasts}/>
    </div>`;
}

render(html`<${App}/>`, document.getElementById('app'));
