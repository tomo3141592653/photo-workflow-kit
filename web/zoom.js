// 写真を全画面で開いて、原寸まで拡大する。傷・ほこり・ピントを確かめるのに使う
//   zoom({ low: 先に出す縮小画像, full: 原寸の URL, title })
// つまむ・ホイールで拡大、2回たたくと拡大と全体を行き来、指1本で移動。% は、写真の1画素を画面の1画素で見たときが 100%
let d, st, im, msg, pct, bFit, bOne, V = null;
const dpr = () => window.devicePixelRatio || 1;
const make = () => {
  d = document.createElement('dialog'); d.id = 'zoom'; d.setAttribute('aria-label', '写真の拡大');
  d.innerHTML = '<div class="st"><img alt=""></div><div class="bar top"><span class="msg" role="status"></span><button type="button" class="x">閉じる</button></div><div class="bar bot"><button type="button" class="fit">全体</button><button type="button" class="one">100%</button><output aria-label="今の倍率"></output></div>';
  document.body.append(d);
  st = d.querySelector('.st'); im = d.querySelector('img'); msg = d.querySelector('.msg'); pct = d.querySelector('output'); bFit = d.querySelector('.fit'); bOne = d.querySelector('.one');
  d.querySelector('.x').onclick = () => d.close();
  d.addEventListener('close', () => { V = null; im.removeAttribute('src'); pts.clear(); });
  d.addEventListener('keydown', e => {
    e.stopPropagation();   // 後ろの画面の矢印・数字キー（前後の写真・採用）を動かさない
    if (!V) return;
    const c = [st.clientWidth / 2, st.clientHeight / 2], pan = { ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80] }[e.key];
    if (e.key === '+' || e.key === ';') by(1.4, ...c); else if (e.key === '-') by(1 / 1.4, ...c); else if (e.key === '0') fit(); else if (e.key === '1') to(one(), ...c);
    else if (pan) { V.x += pan[0]; V.y += pan[1]; draw(); } else return;
    e.preventDefault();
  });
  bFit.onclick = fit; bOne.onclick = () => to(one(), st.clientWidth / 2, st.clientHeight / 2);
  st.addEventListener('wheel', e => { e.preventDefault(); by(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0018)), e.clientX, e.clientY); }, { passive: false });
  st.addEventListener('pointerdown', down); st.addEventListener('pointermove', move);
  for (const t of ['pointerup', 'pointercancel']) st.addEventListener(t, up);
  addEventListener('resize', () => { if (V) V.isFit ? fit() : draw(); });
  d.addEventListener('gesturestart', e => e.preventDefault());   // iPhone のページごとの拡大を止める
};
// V.k は写真の1画素が CSS の何 px か。V.w・V.h は原寸の大きさ（届くまでは小さい画像の大きさ）
const fitK = () => Math.min(st.clientWidth / V.w, st.clientHeight / V.h);
const one = () => 1 / dpr();
const draw = () => {
  const W = V.w * V.k, H = V.h * V.k, cw = st.clientWidth, ch = st.clientHeight;
  V.x = W <= cw ? (cw - W) / 2 : Math.min(0, Math.max(cw - W, V.x));
  V.y = H <= ch ? (ch - H) / 2 : Math.min(0, Math.max(ch - H, V.y));
  im.style.width = V.w + 'px'; im.style.height = V.h + 'px';
  im.style.transform = `translate(${V.x}px,${V.y}px) scale(${V.k})`;
  im.style.imageRendering = V.ready && V.k * dpr() >= 3 ? 'pixelated' : '';
  const p = V.k * dpr() * 100;
  pct.textContent = V.ready ? `${p < 10 ? p.toFixed(1) : Math.round(p)}%` : '';
  pct.hidden = !V.ready; bOne.disabled = !V.ready;
  bFit.setAttribute('aria-pressed', V.isFit); bOne.setAttribute('aria-pressed', V.ready && Math.abs(p - 100) < .5);
};
const fit = () => { if (!V.w) return; V.k = fitK(); V.isFit = true; V.x = V.y = 0; draw(); };
const to = (k, cx, cy) => {
  if (!V.w) return;
  const lo = Math.min(fitK(), one()), hi = Math.max(8 * one(), fitK() * 4);
  k = Math.min(hi, Math.max(lo, k)); const f = k / V.k;
  V.x = cx - (cx - V.x) * f; V.y = cy - (cy - V.y) * f; V.k = k; V.isFit = Math.abs(k / fitK() - 1) < .01; draw();
};
const by = (f, cx, cy) => to(V.k * f, cx, cy);
const pts = new Map(); let pin = null, tap = null, moved = false;
const down = e => {
  if (e.button) return;
  st.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); pin = null; moved = pts.size > 1;
};
const move = e => {
  const o = pts.get(e.pointerId); if (!o || !V || !V.w) return;
  const n = [e.clientX, e.clientY]; pts.set(e.pointerId, n);
  if (pts.size === 2) {
    const [a, b] = [...pts.values()], q = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 };
    if (pin && pin.d) { V.x += q.x - pin.x; V.y += q.y - pin.y; by(q.d / pin.d, q.x, q.y); }
    pin = q; return;
  }
  if (pts.size > 2) return;
  if (!moved) { V.sx ??= o; if (Math.hypot(n[0] - V.sx[0], n[1] - V.sx[1]) < 6) return; moved = true; }
  V.x += n[0] - o[0]; V.y += n[1] - o[1]; draw();
};
const up = e => {
  if (!pts.delete(e.pointerId) || !V) return;
  pin = null; V.sx = null;
  if (pts.size || moved || e.type === 'pointercancel') { if (!pts.size) tap = null; return; }
  if (tap && e.timeStamp - tap.t < 320 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 40) {   // 2回たたいた所を中心に
    tap = null; V.isFit ? to(Math.max(one(), fitK() * 2.5), e.clientX, e.clientY) : fit();
  } else tap = { t: e.timeStamp, x: e.clientX, y: e.clientY };
};
export function zoom({ low, full, title }) {
  if (!d) make();
  const me = V = { w: 0, h: 0, k: 1, x: 0, y: 0, isFit: true, ready: false };
  im.removeAttribute('src'); im.style.width = im.style.height = '0'; im.alt = title || ''; msg.textContent = '原寸を読み込み中…';
  pct.hidden = true; bOne.disabled = true; tap = null;
  if (!d.open) d.showModal();
  const put = (src, w, h, ready) => {   // 小さい画像で拡大していた場所を、原寸に替えても保つ
    if (me.w) me.k *= me.w / w;
    me.w = w; me.h = h; me.ready = ready; im.src = src; me.isFit ? fit() : draw();
  };
  const load = (src, ok, ng) => { const i = new Image(); i.onload = () => V === me && ok(i); i.onerror = () => V === me && ng(); i.src = src; };
  if (low) load(low, i => me.ready || put(low, i.naturalWidth, i.naturalHeight, false), () => {});
  load(full, i => { put(full, i.naturalWidth, i.naturalHeight, true); msg.textContent = `${i.naturalWidth}×${i.naturalHeight}`; }, async () => {
    let why = '';   // 開けなかった理由は、画像ではなく文で返ってくる
    try { const r = await fetch(full); if (!r.ok) why = (await r.json()).error; } catch {}
    if (V === me) msg.textContent = why || '原寸を開けませんでした';
  });
}
