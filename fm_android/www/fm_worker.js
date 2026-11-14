/* FM 2027 çevrimdışı çalıştırıcı: sunucu kodunu (Python) Pyodide ile cihazda çalıştırır.
   Ana sayfa fetch('/...') çağrılarını buraya yollar; kayıt dosyası IndexedDB'de (IDBFS) saklanır. */
importScripts('pyodide/pyodide.js');
const PKGS = ['numpy','sqlalchemy','pydantic','pydantic_core','anyio','sniffio','annotated-types','typing-extensions','httpx','idna','ssl','sqlite3','hashlib','openssl'];
let py, ready = null;
const prog = (p, label) => postMessage({ type: 'progress', p, label });

async function init() {
  prog(5, 'Oyun motoru açılıyor');
  py = await loadPyodide({ indexURL: 'pyodide/' });
  prog(25, 'Kütüphaneler yükleniyor');
  await py.loadPackage(PKGS);
  prog(55, 'Oyun dosyaları hazırlanıyor');
  const manifest = await (await fetch('bundle/manifest.json')).json();
  for (const f of manifest.wheels) {
    py.FS.writeFile('/tmp/' + f, new Uint8Array(await (await fetch('bundle/wheels/' + f)).arrayBuffer()));
  }
  py.FS.writeFile('/tmp/app.zip', new Uint8Array(await (await fetch('bundle/app.zip?v=20261114cb', { cache: 'reload' })).arrayBuffer()));
  prog(70, 'Kayıt dosyası okunuyor');
  py.FS.mkdirTree('/data');
  py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data');
  await new Promise((res, rej) => py.FS.syncfs(true, e => e ? rej(e) : res()));
  prog(80, 'Oyun veritabanı kuruluyor');
  py.runPython(`
import zipfile, glob, sys, os, json, asyncio
os.makedirs('/home/pyodide/site', exist_ok=True)
for w in glob.glob('/tmp/*.whl'): zipfile.ZipFile(w).extractall('/home/pyodide/site')
zipfile.ZipFile('/tmp/app.zip').extractall('/home/pyodide')
sys.path[:0] = ['/home/pyodide/site', '/home/pyodide']
os.makedirs('/data/storage', exist_ok=True)
os.environ.update(FM_MODE='offline', FM_DATABASE_URL='sqlite:////data/fm.db', FM_STORAGE_DIR='/data/storage')
import anyio.to_thread
async def _run(func, *a, **k): return func(*a)
anyio.to_thread.run_sync = _run          # WebAssembly'de thread yok: eşzamanlı uçlar doğrudan çalışır
from app.main import app, startup
startup()
async def call(method, path, body, headers):
    path, _, qs = path.partition('?')
    hdr = [(k.lower().encode(), str(v).encode()) for k, v in json.loads(headers).items()]
    data = body.encode() if body else b''
    hdr = [h for h in hdr if h[0] != b'content-length'] + [(b'content-length', str(len(data)).encode())]
    scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': method, 'path': path, 'raw_path': path.encode(),
             'query_string': qs.encode(), 'headers': hdr, 'server': ('local', 80), 'client': ('c', 1), 'scheme': 'http', 'root_path': ''}
    sent = [False]; out = {'body': b'', 'status': 500}
    async def receive():
        if not sent[0]:
            sent[0] = True; return {'type': 'http.request', 'body': data, 'more_body': False}
        await asyncio.sleep(3600)
    async def send(m):
        if m['type'] == 'http.response.start': out['status'] = m['status']
        elif m['type'] == 'http.response.body': out['body'] += m.get('body', b'')
    await app(scope, receive, send)
    return out['status'], out['body'].decode()
`);
  py.globals.set('_dummy', 0);
  prog(100, 'Hazır');
}

function persist() { return new Promise((res) => py.FS.syncfs(false, () => res())); }

let queue = Promise.resolve();
onmessage = (ev) => {
  const m = ev.data;
  if (m.type === 'init') { ready = ready || init().then(() => postMessage({ type: 'ready' })).catch(e => postMessage({ type: 'error', error: String(e) })); return; }
  if (m.type === 'export' || m.type === 'import') {
    queue = queue.then(async () => {
      try {
        await ready;
        py.runPython("from app.db import engine\nengine.dispose()");
        if (m.type === 'export') {
          const b = py.FS.readFile('/data/fm.db'); postMessage({ id: m.id, ok: true, bytes: b }, [b.buffer]);
        } else {
          py.FS.writeFile('/data/fm.db', new Uint8Array(m.bytes)); await persist(); postMessage({ id: m.id, ok: true });
        }
      } catch (e) { postMessage({ id: m.id, ok: false, error: String(e) }); }
    });
    return;
  }
  // istekler sırayla işlenir (tek veritabanı)
  queue = queue.then(async () => {
    try {
      await ready;
      const call = py.globals.get('call');
      const r = await call(m.method, m.path, m.body || '', JSON.stringify(m.headers || {}));
      const [status, text] = r.toJs ? r.toJs() : r;
      if (r.destroy) r.destroy();
      if (m.method !== 'GET' && status < 400) await persist();
      postMessage({ id: m.id, status, text });
    } catch (e) { postMessage({ id: m.id, status: 500, text: JSON.stringify({ detail: String(e) }) }); }
  });
};
