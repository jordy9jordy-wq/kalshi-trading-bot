// focus.js: click a thing and it grows to fill the page while the rest fades away. Back, Esc or the browser's own back button brings it back.
// What can be opened carries data-open="right" (one inside it: "right/why"); what has been opened carries data-sheet. draw(path) paints the page for a path such as
// ['right', 'why'], at once (no waiting), and may return the path it really shows when it does not know this one.
// Use buttons for what can be opened. Anything else needs tabindex="0", or the keyboard cannot reach it. focus.css needs --sf2 and --r.
// Motion: a page that carries data-moves on <html> decides itself (class "still" = no motion), as the terminal does; any other page follows the computer's own setting.
const root = document.documentElement, still = () => root.classList.contains('still') || !root.hasAttribute('data-moves') && matchMedia('(prefers-reduced-motion: reduce)').matches;
const plain = s => { try { return decodeURIComponent(s); } catch { return s; } }, split = s => s.split('/').filter(Boolean).map(plain), key = p => p.map(encodeURIComponent).join('/');
const read = () => split(location.hash.slice(1)), url = p => p.length ? '#' + key(p) : location.pathname + location.search;
const door = p => [...document.querySelectorAll('[data-open]')].find(e => key(split(e.dataset.open)) === key(p)), sheet = () => document.querySelector('[data-sheet]');

export function focus(draw) {
  let path = read(), deep = history.state?.deep || 0, run = null, going = false, named = null; const at = [];      // deep: how many steps back stay on this page; run: the motion under way; at: where each level was scrolled to
  history.scrollRestoration = 'manual';
  const name = e => { if (named) named.style.viewTransitionName = ''; named = e; if (e) e.style.viewTransitionName = 'focus'; };      // only one thing may carry the name
  const put = () => { const real = draw(path); if (Array.isArray(real) && key(real) !== key(path)) { path = real; history.replaceState(history.state, '', url(path)); } };
  function show(next) {
    const into = next.length > path.length, out = next.length < path.length, level = Math.min(path.length, next.length); if (into) at[path.length] = scrollY;
    const was = path, from = into ? door(next.slice(0, level + 1)) : out ? sheet() : null, move = from && !still() && document.startViewTransition; path = next;
    const change = () => {
      name(null); put(); const to = into ? sheet() : out ? door(was.slice(0, level + 1)) : null; scrollTo(0, out ? at[path.length] || 0 : 0);
      if (out && to) { const r = to.getBoundingClientRect(); if (r.top < 0 || r.bottom > innerHeight) to.scrollIntoView({ block: 'center' }); }      // the thing we come from is always in sight
      if (move) name(to); if (into || out || document.activeElement === document.body) (out ? to : sheet())?.focus({ preventScroll: true });
    };
    if (!move) { run = null; return change(); }
    name(from); const t = run = document.startViewTransition(change); t.ready.catch(() => {}); t.finished.catch(() => {}).then(() => { if (run === t) { run = null; name(null); } });
  }
  const open = p => { if (key(p) === key(path)) return; deep++; history.pushState({ deep }, '', url(p)); show(p); };
  const swap = p => { history.replaceState({ deep }, '', url(p)); show(p); };            // the one beside it, at the same level
  const back = () => { if (!path.length || going) return; if (deep) { going = true; setTimeout(() => { going = false; }, 400); return history.back(); } const p = path.slice(0, -1); history.replaceState({ deep: 0 }, '', url(p)); show(p); };
  addEventListener('popstate', e => { going = false; deep = e.state?.deep || 0; show(read()); });
  addEventListener('click', e => {
    if (run && e.target === document.documentElement) { run.skipTransition(); document.elementFromPoint(e.clientX, e.clientY)?.closest('button,a,[data-open],[data-back]')?.click(); return; }      // a click while it still moves counts too
    const b = e.target.closest?.('[data-open],[data-back]'), own = e.target.closest?.('a,button,input,select,textarea,label,summary'); if (!b || e.defaultPrevented || own && own !== b && b.contains(own)) return;
    if (b.hasAttribute('data-back')) back(); else open(split(b.dataset.open));
  });
  addEventListener('keydown', e => {
    if (e.defaultPrevented || e.target.closest?.('input,textarea,select,dialog,[contenteditable]')) return;
    if (e.key === 'Escape') back(); else if (e.key === 'Enter' && e.target.matches?.('[data-open]:not(a,button)')) open(split(e.target.dataset.open));
  });
  put(); return { open, swap, back, again: put, get path() { return path; } };
}
