// Says where on the screen a step has to be done, in places that the model can name: 0 to 1000 across and down.
const Hand = (() => {
  const { root, owner, placed, thumb } = RT, { controls, draw } = Probe;
  const KINDS = { click: 'click', dblclick: 'dblclick', rightclick: 'contextmenu', type: 'click', select: 'click', range: 'click', slide: 'click', drag: 'drag', drop: 'drop' };
  let W, H, scale;
  function screen(width, height, by) { [W, H, scale] = [width, height, by]; }
  const grid = (x, y) => [Math.round(x * scale * 1000 / W), Math.round(y * scale * 1000 / H)].map(v => Math.min(1000, Math.max(0, v)));
  const pixel = ([gx, gy]) => [(Math.min(Math.floor(gx * W / 1000), W - 1) + 0.5) / scale, (Math.min(Math.floor(gy * H / 1000), H - 1) + 0.5) / scale];
  const box = b => [...grid(b.left, b.top), ...grid(b.right, b.bottom)];
  const scrolls = el => { const s = getComputedStyle(el); return /auto|scroll/.test(s.overflowY + s.overflowX) && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1); };

  function clipped(el) {
    let { left, top, right, bottom } = el.getBoundingClientRect();
    for (let p = el; p && p !== root.parentElement; p = p.parentElement) {
      if (p !== el && getComputedStyle(p).overflow !== 'visible') { const b = p.getBoundingClientRect(); left = Math.max(left, b.left); top = Math.max(top, b.top); right = Math.min(right, b.left + p.clientLeft + p.clientWidth); bottom = Math.min(bottom, b.top + p.clientTop + p.clientHeight); }
      if (getComputedStyle(p).position === 'fixed') break;
    }
    return { left: Math.max(0, left), top: Math.max(0, top), right: Math.min(innerWidth, right), bottom: Math.min(innerHeight, bottom) };
  }
  function words(el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), range = document.createRange();
    while (walker.nextNode()) {
      if (!walker.currentNode.data.trim() || walker.currentNode.parentElement.closest('option')) continue;
      range.selectNodeContents(walker.currentNode);
      const b = range.getBoundingClientRect();
      if (b.width > 2 && b.height > 2) return b;
    }
    return null;
  }
  function spot(el, kind) {
    const real = el.getBoundingClientRect(), shown = real.width < 3 || real.height < 3 ? el.closest('label') || el : el, b = clipped(shown);
    if (b.right - b.left > 2 && b.bottom - b.top > 2) {
      const text = words(shown), points = [], mid = (b.top + b.bottom) / 2, wide = b.right - b.left > 240, full = shown.getBoundingClientRect();
      const whole = b.bottom - b.top > Math.min(full.height, 40) * 0.6;
      if (wide && text) points.push([(Math.max(text.left, b.left) + Math.min(text.right, b.right)) / 2, (text.top + text.bottom) / 2]);
      points.push([(b.left + b.right) / 2, mid]);
      if (text) points.push([(text.left + text.right) / 2, (text.top + text.bottom) / 2]);
      for (const fx of [0.25, 0.75, 0.1, 0.9]) for (const fy of [0.5, 0.25, 0.75]) points.push([b.left + fx * (b.right - b.left), b.top + fy * (b.bottom - b.top)]);
      if (whole) for (const [x, y] of points) {
        const g = grid(x, y), at = pixel(g), hit = document.elementFromPoint(...at);
        if (hit && owner(kind, hit) === el) return { grid: g, at, box: box(shown.getBoundingClientRect()) };
      }
    }
    for (let p = shown.parentElement; p && p !== root.parentElement; p = p.parentElement) {
      if (!scrolls(p)) continue;
      const v = clipped(p), e = shown.getBoundingClientRect(), y = (e.top + e.bottom) / 2, x = (e.left + e.right) / 2, tall = v.bottom - v.top, broad = v.right - v.left;
      if (tall < 20 || broad < 20) continue;
      const half = Math.min(e.height, 40) * 0.6;
      const down = e.top + half > v.bottom - 1 ? 1 : e.bottom - half < v.top + 1 ? -1 : 0, right = x > v.right ? 1 : x < v.left ? -1 : 0;
      if (!down && !right) continue;
      const moves = down ? (down > 0 ? p.scrollTop + p.clientHeight < p.scrollHeight - 1 : p.scrollTop > 0) : (right > 0 ? p.scrollLeft + p.clientWidth < p.scrollWidth - 1 : p.scrollLeft > 0);
      if (!moves) continue;
      const turn = { scroll: true, axis: down ? 'y' : 'x', ticks: (down ? -down : right) * Math.max(1, Math.floor(0.8 * (down ? tall : broad) / 120)) };
      const over = at => { let q = document.elementFromPoint(...at); while (q && q !== p && !scrolls(q)) q = q.parentElement; return q === p; };
      const now = RT.get().sys.pointer;
      for (const [fx, fy] of [[0.5, 0.5], [0.5, 0.3], [0.3, 0.7], [0.8, 0.8], [0.2, 0.2]]) {
        const g = grid(v.left + fx * broad, v.top + fy * tall), at = pixel(g);
        if (over(at)) return { ...turn, grid: g, at, over: !!now && over(now), box: box(v) };
      }
    }
    return null;
  }
  const LAID = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontStretch', 'letterSpacing', 'wordSpacing', 'lineHeight', 'textIndent', 'textAlign', 'textTransform', 'paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom', 'tabSize'];
  // Where the first and the last of some letters stand in a field. The field does not tell, so its text is laid out once more in a box of the same form.
  function letters(field, at, length) {
    const style = getComputedStyle(field), twin = document.createElement('div'), b = field.getBoundingClientRect(), range = document.createRange();
    twin.textContent = field.value;
    twin.style.cssText = `position:fixed;left:${b.left + field.clientLeft}px;top:${b.top + field.clientTop - field.scrollTop}px;width:${field.clientWidth}px;box-sizing:border-box;white-space:pre-wrap;overflow-wrap:break-word;visibility:hidden`;
    for (const name of LAID) twin.style[name] = style[name];
    document.body.append(twin);
    const ends = [at, at + length - 1].map(i => { range.setStart(twin.firstChild, i); range.setEnd(twin.firstChild, i + 1); return [...range.getClientRects()].at(-1); });
    twin.remove();
    return ends;
  }
  // Some words in a long text are chosen with a double click or by dragging over them, and what is typed takes their place.
  function rewrite(el, step, pieces) {
    const { old, text, at } = step.part, { value, selectionStart: from, selectionEnd: to } = el, on = document.activeElement === el, parts = pieces?.[text] || [text];
    const [before, after] = [step.value.slice(0, at), step.value.slice(at + text.length)], begun = i => parts.slice(0, i).join('');
    const typed = on && from === to ? parts.findIndex((_, i) => i > 0 && value === before + begun(i) + after && from === at + begun(i).length) : -1;
    if (typed > 0) return { kind: 'type', text: parts[typed], last: typed === parts.length - 1 };
    if (value !== before + old + after) return null;
    if (on && from === at && to === at + old.length) return { kind: 'type', text: parts[0], last: parts.length === 1 };
    const [first, end] = letters(el, at, old.length), v = clipped(el), middle = b => (b.top + b.bottom) / 2, down = middle(end) > v.bottom - 6 ? 1 : middle(first) < v.top + 6 ? -1 : 0;
    if (down) {
      const g = grid((v.left + v.right) / 2, (v.top + v.bottom) / 2), now = RT.get().sys.pointer, over = !!now && document.elementFromPoint(...now) === el;
      return { kind: 'scroll', axis: 'y', ticks: -down * Math.max(1, Math.floor(0.6 * (v.bottom - v.top) / 120)), grid: g, at: pixel(g), over, box: box(v) };
    }
    const whole = [...new Intl.Segmenter(undefined, { granularity: 'word' }).segment(value)].some(each => each.index === at && each.segment === old);
    if (whole && !(on && from !== to)) { const g = grid((first.left + end.right) / 2, middle(first)); return { kind: 'click', count: 2, grid: g, at: pixel(g), box: box({ left: first.left, top: first.top, right: end.right, bottom: first.bottom }), label: old }; }
    const [start, stop] = [grid(first.left, middle(first)), grid(end.right, middle(end))];
    return { kind: 'drag', from: start, start: pixel(start), grid: stop, at: pixel(stop), box: box(first), to: box(end), label: old };
  }
  const label = el => ((el.matches('select') ? el.selectedOptions[0]?.textContent : el.textContent).replace(/\s+/g, ' ').trim() || el.title || el.dataset.title || el.getAttribute('aria-label') || el.placeholder || '').slice(0, 60);
  const alike = (a, b) => a.op === b.op && a.call === b.call && String(a.value ?? '') === String(b.value ?? '');
  const live = step => controls(root).find(c => (step.op === 'drop' ? c.op === 'drop' && c.call === step.call : ['type', 'range', 'slide'].includes(step.op) ? c.op === step.op && c.call === step.call : alike(c, step)));

  function next(step, pieces) {
    const state = RT.get();
    if (step.op === 'key') return { kind: 'press', keys: step.keys, last: true };
    if (step.op === 'select' && state.sys.select) {
      const list = root.querySelector('.rt-list'), select = placed(state.sys.select), at = [...select.options].findIndex(o => o.value === step.value), line = list?.querySelector(`[data-option="${at}"]`);
      if (!line || state.sys.select.key !== step.call) return { kind: 'press', keys: 'escape' };
      const where = spot(line, 'click');
      return where && (where.scroll ? { kind: 'scroll', ...where } : { kind: 'click', ...where, label: label(line), last: true });
    }
    const found = live(step);
    if (!found) return null;
    const where = spot(found.el, KINDS[step.op]);
    if (!where) return null;
    if (where.scroll) return { kind: 'scroll', ...where };
    if (step.part) return rewrite(found.el, step, pieces);
    if (step.op === 'type') {
      const on = document.activeElement === found.el;
      const { value, selectionStart: from, selectionEnd: to } = found.el, parts = pieces?.[step.value] || [step.value];
      const typed = value && from === value.length && to === from ? parts.findIndex((_, i) => i > 0 && parts.slice(0, i).join('') === value) : -1;
      if (typed > 0) return { kind: 'type', text: parts[typed], last: typed === parts.length - 1 };
      if (!on) return { kind: 'click', ...where, label: label(found.el), count: value && !found.el.matches('textarea') && value !== step.value ? 3 : 1 };
      if (value && (from > 0 || to < value.length)) return { kind: 'press', keys: 'ctrl+a' };
      if (step.value === '') return { kind: 'press', keys: 'backspace', last: true };
      return { kind: 'type', text: parts[0], last: parts.length === 1 };
    }
    if (step.op === 'drop') {
      const from = controls(root).find(c => c.op === 'drag' && c.call === step.value), start = from && spot(from.el, 'drag');
      if (!start) return null;
      return start.scroll ? { kind: 'scroll', ...start } : { kind: 'drag', from: start.grid, start: start.at, grid: where.grid, at: where.at, box: start.box, to: where.box, label: `${label(from.el)} -> ${label(found.el).slice(0, 30)}`, last: true };
    }
    if (step.op === 'range') {
      const el = found.el, b = el.getBoundingClientRect(), w = thumb(), [min, max, unit] = [Number(el.min || 0), Number(el.max || 100), Number(el.step || 1)], upright = b.height > b.width;
      const place = v => { const part = (v - min) / (max - min || 1); return upright ? [(b.left + b.right) / 2, b.bottom - w / 2 - part * (b.height - w)] : [b.left + w / 2 + part * (b.width - w), (b.top + b.bottom) / 2]; };
      const value = ([x, y]) => { const part = Math.min(1, Math.max(0, upright ? 1 - (y - b.top - w / 2) / (b.height - w) : (x - b.left - w / 2) / (b.width - w))); return min + Math.round(part * (max - min) / unit) * unit; };
      const g = grid(...place(Number(step.value))), start = grid(...place(Number(el.value)));
      for (const by of [0, 1, -1, 2, -2]) {
        const near = upright ? [g[0], g[1] + by] : [g[0] + by, g[1]];
        if (Math.abs(value(pixel(near)) - Number(step.value)) < 1e-6) return { kind: 'drag', from: start, start: pixel(start), grid: near, at: pixel(near), box: box(b), label: `${el.value} -> ${step.value}`, last: true };
      }
      return null;
    }
    if (step.op === 'slide') {
      const b = found.el.getBoundingClientRect(), g = grid(b.left + step.value * b.width, (b.top + b.bottom) / 2);
      return { kind: 'click', grid: g, at: pixel(g), box: box(b), last: true };
    }
    return { kind: 'click', ...where, label: label(found.el), ...(step.op === 'dblclick' ? { count: 2 } : {}), ...(step.op === 'rightclick' ? { button: 'right' } : {}), last: step.op !== 'select' };
  }
  // Whether an input only puts away the menu or dialog that is open.
  function leaves(what) {
    if (what.kind === 'press') return what.keys === 'escape';
    const el = what.kind === 'click' ? owner('click', document.elementFromPoint(...what.at)) : null, box = el?.closest('[data-popup], [data-modal]');
    return !!el && (!box || Plan.told(el, box) || Plan.leaves({ el, call: el.dataset.onclick ?? '' }));
  }
  function visible(step) {
    if (step.op === 'key') return true;
    const found = live(step), where = found && spot(found.el, KINDS[step.op]);
    return !!where && !where.scroll;
  }
  function far(steps) {
    for (const step of steps) {
      const c = Plan.find(app, root, RT.get(), step), el = c && (c.op === 'drop' ? controls(root).find(d => d.op === 'drag' && d.call === c.value)?.el : c.el);
      if (!el) return false;
      const where = spot(el, KINDS[c.op]);
      if (where) return !!where.scroll;
    }
    return false;
  }
  const TURN = /week|month|year|day|date|offset|cursor|page/i, TURNS = /^([‹›<>«»←→◀▶⟨⟩\s]*|\d{1,3}|(next|prev|previous|today|back|forward)\b.*|[上下前后].*|今天|本周|本月)$/i, PLACE = /page|tab|view|section|screen|module|nav|route|panel|folder|categor/i;
  // What kind of step this is. A model is good at clicking what the request names and what is in sight, and bad at the others.
  function sort(step, asked) {
    if (step.op === 'key') return step.keys === 'escape' ? 'close' : 'shortcut';
    const found = live(step), where = found && spot(found.el, KINDS[step.op]);
    if (!where) return 'other';
    if (where.scroll) return 'scroll';
    const plain = { select: 'dropdown', range: 'slider', slide: 'slider', drop: 'drag', dblclick: found.el.closest('td') ? 'table cell' : 'double click', rightclick: 'right click', type: step.part ? 'long text' : 'field' }[step.op];
    if (plain) return plain;
    const state = RT.get(), page = draw(app, state), boxes = 'dialog, [data-popup], [data-modal]', open = page.querySelectorAll(boxes).length, same = controls(page).find(c => alike(c, step)), { el } = found;
    let next = state, more = 0;
    try { next = Plan.take(app, state, same); more = draw(app, next).querySelectorAll(boxes).length - open; } catch { }
    const turned = Object.keys(next.ui).filter(key => JSON.stringify(next.ui[key]) !== JSON.stringify(state.ui[key]));
    if (more) return more > 0 ? 'menu or dialog' : 'close';
    if (turned.some(key => TURN.test(key) && (turned.length === 1 && typeof next.ui[key] !== 'string' || TURNS.test(label(el))))) return 'date or page';
    if (turned.some(key => PLACE.test(key) && !/select|chosen|current.*id/i.test(key))) return 'tab or sidebar';
    if (el.closest('td')) return 'table cell';
    if (el.matches('[type=checkbox], [type=radio]')) return 'switch';
    const text = el.textContent.replace(/\s+/g, ' ').trim().toLowerCase();
    if (!/[\p{L}\p{N}]/u.test(text)) return 'icon';
    const names = [...asked.matchAll(/["'“「](.+?)["'”」]/g)].map(found => found[1].toLowerCase()).filter(name => name.length > 1);
    return names.some(name => text.includes(name) || text.length > 1 && name.includes(text)) ? 'named' : 'button';
  }
  // The states in which the list with the place of this step is scrolled to its start or its end, and the place can't be seen.
  function away(step) {
    const { el } = live(step) || {}, out = [];
    for (let p = el?.parentElement; p && p !== root.parentElement; p = p.parentElement) {
      if (!scrolls(p) || p.scrollHeight <= p.clientHeight + 1) continue;
      for (const top of [0, p.scrollHeight]) {
        p.scrollTop = top;
        const e = el.getBoundingClientRect(), v = clipped(p);
        if (e.bottom < v.top + 2 || e.top > v.bottom - 2) out.push(RT.get());
      }
      break;
    }
    return out;
  }
  const apart = ([x, y], b) => Math.hypot(Math.max(b[0] - x, 0, x - b[2]), Math.max(b[1] - y, 0, y - b[3])), close = (at, b) => apart(at, b) < 60;
  const seen = (found, kind) => found.map(c => ({ ...spot(c.el, kind), label: label(c.el) })).filter(where => where.at && !where.scroll);
  // Other fields into which a click can go by mistake, the nearest first.
  const fields = b => seen(controls(root).filter(c => c.op === 'type'), 'click').filter(where => apart(where.grid, b) >= 8).sort((x, y) => apart(x.grid, b) - apart(y.grid, b)).slice(0, 3).map(where => ({ kind: 'click', ...where }));
  // The place of a button without words, and those of the ones beside it. All of them say what they are for when the pointer rests on them.
  function hints(step) {
    const [here] = seen([live(step)], 'click'), told = c => c.op === 'click' && c.el.dataset.title && Plan.bare(c.el);
    if (!here || !told(live(step))) return null;
    const beside = seen(controls(root).filter(c => told(c) && c.call !== step.call), 'click').filter(where => apart(where.grid, here.box) >= 1 && apart(where.grid, here.box) < 60).sort((x, y) => apart(x.grid, here.box) - apart(y.grid, here.box));
    return { here: { kind: 'move', ...here }, beside: beside.slice(0, 2).map(where => ({ kind: 'move', ...where })) };
  }
  function idle(b, seed) {
    const out = [];
    for (const el of root.querySelectorAll('*')) {
      if (el.children.length || !el.textContent.trim() || el.matches('option')) continue;
      const v = clipped(el);
      if (v.right - v.left < 8 || v.bottom - v.top < 8) continue;
      const g = grid((v.left + v.right) / 2, (v.top + v.bottom) / 2), at = pixel(g);
      if (document.elementFromPoint(...at) === el && !owner('click', el) && !close(g, b)) out.push({ kind: 'click', grid: g, at, box: box(v), label: label(el) });
    }
    return out.map((what, i) => [(i + 1) * (seed + 7) % 101, what]).sort((a, b) => a[0] - b[0]).slice(0, 5).map(([, what]) => what);
  }
  return { screen, next, leaves, visible, far, spot, sort, away, close, idle, fields, hints, grid, pixel };
})();
