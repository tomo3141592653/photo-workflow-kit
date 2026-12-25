export const $ = s => document.querySelector(s);
export function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in e ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids);
  return e;
}
export async function api(path, body) {
  const r = await fetch(path, body && { method: 'POST', keepalive: true, headers: { 'X-Kit': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
export const img = (p, size) => `/img/${p.id}/${size}?v=${p.v || ''}`;
// 日付の形は <html lang> の言語に合わせる
export const day = p => p.taken ? new Date(p.taken.slice(0, 10) + 'T00:00').toLocaleDateString(document.documentElement.lang) : '撮影日不明';
let timer;
export function toast(text, label, fn) {
  const t = $('#toast');
  t.replaceChildren(text, ...(fn ? [el('button', { type: 'button', textContent: label, onclick: () => { t.hidePopover(); fn(); } })] : []));
  if (t.matches(':popover-open')) t.hidePopover();
  // モーダルの外にある物は押せないので、開いている間はその中に置く
  (document.querySelector('dialog[open]') || document.body).append(t);
  t.showPopover();
  clearTimeout(timer);
  timer = setTimeout(() => t.matches(':popover-open') && t.hidePopover(), fn ? 7000 : 4000);
}
export function stages(host, list, now, go) {
  host.replaceChildren(...list.map(([key, label, n]) =>
    el('button', { type: 'button', ariaCurrent: String(key === now), onclick: () => go(key) }, label, el('span', { textContent: n }))));
}
