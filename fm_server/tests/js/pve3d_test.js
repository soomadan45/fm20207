// 3B maç görünümü tarayıcı testi (Playwright). Kullanım: node tests/js/pve3d_test.js <port> <tokenDosyasi>
// Sunucu çalışıyor ve bitmiş bir maç içeren bir oyun olmalı. Çıkış kodu 0 = geçti.
const { chromium } = require('playwright'); const fs = require('fs');
(async () => {
  const port = process.argv[2] || 8123, tok = fs.readFileSync(process.argv[3] || '/tmp/tok', 'utf8').trim(), errs = [], fails = [];
  const b = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const p = await b.newPage({ viewport: { width: 844, height: 390 } });
  p.on('pageerror', e => errs.push(String(e.stack || e).split('\n').slice(0, 3).join('|')));
  await p.addInitScript(t => { localStorage.setItem('fm_t', t); }, tok);
  await p.goto(`http://localhost:${port}/`); await p.waitForTimeout(2500);
  await p.evaluate(() => { ST.npopOff = true; const m = document.querySelector('#nmodal'); if (m) m.remove(); ST.tab = 'match'; render(); }); await p.waitForTimeout(600);
  const id = await p.evaluate(() => ST.matches.find(m => m.status === 'finished').id);
  await p.evaluate(i => openMatch(i), id); await p.waitForTimeout(2500);
  await p.click('#b3d'); await p.waitForTimeout(2500);
  await p.evaluate(() => { PVE3D.dbg.on = true; });
  // şans pozisyonlarına atlayarak canlı oynat (olay animasyonlarını tetikler)
  for (let k = 0; k < 8; k++) { await p.evaluate(() => { const H = PL.H[PL.half], n = H.plans.length, cur = Math.floor(PL.t / (PL.ev[PL.half].duration_s / n)); for (let j = cur + 1; j < n; j++) if (H.plans[j].end !== 'none') { jumpTo(Math.max(0, H.plans[j].t0 + H.plans[j].resT - 3.5)); return; } jumpTo(1); }); await p.waitForTimeout(9000); }
  const r = await p.evaluate(() => { const d = PVE3D.dbg, nums = {}; let bad = 0; for (const id in d.nums) { if (d.nums[id].size !== 1) bad++; } return { seen: d.seen, maxRaw: d.maxRaw, maxCur: d.maxCur, numBad: bad, n: Object.keys(d.nums).length }; });
  console.log(JSON.stringify(r));
  const need = ['idle', 'pass', 'shoot']; for (const a of need) if (!r.seen[a]) fails.push('animasyon görülmedi: ' + a);
  if (!(r.seen.run || r.seen.sprint || r.seen.dribble || r.seen.walk)) fails.push('hareket animasyonu yok');
  if (r.numBad) fails.push('forma numarası maç içinde değişti: ' + r.numBad);
  if (r.n < 20) fails.push('az oyuncu: ' + r.n);
  if (r.maxRaw > 0.5 && !(r.maxCur < r.maxRaw * 0.8)) fails.push(`geçiş yumuşatma etkisiz: ham ${r.maxRaw.toFixed(2)} → ${r.maxCur.toFixed(2)}`);
  // poz sürekliliği: her tek seferlik animasyonun başı ve sonu nötr olmalı (ani sıçrama yok), değerler sonlu/sınırlı
  const pz = await p.evaluate(() => { const out = []; const A = PVE.SPEC().anims; for (const a in A) { if (A[a].loop) continue; const f = u => PVE.pose({ a, u, an: A[a] }, { dsn: 1, sp: 0, w: 0, dsp: 0 }, 1, 0), s0 = f(0), s1 = f(1); let mx = 0, bad = 0; for (let i = 0; i <= 20; i++) { const P = f(i / 20); for (const k in P) { if (!isFinite(P[k])) bad++; mx = Math.max(mx, Math.abs(P[k])); } } const edge = k => Math.max(Math.abs(s0[k] - (k === 'sq' ? 1 : 0)), Math.abs(s1[k] - (k === 'sq' ? 1 : 0))); out.push({ a, bad, mx, edge: Math.max(edge('kick'), edge('fx'), edge('z'), edge('arm'), edge('armF'), edge('fall'), edge('head'), edge('rot')) }); } return out; });
  console.log(JSON.stringify(pz)); for (const z of pz) { if (z.bad) fails.push('poz NaN: ' + z.a); if (z.edge > 0.05) fails.push(`poz başı/sonu nötr değil: ${z.a} (${z.edge.toFixed(2)})`); if (z.mx > 12) fails.push('poz sınır dışı: ' + z.a); }
  if (errs.length) fails.push('sayfa hatası: ' + errs[0]);
  console.log(fails.length ? 'BAŞARISIZ\n' + fails.join('\n') : 'GEÇTİ'); await b.close(); process.exit(fails.length ? 1 : 0);
})();
