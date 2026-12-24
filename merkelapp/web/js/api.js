// REST helpers and the live printer channel (WebSocket, both ways, reconnects by itself).

// The answer, or an Error with the server's message (FastAPI puts it in `detail`; refusals from access.py are text).
async function checked(r) {
  if (r.ok) return r;
  const text = await r.text().catch(() => '');
  let detail = text;
  try { detail = JSON.parse(text).detail; } catch { /* plain text */ }
  throw new Error((typeof detail === 'string' && detail) || r.statusText || `Feil ${r.status}`);
}

export async function getJSON(url) { return (await checked(await fetch(url))).json(); }

/** POST (or PUT, PATCH) JSON. Returns the JSON answer, or a Blob when the server sends something else (a picture). */
export async function postJSON(url, body, method = 'POST') {
  const r = await checked(await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }));
  return r.headers.get('content-type')?.includes('json') ? r.json() : r.blob();
}

/** Upload one file as form field "file". */
export async function postFile(url, file) {
  const fd = new FormData(); fd.append('file', file);
  return (await checked(await fetch(url, { method: 'POST', body: fd }))).json();
}

export async function del(url) { await checked(await fetch(url, { method: 'DELETE' })); }

/**
 * The live channel. Messages: see the top of server.py.
 * onMessage(msg) gets every message, onState(bool) whether there is contact with the server.
 */
export class Live {
  constructor(onMessage, onState) {
    this.onMessage = onMessage;
    this.onState = onState;
    this.pending = new Map();           // job -> {resolve, reject, progress}
    this.connect();
  }

  connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    this.ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws.onopen = () => this.onState(true);
    this.ws.onclose = () => {
      this.onState(false);
      // the answer to a running job can no longer arrive: nobody knows whether it was printed
      for (const p of this.pending.values()) {
        p.reject(Object.assign(new Error('Mistet kontakten med serveren. Se på skriveren før du skriver ut på nytt.'), { unknown: true }));
      }
      this.pending.clear();
      setTimeout(() => this.connect(), 1500);
    };
    this.ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      const p = m.job && this.pending.get(m.job);
      if (p) {
        if (m.type === 'print_progress') p.progress?.(m.message);
        if (m.type === 'print_done') { this.pending.delete(m.job); p.resolve(m.message); }
        if (m.type === 'print_error') { this.pending.delete(m.job); p.reject(new Error(m.message)); }
      }
      this.onMessage(m);
    };
  }

  send(m) { if (this.ws.readyState === 1) this.ws.send(JSON.stringify(m)); else throw new Error('Ikke kontakt med serveren'); }
  askStatus() { try { this.send({ type: 'status' }); } catch (e) { /* reconnecting */ } }

  /**
   * Send a print job ({tape, segments, cuts, copies, chain, mirror, doc}). Resolves with the server's message when the
   * printer is done. `error.unknown` is set when the connection was lost, so the label may have been printed.
   */
  print(job, progress) {
    const id = Math.random().toString(36).slice(2);
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, progress });
      try { this.send({ type: 'print', job: id, ...job }); } catch (e) { this.pending.delete(id); reject(e); }
    });
  }
}
