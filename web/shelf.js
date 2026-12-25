// 束の棚。日付の束はカレンダーに、同じ日の2つ目や、日付でない名前の束はその下に並べる
import { el } from '/common.js';
const LANG = document.documentElement.lang, DATE = /^\d{4}-\d{2}-\d{2}$/;
const at = d => new Date(d + 'T00:00');
export const title = b => {
  const m = b.name.match(/^(\d{4}-\d{2}-\d{2})(?:-(\d+))?$/);
  return m ? at(m[1]).toLocaleDateString(LANG, { month: 'numeric', day: 'numeric', weekday: 'short' }) + (m[2] ? ` その${m[2]}` : '') : b.name;
};

export function openShelf(box, batches, now, go) {
  const days = new Map(batches.filter(b => DATE.test(b.name)).map(b => [b.name, b])), others = batches.filter(b => !DATE.test(b.name));
  const months = [...new Set([...days.keys()].map(d => d.slice(0, 7)))].sort();
  let month = DATE.test(now.name) ? now.name.slice(0, 7) : months.at(-1);
  // 印: 開いていなければ点、途中までなら線、見終わったら暗く、赤い数は採用した枚数
  const frame = (b, ...kids) => {
    const state = b.done ? '見た' : b.seen ? `${b.seen}枚目まで見た` : 'まだ見ていない';
    const f = el('button', { type: 'button', className: `frame${b.done ? ' done' : b.seen ? '' : ' fresh'}`, ariaCurrent: String(b === now),
      ariaLabel: [title(b), `${b.n}枚`, b.took && `採用${b.took}枚`, state].filter(Boolean).join('、'), onclick: () => { box.close(); if (b !== now) go(b); } },
      ...(b.cover ? [el('img', { src: `/img/${b.cover}/480`, alt: '', decoding: 'async' })] : []), ...kids, ...(b.took ? [el('b', { textContent: b.took })] : []));
    if (b.seen && !b.done) { const u = el('u'); u.style.width = `${Math.max(6, 100 * b.seen / b.n)}%`; f.append(u); }
    return f;
  };
  const paint = () => {
    const head = el('header', {}, el('h2', { textContent: month ? at(month + '-01').toLocaleDateString(LANG, { year: 'numeric', month: 'long' }) : '束' })), out = [head];
    if (month) {
      const i = months.indexOf(month), [y, m] = month.split('-').map(Number), cal = el('div', { className: 'cal' });
      if (months.length > 1) head.append(...[['‹', -1, '前の月'], ['›', 1, '次の月']].map(([t, d, label]) =>
        el('button', { type: 'button', textContent: t, ariaLabel: label, disabled: !months[i + d], onclick: () => { month = months[i + d]; paint(); } })));
      for (let k = 0; k < 7; k++) cal.append(el('i', { textContent: new Date(2023, 0, 1 + k).toLocaleDateString(LANG, { weekday: 'narrow' }) }));   // 2023-01-01 は日曜
      for (let d = 1; d <= new Date(y, m, 0).getDate(); d++) {
        const b = days.get(`${month}-${String(d).padStart(2, '0')}`), c = b ? frame(b, el('em', { textContent: d })) : el('span', { textContent: d });
        if (d === 1) c.style.gridColumnStart = new Date(y, m - 1, 1).getDay() + 1;
        cal.append(c);
      }
      out.push(cal);
    }
    head.append(el('button', { type: 'button', textContent: '閉じる', onclick: () => box.close() }));
    if (others.length) out.push(el('h3', { textContent: 'そのほか' }), el('div', { className: 'others' },
      ...others.map(b => el('div', {}, frame(b), title(b), el('small', { textContent: `${b.n}枚` })))));
    box.replaceChildren(...out);
  };
  paint();
  box.onclick = e => { if (e.target === box) box.close(); };
  box.showModal();
}
