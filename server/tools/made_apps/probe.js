// Looks at an application from outside: what can be done on a screen, what a step would lead to, and what is wrong with the picture.
const Probe = (() => {
  const { root, clone, verb } = RT;
  const holder = document.createElement('template');
  const shown = el => el.outerHTML.replace(/ data-on(\w+)=/g, ' on$1=').replace(/<svg.*?<\/svg>|<img[^>]*>/gs, '<icon>').replace(/\s+/g, ' ').slice(0, 170);
  const field = el => el.matches(RT.TEXTUAL || 'textarea, input:not([type]), input[type=text], input[type=search], input[type=password], input[type=email], input[type=tel], input[type=url]');
  const usual = call => call.replace(/\b(act\.)?/, '').replace(/\s+/g, '').replace(/\b(?:window\.)?(?:event|e|ev)\.(?:client|page|offset|screen)[XY]\b/g, 'x').replace(/\bthis\.checked\b/g, 'checked').replace(/\((?:state|s)(?=[,)]),?/, '(').replace(/"/g, "'").replace(/;$/, '').replace(/,?(value|x|y|drag|checked|event|this\.value|event\.target\.value)(?=[,)])/g, '').replace(/\(,/, '(');
  const FRAME = /^(minimi[sz]e|maximi[sz]e|restore|close( window)?|最小化|最大化|还原|关闭(窗口)?|[_x×✕✖□❐—–-])$/i;
  const frame = el => !!el.closest('[data-frame]') || (el.matches('button, span, div, a') && (FRAME.test(el.title || el.dataset.title || '') || FRAME.test(el.textContent.trim()) || /\b(min|max|close|red|yellow|green)\b/.test(el.className)) && /title|win|frame|traffic|chrome/i.test(`${el.className} ${el.parentElement?.className} ${el.parentElement?.parentElement?.className}`));

  function draw(app, state) { holder.innerHTML = RT.html(app, state); RT.forms(holder.content); return holder.content; }
  // Nothing behind an open menu or dialog can be used.
  function front(page) {
    const box = page.querySelector('.rt-shade');
    if (box) return [box];
    const menus = page.querySelectorAll('[data-popup]'), dialogs = page.querySelectorAll('[data-modal]');
    return menus.length ? [...menus, ...page.querySelectorAll('[data-menubar]')] : dialogs.length ? [dialogs[dialogs.length - 1]] : [page];
  }
  function controls(page) {
    const out = [], seen = new Set();
    const add = (op, el, call, more = {}) => {
      const id = `${op}|${call}|${more.value ?? ''}`;
      if (seen.has(id)) return;
      seen.add(id);
      out.push({ op, call, ...more, el });
    };
    for (const part of front(page)) for (const el of part.querySelectorAll('*')) {
      if (el.closest(':disabled')) continue;
      const on = el.dataset;
      if (!on) continue;
      if (on.onclick !== undefined) add('click', el, on.onclick);
      if (on.ondblclick !== undefined) add('dblclick', el, on.ondblclick);
      if (on.oncontextmenu !== undefined) add('rightclick', el, on.oncontextmenu);
      if (on.onslide !== undefined) add('slide', el, on.onslide);
      if (on.drag !== undefined || on.ondragstart !== undefined) add('drag', el, RT.dragged(el, RT.app.state), { start: on.ondragstart });
      if (on.ondrop !== undefined) add('drop', el, on.ondrop);
      const typed = on.oninput ?? on.onchange;
      if (typed === undefined) continue;
      if (el.matches('select')) for (const option of el.options) add('select', el, typed, { value: option.value, chosen: option.hasAttribute('selected'), label: option.textContent.trim() });
      else if (el.matches('input[type=range]')) add('range', el, typed);
      else if (el.matches('input[type=checkbox], input[type=radio]')) add('click', el, typed);
      else if (field(el)) add('type', el, typed);
    }
    return out;
  }
  function menu(options, longest = 700) {
    const kinds = new Map();
    for (const c of options) {
      const id = `${c.op} ${c.op === 'drag' ? '' : verb(c.call)}${c.op === 'select' ? c.call : ''}`;
      if (!kinds.has(id)) kinds.set(id, []);
      kinds.get(id).push(c.op === 'select' ? c.value : c.op === 'drag' ? `'${c.call}'` : `${c.op} ${c.call.replace(/\b(event|x|y),\s*|,\s*(event|x|y)\b/g, '')}`);
    }
    return [...kinds].map(([id, all]) => {
      if (id.startsWith('select ')) return `select ${options.find(c => c.op === 'select' && id.endsWith(c.call)).call} = ${all.slice(0, 8).map(v => `'${v}'`).join(' | ')}`;
      return (id.startsWith('drag') ? 'drag ' : '') + all.slice(0, 2).join(', ') + (all.length > 2 ? ` … ${all.length} of these` : '');
    }).join('; ').slice(0, longest);
  }
  const at = { x: 420, y: 260 };
  // The state after one step, computed without drawing. `step` is { op, call, value }.
  function after(app, before, step, el) {
    const state = clone(before);
    state.sys ||= {};
    if (step.op === 'click') RT.run(app, state, step.call, { value: el?.value, checked: el ? !el.hasAttribute('checked') : undefined, ...at });
    else if (step.op === 'dblclick') {
      const outer = el?.closest('[data-onclick]');
      if (outer) RT.run(app, state, outer.dataset.onclick, at);
      RT.run(app, state, step.call, at);
    } else if (step.op === 'rightclick') RT.run(app, state, step.call, at);
    else if (step.op === 'type' || step.op === 'select' || step.op === 'range') RT.run(app, state, step.call, { value: String(step.value) });
    else if (step.op === 'slide') RT.run(app, state, step.call, { x: step.value, y: step.value });
    else if (step.op === 'drop') RT.run(app, state, step.call, { drag: step.value, start: step.start, x: 0.5, y: 0.5 });
    else if (step.op === 'key') RT.run(app, state, step.call, {});
    return clone(state);
  }
  const kept = state => JSON.stringify([state.data, state.ui]);
  const TYPED = { number: '12', date: '2025-12-24', time: '10:30', month: '2025-12', week: '2025-W51', 'datetime-local': '2025-12-24T10:30' }, SHAPES = [[/^-?\d+(\.\d+)?$/, '12'], [/^\d{4}-\d{2}-\d{2}$/, '2025-12-24'], [/^\d{2}:\d{2}$/, '10:30']];
  const sample = el => TYPED[el.dataset.kind] || (SHAPES.find(([shape]) => shape.test(el.getAttribute('value') || '')) || [0, 'Abc'])[1];

  const MENUS = /^(file|edit|view|insert|format|tools|window|help|文件|编辑|查看|视图|插入|格式|工具|窗口|帮助)(\s*\([A-Z]\))?$/i;
  const own_handler = el => ['onclick', 'ondblclick', 'oncontextmenu'].some(name => name in el.dataset);
  const unmarked = new Map(), plain = { checked: false };
  const better = new Set(), faulty = new Set();
  const selector = el => { const names = [...el.classList].filter(name => !/^(rt-|icon$|hover$|drop$|active$|selected$|open$)/.test(name)); return names.length ? `${names.map(name => `.${CSS.escape(name)}`).join('')}` : ''; };
  const named = el => { if (el === root || !el.parentElement) return ''; const name = selector(el); if (name) return name; const above = named(el.parentElement); return above && `${above} > :nth-child(${[...el.parentElement.children].indexOf(el) + 1})`; };
  function confined(el, down, limit) {
    const end = each => (down ? each.getBoundingClientRect().bottom : each.getBoundingClientRect().right), way = [];
    for (let p = el; p && p !== root; p = p.parentElement) way.push(p);
    const inside = way.findIndex(p => end(p) <= limit + 2), at = inside > 0 || inside === 0 && !down ? way[inside] : way.at(-1), name = named(at);
    if (!name) return '';
    if (!down) return `${name} { min-width: 0 !important; overflow-x: hidden !important; text-overflow: ellipsis; }${inside === 0 ? ` ${name} { white-space: nowrap; }` : ''}`;
    return `${name} { min-height: 0 !important; overflow-y: auto !important; }${inside < 0 ? ` ${name} { max-height: 100vh; }` : ''}`;
  }
  function parted(el, hit) {
    let common = el;
    while (common && !common.contains(hit)) common = common.parentElement;
    if (!common || common === hit) return '';
    const child = node => { while (node.parentElement !== common) node = node.parentElement; return node; }, mine = child(el), other = child(hit), a = mine.getBoundingClientRect(), b = other.getBoundingClientRect(), down = b.top > a.top + 4;
    if (!down && b.left <= a.left + 4) return '';
    const limit = down ? b.top : b.left, over = (down ? a.bottom : a.right) > limit + 2, name = named(mine), rest = named(other);
    if (!over) return confined(el, down, limit);
    return name && (down ? `${name} { flex: 1 1 0 !important; min-height: 0 !important; overflow-y: auto !important; }` : `${name} { min-width: 0 !important; overflow-x: hidden !important; text-overflow: ellipsis; }`) + (rest ? ` ${rest} { flex-shrink: 0; }` : '');
  }
  function audit() {
    const found = [], add = (kind, text) => { if (found.filter(f => f[0] === kind).length < 4) found.push([kind, text]); };
    const all = [...root.querySelectorAll('*')], [W, H] = [innerWidth, innerHeight];
    const mute = [];
    const layer = el => el.closest('[data-popup], .rt-list') || el.closest('[data-modal]') || root;
    const fronts = front(root).filter(el => el !== root), covered = el => fronts.length > 0 && !fronts.some(f => f.contains(el));
    const box = el => el.getBoundingClientRect();
    const scroller = el => { for (let p = el.parentElement; p && p !== root.parentElement; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowY + getComputedStyle(p).overflowX) && (p.scrollHeight > p.clientHeight + 1 || p.scrollWidth > p.clientWidth + 1)) return p; return null; };
    const on_click = el => el.dataset.onclick !== undefined || el.matches('button[data-ondblclick], input[data-oninput], select[data-onchange]');
    const reached = (el, b) => {
      const inner = el.matches('button, input, select') ? [] : [...el.children].slice(0, 6).map(box), spots = [[0.5, 0.5], [0.1, 0.5], [0.9, 0.5], [0.5, 0.15], [0.5, 0.85], [0.03, 0.1]];
      let seen = 0;
      for (const r of [b, ...inner]) for (const [fx, fy] of spots) {
        const x = r.left + fx * r.width, y = r.top + fy * r.height;
        if (x < 0 || y < 0 || x >= W || y >= H) continue;
        seen++;
        const hit = document.elementFromPoint(x, y);
        if (hit && (el.contains(hit) || hit.closest('label')?.control === el)) return true;
      }
      return !seen || !!scroller(el);
    };
    for (const dialog of root.querySelectorAll('[data-modal]')) {
      let inner = dialog;
      while (inner.children.length === 1 && box(inner).width > 0.9 * W) inner = inner.children[0];
      const b = box(inner);
      if (inner === dialog || b.width > 0.8 * W || b.height > 0.85 * H || b.width < 40) continue;
      if (Math.abs((b.left + b.right) / 2 - W / 2) > 0.2 * W || Math.abs((b.top + b.bottom) / 2 - H / 2) > 0.25 * H) add('place', `the dialog lies at the edge of the screen and not in its middle: ${shown(inner).slice(0, 110)}`);
    }
    for (const el of all.filter(el => /(^|\s|-)(side-?(bar|nav|menu|panel)|nav-?(pane|panel|rail))(\s|$)/i.test(el.getAttribute('class') || '') || el.matches('aside'))) {
      const b = box(el), next = el.nextElementSibling && box(el.nextElementSibling);
      if (next && b.width > 60 && b.width < 0.45 * W && b.height > 40 && next.width > b.width && next.top >= b.bottom - 2) add('place', `the sidebar stands above the content and not beside it, what holds both needs display:flex: ${shown(el).slice(0, 90)}`);
    }
    for (const el of all) {
      const names = [...el.children].filter(each => MENUS.test(each.textContent.trim())).map(box);
      if (names.length >= 3 && !el.closest('[data-popup]') && names.every((b, i) => !i || b.top >= names[i - 1].bottom - 2)) add('place', `the menus of the menu bar stand under each other, they belong side by side in one row: ${shown(el).slice(0, 90)}`);
    }
    for (const el of all) {
      const parts = [...el.children].filter(each => !/[\p{L}\p{N}]{2}/u.test(each.textContent)), named = [el, ...parts].map(each => each.getAttribute('class') || '').join(' ');
      const knobs = parts.map(box).filter(b => b.width > 5 && b.width < 34 && b.height > 5 && b.height < 34 && b.top < 120);
      if (knobs.length === 3 && /(^|[\s_-])(window|traffic|close|min|max|minimi[sz]e|maximi[sz]e)([\s_-]|$)/i.test(named) && knobs.every((b, i) => !i || b.top >= knobs[i - 1].bottom - 2)) add('place', `the buttons of the window stand under each other, they belong side by side in one row: ${shown(el).slice(0, 90)}`);
    }
    for (const table of root.querySelectorAll('table')) {
      const cells = row => [...row.cells].reduce((sum, cell) => sum + cell.colSpan, 0), head = table.tHead?.rows[0], rows = [...(table.tBodies[0]?.rows || [])].map(cells);
      if (head && rows.length > 2 && rows.every(n => n !== cells(head)) && rows[1] === rows[2]) add('place', `the head of the table has ${cells(head)} cells, but its rows have ${rows[1]}, so the headings stand over the wrong columns`);
    }
    const rowsOf = [...root.querySelectorAll('table')].map(table => [table.tHead?.rows[0], [...(table.tBodies[0]?.rows || [])]]);
    for (const el of all.filter(el => !el.closest('table') && el.children.length > 3 && /(^|[\s_-])(head|header|thead|th|cols?|columns)([\s_-]|$)/i.test(el.getAttribute('class') || ''))) {
      for (const next of [el.nextElementSibling, el.nextElementSibling?.firstElementChild]) if (next && [...next.children].slice(0, 3).every(row => row.children.length === el.children.length) && next.children.length > 2) { rowsOf.push([el, [...next.children]]); break; }
    }
    for (const [head, rows] of rowsOf) {
      const row = rows.find(row => box(row).width > 0 && box(row).height > 0), names = [...(head?.cells || head?.children || [])].map(box), cells = [...(row?.cells || row?.children || [])].map(box);
      if (names.length < 3 || names.length !== cells.length || !names.every(b => b.width > 0)) continue;
      const off = names.filter((b, i) => Math.min(Math.abs(b.left - cells[i].left), Math.abs(b.right - cells[i].right), Math.abs(b.left + b.right - cells[i].left - cells[i].right) / 2) > 30);
      if (off.length * 2 < names.length) continue;
      add('place', `the headings do not stand over their columns, for ${off.length} of ${names.length} the cells below are elsewhere: ${shown(head).slice(0, 90)}`);
      if (head.matches('tr')) better.add('table thead { display: table-header-group; } table tbody { display: table-row-group; } table tr { display: table-row; } table th, table td { display: table-cell; }');
    }
    for (const el of root.querySelectorAll('[data-modal]')) {
      const b = box(el), a = Number(getComputedStyle(el).backgroundColor.match(/[\d.]+/g)[3] ?? 1), size = b.width * b.height, inside = [...root.querySelectorAll('[data-frame]')].some(f => { const o = box(f); return b.left >= o.left - 10 && b.right <= o.right + 10 && b.bottom <= o.bottom + 10 && size > 0.8 * o.width * o.height; });
      if (a > 0.1 && a < 0.95 && size > 0.2 * W * H && size < 0.96 * W * H && !inside) add('shade', `the shade behind the dialog covers only a part of the screen, it needs position:fixed and inset:0: ${shown(el).slice(0, 90)}`);
    }
    for (const el of root.querySelectorAll('[data-frame]')) {
      const b = box(el);
      if (b.width > 0.4 * W && b.height > 0.4 * H && (b.bottom > H + 8 || b.right > W + 8 || b.left < -8 || b.top < -8)) add('place', `the window of the application sticks out of the screen, which is ${W}x${H}, or has been pushed down by what stands before it: ${shown(el).slice(0, 90)}`);
      if (b.height > 0.5 * H && /title|caption|header/i.test(el.className) && !el.querySelector('table, input, [data-scroll]')) add('place', `the title bar fills the screen: ${shown(el).slice(0, 90)}`);
    }
    const rows = new Map(), boxes = new Map();
    for (const el of all) {
      if (covered(el) || el.closest('[data-popup], select, svg')) continue;
      const text = el.textContent.replace(/\s+/g, ' ').trim(), b = box(el);
      if (b.width < 3 || b.height < 3) continue;
      if (text.length > 20 && text.length < 300 && (el.matches('tr') || own_handler(el))) { const id = `${el.tagName}.${el.className}|${text}`; rows.set(id, (rows.get(id) || 0) + 1); }
      const style = getComputedStyle(el);
      if (!text && !el.children.length && b.width > 56 && b.height > 56 && style.backgroundImage === 'none' && !el.matches('input, textarea, img, svg, td, th') && !/cell|day|slot|hour|col|zone|drop|canvas/i.test(el.className)) { const id = el.getAttribute('class') || el.tagName; boxes.set(id, (boxes.get(id) || 0) + 1); }
    }
    if (all.filter(el => el.matches('img') && el.complete && !el.naturalWidth).length) add('blank', 'pictures cannot be shown, the text in src is not a valid picture');
    const twice = [...rows].filter(([, n]) => n > 1);
    if (twice.length >= 4) add('twice', `the same ${twice.length} entries stand on this screen twice, such as "${twice[0][0].split('|').slice(1).join('|').slice(0, 60)}". Show every list only once`);
    for (const [name, n] of boxes) if (n >= 4) add('blank', `${n} pictures or tiles with the class "${name}" are empty boxes. Draw something in them with gradients, shapes, text or a large icon`);
    if (!plain.checked) {
      plain.checked = true;
      const seen = new Set(), mark = b => { for (let x = Math.max(0, b.left); x < Math.min(W, b.right); x += W / 24) for (let y = Math.max(0, b.top); y < Math.min(H, b.bottom); y += H / 16) seen.add(`${Math.floor(x * 24 / W)}/${Math.floor(y * 16 / H)}`); };
      const frames = [...root.querySelectorAll('[data-frame]')].map(box).filter(b => b.width > 0.4 * W && b.height > 0.4 * H), page = frames[0] || { left: 0, top: 0, right: W, bottom: H, width: W, height: H };
      const filled = all.filter(el => [...el.childNodes].some(node => node.nodeType === 3 && node.data.trim()) || el.matches('input, select, textarea, img, svg')).map(el => [el, box(el)]);
      for (const [, b] of filled) mark(b);
      const shine = el => { const [r, g, b, a = 1] = getComputedStyle(el).backgroundColor.match(/[\d.]+/g).map(Number); return a > 0.9 ? (r + g + b) / 765 : null; };
      for (const el of all) {
        const b = box(el), own = shine(el);
        if (own === null || b.width * b.height < 0.25 * W * H || [el, ...el.querySelectorAll('*')].some(each => getComputedStyle(each).backgroundImage !== 'none')) continue;
        if (filled.some(([each, o]) => el.contains(each) && o.top < H && o.bottom > 0 && o.left < W && o.right > 0)) continue;
        let p = el.parentElement;
        while (p && shine(p) === null) p = p.parentElement;
        if (p && Math.abs(shine(p) - own) > 0.35) add('blank', `the largest part of the window is an empty box: ${shown(el).slice(0, 90)}. Draw in it what it is for, with gradients, shapes, text or an SVG`);
      }
      const share = seen.size / (384 * page.width * page.height / (W * H));
      if (share < 0.16) add('empty', `only ${Math.round(share * 100)} % of the window have any content, the main content cannot be seen`);
      const known = new Set([...document.styleSheets].flatMap(sheet => [...sheet.cssRules]).flatMap(rule => [...(rule.cssText.match(/\.-?[A-Za-z_][\w-]*/g) || [])].map(name => name.slice(1))));
      const classes = [...new Set(all.filter(el => !el.closest('svg') && typeof el.className === 'string').flatMap(el => [...el.classList]))].filter(name => !/^(icon|rt-.*|hover|drop)$/.test(name)), bare = classes.filter(name => !known.has(name));
      const loose = all.find(el => el.children.length > 2 && el.classList.length && !el.closest('svg') && [...el.classList].every(name => bare.includes(name)) && !el.getAttribute('style') && [...el.parentElement.children].filter(each => each.classList[0] === el.classList[0]).length > 3
        && [...el.children].map(box).every((b, i, parts) => b.height > 3 && (!i || b.top >= parts[i - 1].bottom - 2)));
      if (loose) add('style', `the entries of the list have no layout, so their parts stand under each other. No rule in the CSS is for the class "${loose.classList[0]}": ${shown(loose).slice(0, 90)}`);
      if (classes.length > 5 && bare.length > 0.4 * classes.length) add('style', `${bare.length} of ${classes.length} classes have no rule in the CSS, so the page is mostly bare text. Write rules for: ${bare.slice(0, 30).join(', ')}`);
    }
    for (const el of all) {
      const style = getComputedStyle(el), b = box(el);
      if (b.width === 0 || b.height === 0 || style.visibility === 'hidden') continue;
      const own = ['onclick', 'ondblclick', 'oncontextmenu', 'onslide', 'oninput', 'onchange', 'drag', 'ondragstart'].some(name => name in el.dataset);
      const inside = el.closest('[data-onclick], [data-ondblclick], [data-oncontextmenu], [data-onslide], [data-drag], [data-option], label') || el.querySelector('[data-onclick], [data-ondblclick], [data-oninput], [data-onchange]');
      if (!own && !inside && !el.closest(':disabled, [class*=disabled], th, .rt-off') && !frame(el) && (el.textContent.trim().length > 2 || el.querySelector('.icon')) && (el.matches('a, [role=button], summary') || style.cursor === 'pointer' && getComputedStyle(el.parentElement).cursor !== 'pointer')) mute.push(el);
      if (el.matches('input, textarea, select') && !own && !el.disabled && !el.readOnly) add('dead', `what is typed or chosen here is not kept in the state, oninput or onchange is missing: ${shown(el)}`);
      if (own && !el.closest('.rt-list') && !scroller(el) && (b.right < 4 || b.bottom < 4 || b.left > W - 4 || b.top > H - 4)) add('outside', `lies outside the visible area: ${shown(el)}`);
      if (on_click(el) && b.width > 3 && b.height > 3 && !covered(el) && !el.closest(':disabled, .rt-list') && !(root.querySelector('[data-popup]') && el.closest('[data-menubar]')) && !reached(el, b)) add('dead', `cannot be clicked, because something else lies over it or it has pointer-events:none: ${shown(el)}`);
      if (own && b.width > 12 && !covered(el) && !el.closest('.rt-list') && !scroller(el)) {
        let [left, right, by] = [b.left, b.right, null];
        for (let p = el.parentElement; p && p !== root.parentElement && getComputedStyle(p).position !== 'fixed'; p = p.parentElement) if (getComputedStyle(p).overflowX !== 'visible') { const o = box(p); if (o.right < right || o.left > left) by = p; [left, right] = [Math.max(left, o.left), Math.min(right, o.right)]; }
        if (by && right > left && right - left < 0.75 * b.width) add('cut', `only a part of ${shown(el).slice(0, 90)} can be seen, because it sticks out of ${shown(by).slice(0, 70)}`);
      }
      if (own && b.height > 16 && el.matches('button, input, select, a') && !covered(el) && !el.closest('.rt-list') && !scroller(el)) for (const y of [b.top + 0.22 * b.height, b.bottom - 0.22 * b.height]) {
        const hit = document.elementFromPoint((b.left + b.right) / 2, y);
        if (hit && !el.contains(hit) && !hit.contains(el) && layer(hit) === layer(el) && better.add(parted(el, hit))) add('overlap', `a part of ${shown(el).slice(0, 90)} lies under ${shown(hit).slice(0, 90)}`);
      }
      for (const { name } of el.attributes) if (/^on/.test(name)) add('handler', `the event ${name} is not supported: ${shown(el)}`);
      if (el.matches('canvas, video, audio, iframe, details, object, embed, input[type=color], input[type=file]')) add('forbidden', `is not allowed: ${shown(el)}`);
      if (/url\(["']?http/.test(style.backgroundImage) || el.matches('img:not(.icon)') && !/^data:/.test(el.getAttribute('src') || '')) add('forbidden', `loads an external picture: ${shown(el)}`);
    }
    for (const [silent, most] of [[mute, 3], [all.filter(el => el.matches('.rt-off') && !covered(el)), 8]]) {
      const kinds = new Set(silent.map(el => el.textContent.trim().slice(0, 30) || shown(el)));
      if (kinds.size > most) add('dead', `${kinds.size} things look like controls but have no function, such as ${silent.slice(0, 6).map(el => shown(el).slice(0, 90)).join(' and ')}`);
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), range = document.createRange();
    const texts = [];
    let small = 0, count = 0;
    while (walker.nextNode()) {
      const node = walker.currentNode, el = node.parentElement, text = node.data.trim();
      if (!text || el.closest('option, style, select')) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || Number(style.opacity) < 0.05) continue;
      range.selectNodeContents(node);
      const rects = [...range.getClientRects()].filter(r => r.width > 1 && r.height > 1);
      if (!rects.length) continue;
      count++;
      if (parseFloat(style.fontSize) < 10) small++;
      let hidden = false, cut = null, dots = false;
      const clip = { left: 0, top: 0, right: W, bottom: H };
      for (let p = el; p && p !== root; p = p.parentElement) {
        const s = getComputedStyle(p), b = box(p);
        if (s.textOverflow === 'ellipsis' && s.overflowX !== 'visible') dots = true;
        if (s.display === 'inline' || s.overflowX === 'visible' && s.overflowY === 'visible') { if (s.position === 'fixed') break; continue; }
        const scrolls = /auto|scroll/.test(s.overflowY + s.overflowX);
        Object.assign(clip, { left: Math.max(clip.left, b.left), top: Math.max(clip.top, b.top), right: Math.min(clip.right, b.right), bottom: Math.min(clip.bottom, b.bottom) });
        for (const r of rects) {
          if (r.bottom <= b.top + 1 || r.top >= b.bottom - 1 || r.right <= b.left + 1 || r.left >= b.right - 1) hidden = true;
          else if (!scrolls && !dots && (r.right > b.right + 2 || r.left < b.left - 2 || r.bottom > b.bottom + 4 || r.top < b.top - 4)) cut = p;
        }
        if (s.position === 'fixed') break;
      }
      if (hidden) continue;
      if (covered(el)) continue;
      const lines = new Set(rects.map(r => Math.round(r.top))).size;
      if (lines > 1 && text.length < 16 && lines >= text.length * 0.6 && better.add(named(el) && `${named(el)} { white-space: nowrap; }`)) add('wrap', `the text "${text}" is squeezed to one or two characters in a line, its place is too narrow: ${shown(el).slice(0, 90)}`);
      if (lines >= 4 && text.length <= lines * (/[\u3400-\u9fff]/.test(text) ? 3 : 8) && !/vertical/.test(style.writingMode)) add('wrap', `the text "${text.slice(0, 60)}" is squeezed to a word in a line, its place is too narrow: ${shown(el).slice(0, 90)}`);
      const r = rects[0], label = el.closest('button, th, [data-menubar] *, .tab, [role=tab]');
      if (cut) {
        const o = box(cut), name = selector(cut);
        if (name) better.add(rects.some(r => r.bottom > o.bottom + 4 || r.top < o.top - 4) ? `${name} { overflow-y: auto; }` : cut === el ? `${name} { white-space: nowrap; text-overflow: ellipsis; }` : `${name} { overflow-x: auto; }`);
        add('cut', `the text "${text.slice(0, 50)}" is cut off by ${shown(cut).slice(0, 90)}`);
      }
      if (dots && label && el.scrollWidth > el.clientWidth + 1) add('cut', `the label "${text.slice(0, 50)}" does not fit into ${shown(label).slice(0, 90)}`);
      if (r.right > W + 2 || r.left < -2 || r.bottom > H + 2 || r.top < -2) {
        if (scroller(el)) continue;
        if (r.bottom > H + 2 || r.right > W + 2) better.add(confined(el, r.bottom > H + 2, r.bottom > H + 2 ? H : W));
        add('outside', `the text "${text.slice(0, 50)}" lies outside the visible area`);
        continue;
      }
      if (label && el.closest('button') && rects.length > 1 && text.length < 30 && rects[1].top > rects[0].top + 4 && [...el.closest('button').children].length === 0) add('wrap', `the label "${text.slice(0, 50)}" breaks into two lines: ${shown(label).slice(0, 90)}`);
      const v = { left: Math.max(r.left, clip.left), right: Math.min(r.right, clip.right), top: Math.max(r.top, clip.top), bottom: Math.min(r.bottom, clip.bottom) }, high = v.bottom - v.top;
      if (high < 0.5 * r.height || v.right - v.left < 7) continue;
      const middle = (v.top + v.bottom) / 2, steps = Math.min(10, Math.ceil((v.right - v.left) / 14)), points = [...Array(steps + 1).keys()].map(i => [v.left + 3 + (v.right - v.left - 6) * i / steps, middle]);
      for (const [px, py] of [...points, [(v.left + v.right) / 2, v.top + 0.3 * high], [(v.left + v.right) / 2, v.bottom - 0.3 * high]]) {
        const hit = document.elementFromPoint(px, py);
        if (!hit || hit === el || el.contains(hit) || hit.contains(el) || layer(hit) !== layer(el) || hit.closest('.rt-list')) continue;
        if (/sticky/.test(getComputedStyle(hit).position)) continue;
        let over = hit;
        while (over !== root && !over.contains(el) && !/fixed|absolute/.test(getComputedStyle(over).position)) over = over.parentElement;
        const window = over.closest('[data-frame]') || over.querySelector('[data-frame]');
        if (window && box(window).width > 0.3 * W) continue;
        if (over !== root && !over.contains(el) && over.className) unmarked.set(over.getAttribute('class'), box(over).width * box(over).height > 0.85 * W * H ? 'modal' : 'popup');
        if (over !== root && !over.contains(el)) add('layer', `covers the text "${text.slice(0, 30)}". If it is a menu or popover that has just opened, it needs data-popup, and the covering element of an open dialog needs data-modal. If not, it is in the wrong place: ${shown(over).slice(0, 110)}`);
        else {
          better.add(parted(el, hit));
          add('overlap', `the text "${text.slice(0, 50)}" is covered by ${shown(hit).slice(0, 110)}`);
        }
        break;
      }
      if (/(^|[^\w'"])(undefined|NaN|\[object \w+\])($|[^\w'"])/.test(text) && !el.closest('pre, code, textarea, [class*=code], [class*=editor], [class*=console], [class*=terminal]')) add('lost', `the screen shows "${text.slice(0, 60)}", because view uses something that is not in the state: ${shown(el).slice(0, 90)}`);
      texts.push([el, style, text]);
    }
    const light = color => { const [r, g, b, a = 1] = color.match(/[\d.]+/g).map(Number); return [[r, g, b].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }), a]; };
    for (const [el, style, text] of texts) {
      let back = null;
      for (let p = el; p; p = p.parentElement) {
        const s = getComputedStyle(p);
        if (s.backgroundImage !== 'none') { back = undefined; break; }
        const [, a] = light(s.backgroundColor);
        if (a > 0.9) { back = s.backgroundColor; break; }
        if (a > 0.05) { back = undefined; break; }
      }
      if (back === undefined || el.closest(':disabled, .disabled')) continue;
      const lum = ([[r, g, b]]) => 0.2126 * r + 0.7152 * g + 0.0722 * b, [p, q] = [lum(light(style.color)), lum(light(back || 'rgb(255,255,255)'))].sort((a, b) => b - a);
      if ((p + 0.05) / (q + 0.05) < 1.7 && selector(el)) better.add(`${selector(el)} { color: ${lum(light(back || 'rgb(255,255,255)')) > 0.3 ? '#222' : '#eee'}; }`);
      if ((p + 0.05) / (q + 0.05) < 1.7) add('contrast', `the text "${text.slice(0, 50)}" can hardly be read: ${style.color} on ${back || 'white'}`);
    }
    if (small > 5) add('small', `${small} texts are smaller than 10 px`);
    if (count < 25 && !fronts.length) add('empty', `the screen shows only ${count} pieces of text`);
    if (root.scrollWidth > root.clientWidth + 2) add('wide', `the page is ${root.scrollWidth} px wide, but only ${root.clientWidth} px are visible`);
    return found;
  }

  function strange(value, path = 'state', out = []) {
    if (value && typeof value === 'object') {
      if (!Array.isArray(value) && Object.getPrototypeOf(value) !== Object.prototype) out.push(`${path} is a ${value.constructor?.name}, but only plain objects, arrays, text, numbers, true, false and null can be kept`);
      else for (const [key, inner] of Object.entries(value)) strange(inner, `${path}.${key}`, out);
    } else if (typeof value === 'function' || Number.isNaN(value)) out.push(`${path} is ${typeof value === 'function' ? 'a function' : 'not a number'}`);
    return out.slice(0, 3);
  }

  function late(app, { state, call }) {
    const kinds = {}, works = from => {
      const c = controls(draw(app, from)).find(c => verb(c.call) === verb(call) && c.op !== 'drag');
      try { return !!c && kept(after(app, from, { op: c.op, call: c.call, value: c.value ?? 'Abc' }, c.el)) !== kept(from); } catch { return false; }
    };
    const value = c => (c.op === 'type' ? (sample(c.el) !== 'Abc' ? sample(c.el) : /number|amount|price|qty|count|age/i.test(shown(c.el)) ? '12' : 'Abc') : c.op === 'range' ? c.el.getAttribute('max') ?? 100 : c.value);
    let filled = state;
    for (const c of controls(draw(app, state))) {
      if (['drag', 'drop', 'slide'].includes(c.op) || verb(c.call) === verb(call)) continue;
      try {
        if (['type', 'select', 'range'].includes(c.op)) { if (!c.chosen) filled = after(app, filled, { op: c.op, call: c.call, value: value(c) }, c.el); draw(app, state); continue; }
        const name = `${c.op} ${verb(c.call)}`;
        kinds[name] = (kinds[name] || 0) + 1;
        if (kinds[name] <= 2 && works(after(app, state, c, c.el))) return true;
        draw(app, state);
      } catch { continue; }
    }
    return works(filled);
  }

  function explore(limit, seconds) {
    const app = RT.app, begun = performance.now(), first = RT.initial, problems = [], tried = {}, screens = [], known = new Set();
    const told = new Set();
    const note = (kind, text, where = '') => {
      const id = `${kind} ${text.replace(/>[^<]*</g, '><').replace(/'[^']*'|"[^"]*"|\d+/g, '#')}`;
      if (told.has(id) || problems.filter(p => p[0] === kind).length >= 6) return;
      told.add(id);
      problems.push([kind, where ? `${where}: ${text}` : text]);
    };
    const sign = page => [...new Set(controls(page).map(c => (c.op === 'drag' ? 'drag' : `${c.op}:${verb(c.call)}`)))].sort().join(' ') + `|${page.querySelectorAll('[data-popup]').length}|${page.querySelectorAll('[data-modal]').length}`;
    const queue = [{ state: first, way: [], by: '' }];
    for (const odd of strange(RT.make().state)) note('state', odd);
    for (const name of ['data', 'ui']) if (typeof first[name] !== 'object' || first[name] === null) note('state', `state.${name} is missing`);
    for (const name of Object.keys(first)) if (!['data', 'ui'].includes(name)) note('state', `state has only the parts data and ui, so state.${name} has to be in one of them`);
    while (queue.length && performance.now() - begun < seconds * 1000) {
      const { state, way, by } = queue.shift(), where = way.length ? `after ${way.join(', then ')}` : 'on the first screen';
      let page;
      try { page = draw(app, state); } catch (error) { faulty.add(by); note('error', `view(s) fails: ${RT.tell(error)}`, where); continue; }
      const id = sign(page);
      if (known.has(id)) continue;
      known.add(id);
      if (RT.html(app, state) !== RT.html(RT.make(), state)) note('state', 'the page is not made from the state alone: a variable outside the state has changed', where);
      if (screens.length < limit) {
        RT.errors.length = 0;
        RT.set(state);
        for (const [kind, text] of audit()) if (kind !== 'empty' || !way.length) note(kind, text, where);
        for (const text of RT.errors) note('error', text, where);
        page = draw(app, state);
        screens.push({ state: clone(state), way, id, has: menu(controls(page)), open: !!page.querySelector('[data-popup], [data-modal]') });
      }
      if (!way.length && !controls(page).length) {
        const over = front(page)[0];
        note('modal', over === page ? 'nothing on the first screen can be used' : `nothing on the first screen can be used, because this lies over everything: ${shown(over)}. data-modal and data-popup belong only to dialogs and menus that are open, which must not be in the HTML otherwise`);
      }
      const over = '[data-popup], [data-modal]', open = page.querySelectorAll(over);
      if (open.length && !page.querySelector('.rt-shade')) {
        const example = shown(open[open.length - 1]);
        try { if (draw(app, after(app, state, { op: 'key', call: 'dismiss()' })).querySelectorAll(over).length >= open.length) note('modal', `act.dismiss(s) does not close this, although a click outside of it and the Escape key have to: ${example}`, where); } catch { /* noted when it is tried */ }
        page = draw(app, state);
      }
      const options = controls(page), dragged = options.filter(c => c.op === 'drag');
      for (const c of options) {
        if (c.op === 'drag' || c.op === 'select' && c.chosen) continue;
        if (/^stop/.test(verb(c.call))) continue;
        const name = `${c.op} ${verb(c.call)}`, tally = tried[name] ||= { tries: 0, works: 0, example: shown(c.el), state, call: c.call, drawn: frame(c.el) };
        if (tally.tries >= 6 && tally.works || tally.tries >= 14) continue;
        const step = { op: c.op, call: c.call, value: c.op === 'type' ? sample(c.el) : c.op === 'drop' ? dragged[tally.tries % (dragged.length || 1)]?.call : c.op === 'slide' ? [0.2, 0.8][tally.tries % 2] : c.op === 'range' ? c.el.getAttribute(tally.tries % 2 ? 'min' : 'max') ?? (tally.tries % 2 ? 0 : 100) : c.value };
        if (c.op === 'drop' && !dragged.length) continue;
        if (c.op === 'drop') step.start = dragged[tally.tries % dragged.length].start;
        tally.tries++;
        let next;
        try { next = after(app, state, step, c.el); } catch (error) { faulty.add(name); note('error', `${step.op} on ${shown(c.el)}: ${RT.tell(error)}`, where); tally.works++; continue; }
        if (kept(next) === kept(state)) continue;
        tally.works++;
        if (c.op === 'select') {
          try { if (RT.html(app, next) === RT.html(app, state)) note('choice', `nothing shows what has been chosen, the option needs \`selected\` when the state says so: ${shown(c.el)}`); } catch { /* noted when the page is drawn */ }
          page = draw(app, state);
        }
        if (c.op === 'type') {
          try {
            const was = c.el.defaultValue, now = [...draw(app, next).querySelectorAll('[data-oninput], [data-onchange]')].filter(el => (el.dataset.oninput ?? el.dataset.onchange) === c.call).map(el => el.defaultValue);
            if (now.length && !now.includes(step.value) && !now.includes(was)) note('typing', `the typed text does not stay in the field, its value has to come from the state: ${shown(c.el)}`);
          } catch (error) { note('error', `view(s) fails after typing into ${shown(c.el)}: ${RT.tell(error)}`); }
          page = draw(app, state);
        }
        if (way.length < 4 && queue.length < 400) queue.push({ state: next, way: [...way, `${c.op} ${c.call}${c.op === 'select' ? ` = ${c.value}` : ''}`], by: name });
      }
    }
    if (Object.keys(tried).length < 8) note('few', `only ${Object.keys(tried).length} different things can be done in the whole application, it needs at least twelve`);
    for (const [name, tally] of Object.entries(tried)) if (!tally.works && !tally.drawn && !late(app, tally)) { faulty.add(name); note('idle', `never does anything, whatever else is done before: ${tally.example}`); }
    for (const name of RT.missing) note('icon', `icon('${name}') does not exist`);
    RT.set(first);
    return { problems, screens, unmarked: [...unmarked], better: [...better].filter(Boolean), faulty: [...faulty].filter(Boolean), seconds: (performance.now() - begun) / 1000, controls: Object.fromEntries(Object.entries(tried).map(([name, t]) => [name, [t.tries, t.works]])) };
  }
  function words() {
    const found = [], seen = (r, el) => {
      const x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
      if (r.width < 2 || r.height < 2 || x < 0 || y < 0 || x > innerWidth || y > innerHeight) return false;
      const hit = document.elementFromPoint(x, y);
      return !!hit && (hit === el || el.contains(hit) || hit.contains(el));
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), range = document.createRange();
    while (walker.nextNode()) {
      const el = walker.currentNode.parentElement, text = walker.currentNode.data.replace(/\s+/g, ' ').trim();
      if (!text || el.closest('option, style, textarea')) continue;
      range.selectNodeContents(walker.currentNode);
      const r = range.getBoundingClientRect();
      if (seen(r, el)) found.push([r, text]);
    }
    for (const el of root.querySelectorAll('input, select, textarea')) {
      const r = el.getBoundingClientRect();
      if (!seen(r, el)) continue;
      const text = el.matches('select') ? el.selectedOptions[0]?.textContent.trim() : el.matches('[type=checkbox], [type=radio]') ? (el.checked ? 'x' : ' ') : el.value || el.placeholder;
      found.push([r, `[${text ?? ''}]`]);
    }
    const lines = [];
    for (const [r, text] of found.sort((a, b) => a[0].top + a[0].bottom - b[0].top - b[0].bottom)) {
      const mid = (r.top + r.bottom) / 2, line = lines.at(-1);
      if (line && Math.abs(line.mid - mid) < 6) line.items.push([r.left, text]); else lines.push({ mid, items: [[r.left, text]] });
    }
    return lines.map(line => line.items.sort((a, b) => a[0] - b[0]).map(item => item[1]).join(' | ')).join('\n');
  }
  return { controls, front, after, audit, explore, draw, usual, verb, kept, shown, words, menu };
})();
