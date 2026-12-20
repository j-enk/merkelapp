// REST helpers and the live printer channel (WebSocket, both ways, reconnects by itself).

export async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

export async function postJSON(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.headers.get('content-type')?.includes('json') ? r.json() : r.blob();
}

export async function del(url) {
  const r = await fetch(url, { method: 'DELETE' });
  if (!r.ok) throw new Error(r.statusText);
}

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
    this.ws.onclose = () => { this.onState(false); setTimeout(() => this.connect(), 1500); };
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

  print(job, progress) {
    const id = Math.random().toString(36).slice(2);
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, progress });
      try { this.send({ type: 'print', job: id, ...job }); } catch (e) { this.pending.delete(id); reject(e); }
    });
  }
}
