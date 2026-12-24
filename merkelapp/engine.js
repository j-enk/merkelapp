// Runs in the small JavaScript engine on the server (engine.py), after doc.js (D) and bulk.js (B).
// Everything goes in and out as JSON text.

let made = null;                          // {tape, segments}: the labels being made

/** spec: see Engine.make in engine.py. Codes are asked for here; draw() must come after the engine has fetched them. */
function begin(json) {
  const spec = JSON.parse(json);
  D.setTapes(spec.tapes);
  made = { tape: spec.tape, segments: spec.base ? fromBase(spec) : spec.labels.map(l => simple(l, spec.tape)) };
  made.segments.forEach(s => D.layout(s, made.tape));
}

// a label from its parts, side by side: [icon] [QR code] [text] [barcode]
function simple(l, tape) {
  const seg = { length: null, items: [] };
  const add = (type, props) => { seg.items.push(D.newItem(type, tape, seg, props)); D.layout(seg, tape); };
  if (l.icon) add('icon', l.icon);
  if (l.qr) add('qr', { data: l.qr });
  if (l.text) add('text', { text: l.text });
  if (l.barcode) add('barcode', { data: l.barcode });
  return seg;
}

// copies of a label with its fields filled in (or, without fields, with its first text replaced)
function fromBase({ base, baseTape, tape, labels }) {
  const doc = { tape: baseTape, segments: [D.clone(base)], cuts: [] };
  D.convertTape(doc, tape);
  const template = doc.segments[0], fields = B.fieldsOf(template);
  let header = null, rows;
  if (fields.length) {
    header = fields.filter(f => labels.some(l => f in l.values));
    rows = labels.map(l => header.map(f => l.values[f] ?? ''));
  } else rows = labels.map(l => [l.text || '']);
  // without fields and text the label is used as it is
  const segments = fields.length || labels.some(l => l.text) ? B.makeLabels(template, tape, rows, header).segments
    : labels.map(() => { const s = D.clone(template); s.items.forEach(i => { i.id = D.uid(); }); return s; });
  segments.forEach((s, i) => {
    const icon = labels[i].icon, at = s.items.find(o => o.type === 'icon');
    if (icon && at) Object.assign(at, { viewBox: undefined }, icon);
  });
  return segments;
}

/** The finished document, with the print SVG and the description for the print check of every label. */
function draw() {
  made.segments.forEach(s => D.layout(s, made.tape));
  return JSON.stringify({
    doc: { tape: made.tape, segments: made.segments, cuts: made.segments.slice(1).map(() => true) },
    labels: made.segments.map(s => ({ svg: D.segmentSvg(s, made.tape, { print: true }), items: D.checkItems(s), length: D.segLength(s) })),
    codeError: D.codesOf(made.segments).find(c => c.error)?.error || null,
    tooLong: B.tooLong(made.segments),
  });
}

function fields(json) { return JSON.stringify(JSON.parse(json).map(B.fieldsOf)); }
