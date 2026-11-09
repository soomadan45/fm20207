/* Çevrimdışı mod: sayfanın fetch('/...') çağrılarını cihazdaki Python motoruna yönlendirir. */
(function () {
  window.FM_OFFLINE = true;
  const worker = new Worker('fm_worker.js');
  let seq = 0; const waits = {}; let readyRes; const ready = new Promise(r => readyRes = r);
  worker.onmessage = (ev) => {
    const m = ev.data;
    if (m.type === 'progress') { if (window.FM_PROGRESS) window.FM_PROGRESS(m.p, m.label); window.FM_PROG = m; return; }
    if (m.type === 'ready') { readyRes(); return; }
    if (m.type === 'error') { window.FM_BOOT_ERROR = m.error; readyRes(); return; }
    const w = waits[m.id]; if (w) { delete waits[m.id]; w(m); }
  };
  worker.postMessage({ type: 'init' });
  window.FM_READY = ready;
  const rpc = (msg, transfer) => { const id = ++seq; const p = new Promise(r => waits[id] = r); worker.postMessage({ ...msg, id }, transfer || []); return p; };
  window.fmExport = async () => { await ready; const r = await rpc({ type: 'export' }); if (!r.ok) throw new Error(r.error); return r.bytes; };
  window.fmImport = async (bytes) => { await ready; const r = await rpc({ type: 'import', bytes }, [bytes.buffer]); if (!r.ok) throw new Error(r.error); };
  const realFetch = window.fetch.bind(window);
  window.fetch = async (url, opt = {}) => {
    if (typeof url === 'string' && url.startsWith('/') && !url.startsWith('/static')) {
      await ready;
      if (window.FM_BOOT_ERROR) throw new Error('Motor başlatılamadı: ' + window.FM_BOOT_ERROR);
      const id = ++seq;
      const p = new Promise(r => waits[id] = r);
      worker.postMessage({ id, method: (opt.method || 'GET').toUpperCase(), path: url, body: opt.body || '', headers: opt.headers || {} });
      const m = await p;
      return new Response(m.text, { status: m.status, headers: { 'content-type': 'application/json' } });
    }
    return realFetch(url, opt);
  };
})();
