// Runs one made application. The whole screen is drawn from one state: `data` and `ui` belong to the application, `sys` holds what the
// browser would otherwise keep to itself: focus and caret, scroll positions, the pointer, and an open list of a <select>.
const RT = (() => {
  const root = document.getElementById('app');
  const EVENTS = ['click', 'dblclick', 'contextmenu', 'input', 'change', 'enter', 'drop', 'slide', 'dragstart', 'submit'];
  const HANDLER = new RegExp(`(\\s)on(${EVENTS.join('|')})(\\s*=)`, 'g'), STOP = /(\s)onclick\s*=\s*"(?:(?:event|e)\.|act\.)?stop(?:Propagation|Event|Prop)?\([^()]*\);?"/g;
  const ENTER = /(\s)onkey(?:down|up|press)\s*=\s*"\s*(?:if\s*\(\s*event\.key\s*===?\s*'Enter'\s*\)\s*\{?|event\.key\s*===?\s*'Enter'\s*&&)\s*([^"{}]*?)\s*\}?\s*"/g, NEEDLESS = /\son(?:drag(?:over|enter|leave|end)|mouse(?:leave|out|move|up)|blur|focus)\s*=\s*"[^"]*"/g;
  const HOVERED = /<[a-z][^<>]*\sonmouse(?:enter|over|down)\s*=[^<>]*>/g, LAYER_CLASS = /(\sclass="[^"]*\bdata-(popup|modal)\b[^"]*")/g;
  const WORD = /^(?!(?:break|case|catch|class|const|continue|debugger|default|delete|do|else|enum|export|extends|false|finally|for|function|if|import|in|instanceof|let|new|null|return|static|super|switch|this|throw|true|try|typeof|var|void|while|with|yield)$)[A-Za-z_$][\w$]*$/;
  const HIDDEN = ['window', 'document', 'globalThis', 'self', 'top', 'parent', 'frames', 'location', 'history', 'navigator', 'localStorage', 'sessionStorage', 'indexedDB',
    'fetch', 'XMLHttpRequest', 'WebSocket', 'Worker', 'performance', 'crypto', 'RT'];
  const TEXTUAL = 'textarea, input:not([type]), input[type=text], input[type=search], input[type=password], input[type=email], input[type=tel], input[type=url]';
  const { today, icons, also } = JSON.parse(document.getElementById('given').textContent);
  const code = document.getElementById('code').textContent;
  const clone = value => JSON.parse(JSON.stringify(value));
  const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const errors = [], missing = new Set();
  let app, S, press = null;

  class Day extends Date {
    constructor(...args) { args.length ? super(...args) : super(`${today}T10:24:00Z`); }
    static now() { return new Day().getTime(); }
  }
  // Applications write some things that belong to a page with a life of its own. Whatever touches the page leads nowhere, and what is to happen later happens at once.
  // Random numbers follow from the state, so the same state always looks the same.
  let loading = false, seed = 0, later = [], answers = [], asked = null, noted = null;
  const ASKING = new Error('confirm');
  const nothing = new Proxy(function () {}, {
    get(_, key) {
      if (!loading && (key === 'value' || key === 'checked')) throw new Error('fields of the page cannot be read, what is typed has to be in the state');
      return key === Symbol.toPrimitive ? () => '' : nothing;
    },
    set: () => true, apply: () => nothing, construct: () => nothing, deleteProperty: () => true,
  });
  const soon = task => { if (!loading && typeof task === 'function' && later.length < 20) later.push(task); return 0; };
  const own = {
    alert(text) { if (!loading) noted = String(text); }, confirm(text) { if (loading) return true; if (answers.length) return answers.shift(); asked = String(text); throw ASKING; }, prompt: () => null,
    setTimeout: soon, requestAnimationFrame: soon, queueMicrotask: soon, setInterval: () => 0, clearTimeout: () => {}, clearInterval: () => {}, render: () => {}, rerender: () => {}, redraw: () => {},
    encodeURIComponent: text => encodeURIComponent(String(text).replace(/%23/g, '#')),
  };
  const Sums = Object.create(Math, { random: { value() {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  } } });
  function mix(text) { let sum = 7; for (let i = 0; i < text.length; i++) sum = Math.imul(sum, 31) + text.charCodeAt(i) | 0; return sum; }

  // Each application asks its questions in a place of its own and with the buttons in an order of its own. Otherwise the right button would be in the same spot in all of them.
  seed = mix(code);
  const [ACROSS, DOWN, WIDE, SIDE, TURNED] = Array.from({ length: 5 }, () => Sums.random());
  const BOX = `left:clamp(240px, ${Math.round(18 + 64 * ACROSS)}%, 100% - 240px);top:clamp(130px, ${Math.round(16 + 60 * DOWN)}%, 100% - 130px);width:${Math.round(300 + 160 * WIDE)}px`;
  const BUTTONS = `justify-content:${['flex-start', 'center', 'flex-end', 'space-between'][Math.floor(4 * SIDE)]};flex-direction:${TURNED < 0.5 ? 'row' : 'row-reverse'}`;

  const known = {};
  function similar(name) {
    if (name in known) return known[name];
    const words = String(name).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
    let best = null, most = 0;
    for (const each of Object.keys(icons)) {
      const parts = each.split('-'), same = parts.filter(part => words.includes(part)).length / (parts.length + words.length);
      if (same > most) [best, most] = [each, same];
    }
    return known[name] = best && icons[best];
  }
  function icon(name, size = 16, cls = '') {
    const found = icons[name] || icons[also[name]] || similar(name);
    if (!found) { missing.add(String(name)); return `<span class="icon ${cls}" style="display:inline-block;width:${size}px;height:${size}px"></span>`; }
    if (typeof found === 'string') return found.replace('<svg', `<svg class="icon ${cls}" width="${size}" height="${size}" style="flex:none;vertical-align:middle"`);
    const sizes = Object.keys(found).map(Number), best = sizes.find(s => s >= size) || Math.max(...sizes), shown = sizes.length === 1 ? sizes[0] : size;
    return `<img class="icon ${cls}" width="${shown}" height="${shown}" style="flex:none;vertical-align:middle" draggable="false" src="data:image/png;base64,${found[best]}">`;
  }

  function within(more) {
    const given = { Date: Day, Math: Sums, TODAY: today, icon, esc, ...own };
    [loading, seed] = [true, 116];
    try { return new Function(...HIDDEN, ...Object.keys(given), `let s; const made = (() => { ${code}\n;${more}\n})(); s = made?.state; return made;`)(...HIDDEN.map(() => nothing), ...Object.values(given)); } finally { loading = false; }
  }
  function make() {
    const made = within("return { state, view, act, keys: typeof keys === 'undefined' ? {} : keys, off: typeof OFF === 'undefined' ? [] : OFF };");
    made.keys = Object.fromEntries(Object.entries(made.keys).filter(([, call]) => (/^(?:act\.)?([\w$]+)/.exec(call) || [])[1] in made.act).map(([name, call]) => [name.toLowerCase().replace(/\s/g, ''), call]));
    return made;
  }

  // Handlers are written like calls, but every function of `act` gets the state as its first argument.
  const handlers = new Map();
  function bring(on, state) {
    const live = on.state;
    for (const key of Object.keys(live)) if (!(key in state)) delete live[key];
    return Object.assign(live, state);
  }
  function run(on, state, call, given = {}) {
    const live = bring(on, state);
    try { act(on, live, call, given); } finally {
      for (const key of Object.keys(state)) if (!(key in live)) delete state[key];
      Object.assign(state, live);
    }
  }
  const takes = made => { const first = /^[^(]*\(\s*([\w$]+)/.exec(String(made)); return !first || /^_?(s|st|state|_)$/i.test(first[1]); };
  function dragged(el, state) {
    if (el.dataset.drag !== undefined) return el.dataset.drag;
    let key = '';
    try { act(app, bring(app, clone(state)), el.dataset.ondragstart, { carry: value => { key = value; } }); } catch { return ''; }
    return key || el.dataset.ondragstart;
  }
  const DISMISS = /^(?:act\.)?dismiss\(\s*(?:s|state|event)?\s*\);?$/, CLOSING = /^(?:dismiss|close|hide|cancel)\w*$/i;
  const layers = (on, state) => { try { return [...html(on, state).matchAll(/\sdata-(?:popup|modal)\b/g)].length; } catch { return 0; } };
  // Escape and a click outside always close what is on top. If the application does not do it, that part of `ui` is emptied which makes it disappear.
  function dismissing(on, state, given) {
    const count = layers(on, state);
    if (typeof on.act.dismiss === 'function') act(on, state, 'dismiss()', { ...given, plain: true });
    if (!count || layers(on, state) < count) return;
    let best = null;
    const attempt = (at, key) => {
      const was = at[key];
      if (!was || typeof was === 'number') return;
      at[key] = was === true ? false : null;
      const left = layers(on, state);
      if (left < count && (!best || left > best.left)) best = { at, key, value: at[key], left };
      at[key] = was;
    };
    for (const key of Object.keys(state.ui || {})) {
      attempt(state.ui, key);
      if (state.ui[key] && typeof state.ui[key] === 'object' && !Array.isArray(state.ui[key])) for (const inner of Object.keys(state.ui[key])) attempt(state.ui[key], inner);
    }
    if (best) best.at[best.key] = best.value;
  }
  function act(on, state, call, given = {}) {
    if (given.start) act(on, state, given.start, {});
    if (!given.plain && DISMISS.test(call.trim()) && state.ui?.rtNote === undefined && !state.ui?.rtAsk) { dismissing(on, state, given); return; }
    if (state.ui?.rtNote !== undefined && /^(rtAnswer|dismiss)\(/.test(call)) { delete state.ui.rtNote; return; }
    if (state.ui?.rtAsk && /^(rtAnswer|dismiss)\(/.test(call)) {
      const ask = state.ui.rtAsk;
      delete state.ui.rtAsk;
      act(on, state, ask.call, { ...ask.given, answers: [...(ask.given.answers || []), call === 'rtAnswer(true)'] });
      return;
    }
    const names = Object.keys(on.act).filter(name => WORD.test(name)), id = `${call}\u0000${names.length}`, only = /^(?:act\.)?([\w$]+)\([^()]*\);?$/.exec(call.trim());
    if (only && !(only[1] in on.act) && CLOSING.test(only[1])) { dismissing(on, state, given); return; }
    if (!handlers.has(id)) handlers.set(id, new Function('act', 's', 'state', 'value', 'checked', 'x', 'y', 'drag', 'event', ...Object.keys(own), ...names, call));
    const { value, checked, x, y, drag } = given, bound = {}, before = JSON.stringify(state);
    for (const name of Object.keys(on.act)) bound[name] = /^stop(Propagation|Event|Prop)?$/.test(name) ? () => {} : (...args) => { const more = args[0] === state ? args.slice(1) : args; return takes(on.act[name]) ? on.act[name](state, ...more) : on.act[name](...more); };
    const box = given.box || { left: x ?? 400, top: (y ?? 260) - 20, right: (x ?? 400) + 80, bottom: y ?? 260, width: 80, height: 20 }, target = { value, checked, getBoundingClientRect: () => box, closest: () => target };
    const event = { key: 'Enter', keyCode: 13, button: 0, ctrlKey: false, shiftKey: false, altKey: false, metaKey: false, target, currentTarget: target, clientX: x, clientY: y, pageX: x, pageY: y, stopPropagation() {}, preventDefault() {}, dataTransfer: { setData: (_, value) => given.carry?.(String(value)), getData: () => drag ?? '', setDragImage() {} } };
    if (state.ui && 'toast' in state.ui) state.ui.toast = null;
    [later, noted, asked, answers, seed] = [[], null, null, [...(given.answers || [])], mix(before)];
    try {
      handlers.get(id).call(target, bound, state, state, value, checked, x, y, drag, event, ...Object.values(own), ...names.map(name => bound[name]));
      for (let i = 0; i < later.length; i++) later[i]();
    } catch (error) {
      if (error !== ASKING) throw error;
      for (const key of Object.keys(state)) delete state[key];
      Object.assign(state, JSON.parse(before));
      state.ui.rtAsk = { text: asked, call, given: { value, checked, x, y, drag, answers: given.answers } };
    }
    if (noted !== null && state.ui) state.ui.rtNote = noted;
  }
  const chinese = document.documentElement.lang.startsWith('zh');
  const verb = call => (/([A-Za-z_$][\w$]*)\s*\(/.exec(call.replace(/^act\./, '')) || [])[1] || call;
  const OPS = { onclick: 'click', ondblclick: 'dblclick', oncontextmenu: 'rightclick', ondrop: 'drop', onslide: 'slide' };
  const opOf = (el, name) => OPS[name] || (el.matches('select') ? 'select' : el.matches('[type=range]') ? 'range' : el.matches('[type=checkbox], [type=radio]') ? 'click' : 'type');
  function still(page, off) {
    const grey = el => { if (el.matches('button, input, select, textarea')) el.disabled = true; else if (el.textContent.trim().length > 30) return; el.classList.add('rt-off'); };
    if (off.length) for (const el of page.querySelectorAll('[data-onclick], [data-ondblclick], [data-oncontextmenu], [data-oninput], [data-onchange], [data-ondrop], [data-onslide]')) {
      for (const name of ['onclick', 'ondblclick', 'oncontextmenu', 'oninput', 'onchange', 'ondrop', 'onslide']) if (name in el.dataset && off.includes(`${opOf(el, name)} ${verb(el.dataset[name])}`)) {
        delete el.dataset[name];
        if (name !== 'oncontextmenu' && name !== 'ondrop' && !['onclick', 'ondblclick'].some(other => other in el.dataset)) grey(el);
      }
    }
    for (const el of page.querySelectorAll('button, input, select, textarea')) {
      if (el.disabled || el.closest('[data-frame], .rt-box') || ['onclick', 'ondblclick', 'oncontextmenu', 'oninput', 'onchange', 'onslide', 'drag', 'ondragstart'].some(name => name in el.dataset)) continue;
      if (el.matches('button') ? !el.closest('[data-onclick], [data-drag], label') : !el.readOnly && !(el.matches('[type=checkbox], [type=radio]') && el.closest('label')?.dataset.onclick !== undefined)) grey(el);
    }
  }
  function forms(page) {
    for (const form of page.querySelectorAll('[data-onsubmit]')) {
      const call = form.dataset.onsubmit.replace(/(?:event|e)\.preventDefault\(\);?\s*/g, '').replace(/;?\s*return false;?/, '');
      for (const button of form.querySelectorAll('button, input[type=submit]')) if (button.dataset.onclick === undefined && button.getAttribute('type') !== 'button') button.dataset.onclick = call;
      for (const field of form.querySelectorAll(TEXTUAL)) if (field.dataset.onenter === undefined && !field.matches('textarea')) field.dataset.onenter = call;
      form.removeAttribute('data-onsubmit');
    }
    still(page, app?.off || []);
  }
  function html(on, state) {
    seed = mix(JSON.stringify([state.data, state.ui]));
    let out = on.view(bring(on, state));
    if (typeof out !== 'string') throw new Error('view(s) must return a string');
    out = out.replace(/\bact\.act\./g, 'act.').replace(LAYER_CLASS, '$1 data-$2').replace(NEEDLESS, '').replace(ENTER, '$1onenter="$2"').replace(/(<[a-z][^<>]*\s)onkey(?:down|up|press)(\s*=)/g, '$1onenter$2')
      .replace(HOVERED, tag => (/\sonclick\s*=/.test(tag) ? tag.replace(/\sonmouse(?:enter|over|down)\s*=\s*"[^"]*"/g, '') : tag.replace(/\sonmouse(?:enter|over|down)(\s*=)/, ' onclick$1'))).replace(STOP, '$1data-stop').replace(HANDLER, '$1data-on$2$3').replace(/(<input[^>]*\stype=)(["'])(number|date|time|month|week|datetime-local)\2/g, '$1$2text$2 data-kind="$3"');
    const { rtNote, rtAsk } = state.ui || {};
    if (rtNote !== undefined || rtAsk) {
      out += `<div class="rt-shade" data-modal><div class="rt-box" style="${BOX}"><p>${esc(rtAsk ? rtAsk.text : rtNote)}</p><div style="${BUTTONS}">${rtAsk ? `<button data-onclick="rtAnswer(false)">${chinese ? '取消' : 'Cancel'}</button>` : ''}<button data-onclick="rtAnswer(true)">${chinese ? '确定' : 'OK'}</button></div></div></div>`;
    }
    return out;
  }
  function tell(error) {
    const at = /eval at within [^\n]*?<anonymous>:(\d+):(\d+)/.exec(error.stack || ''), line = at && code.split('\n')[Number(at[1]) - 3];
    return `${error.name}: ${error.message}${line?.trim() ? ` in the line \`${line.trim().slice(Math.max(0, Number(at[2]) - 120), Number(at[2]) + 80)}\`` : ''}`;
  }
  function fail(error, where) { errors.push(`${where}: ${tell(error)}`); }

  const nth = (attribute, call, n) => root.querySelectorAll(`[${attribute}="${CSS.escape(call)}"]`)[n];
  const same = (el, attribute) => [...root.querySelectorAll(`[${attribute}]`)].filter(e => e.getAttribute(attribute) === el.getAttribute(attribute));
  const typing = el => el.dataset.oninput ?? el.dataset.onchange;
  const place = el => { const attribute = 'oninput' in el.dataset ? 'data-oninput' : 'data-onchange'; return { attribute, key: el.getAttribute(attribute), n: same(el, attribute).indexOf(el) }; };
  const placed = ({ attribute, key, n }) => [...root.querySelectorAll(`[${attribute}]`)].filter(e => e.getAttribute(attribute) === key)[n];
  const textual = el => el && el.matches?.(TEXTUAL) && root.contains(el);

  const spine = el => { let path = typing(el); for (; el !== root; el = el.parentElement) path += `/${[...el.parentElement.children].indexOf(el)}`; return path; };

  function scrollers() {
    const out = [], seen = {};
    for (const el of [root, ...root.querySelectorAll('*')]) {
      if (el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1) continue;
      const style = getComputedStyle(el);
      if (!/auto|scroll/.test(style.overflowY + style.overflowX) || el.clientHeight === 0) continue;
      let key = el === root ? 'page' : el.dataset.scroll || `${el.tagName}.${[...el.classList].filter(name => name !== 'hover').join(' ')}|${el.textContent.trim().slice(0, 40)}`;
      seen[key] = (seen[key] || 0) + 1;
      if (seen[key] > 1) key += `#${seen[key]}`;
      out.push([key, el]);
    }
    return out;
  }
  const TIPS = ['background:#fff;color:#222;border:1px solid #8f8f8f;border-radius:3px', 'background:#ffffe1;color:#000;border:1px solid #000', 'background:#2b2b2b;color:#fff;border-radius:5px'];
  // The text of a control is shown when the pointer rests on it, but not after a click, as on a desktop.
  function hover() {
    root.querySelectorAll('.hover').forEach(el => el.classList.remove('hover'));
    root.querySelector('.rt-tip')?.remove();
    if (!S.sys.pointer) return;
    const under = document.elementFromPoint(...S.sys.pointer), text = S.sys.tip && under?.closest('[data-title]')?.dataset.title;
    for (let el = under; el && el !== root; el = el.parentElement) el.classList.add('hover');
    if (!text) return;
    const tip = document.createElement('div'), [x, y] = S.sys.pointer;
    tip.className = 'rt-tip';
    tip.style.cssText = `position:fixed;z-index:99995;left:${x + 8}px;top:${y + 20}px;max-width:320px;padding:3px 8px;font:12px/1.45 'Open Sans','Noto Sans CJK SC',sans-serif;box-shadow:1px 2px 5px rgba(0,0,0,.25);pointer-events:none;${TIPS[code.length % TIPS.length]}`;
    tip.textContent = text;
    root.append(tip);
    if (tip.getBoundingClientRect().right > innerWidth - 4) tip.style.left = `${Math.max(4, innerWidth - 4 - tip.offsetWidth)}px`;
    if (tip.getBoundingClientRect().bottom > innerHeight - 4) tip.style.top = `${y - 8 - tip.offsetHeight}px`;
  }
  function list() {
    const select = S.sys.select && placed(S.sys.select);
    if (!select) { S.sys.select = null; return; }
    const box = select.getBoundingClientRect(), menu = document.createElement('div');
    menu.className = 'rt-list';
    menu.dataset.popup = '';
    menu.style.cssText = `left:${box.left}px;top:${box.bottom}px;min-width:${box.width}px;font:${getComputedStyle(select).font}`;
    [...select.options].forEach((option, i) => {
      const line = document.createElement('div');
      line.className = `rt-option${option.selected ? ' chosen' : ''}`;
      line.dataset.option = i;
      line.textContent = option.textContent.trim() || '\u00a0';
      menu.append(line);
    });
    root.append(menu);
    if (box.bottom + menu.offsetHeight > innerHeight && box.top > menu.offsetHeight) menu.style.top = `${box.top - menu.offsetHeight}px`;
  }
  const named = el => { const { attribute, key, n } = place(el); return `${attribute}|${key}|${n}`; };
  function retype() {
    const kept = {};
    if (Object.keys(S.sys.typed).length) for (const el of root.querySelectorAll(TEXTUAL)) {
      const held = typing(el) !== undefined && S.sys.typed[named(el)];
      if (held && el.defaultValue === held.given && held.given !== held.text) { el.value = held.text; kept[named(el)] = held; }
    }
    S.sys.typed = kept;
  }
  function draw() {
    try { root.innerHTML = html(app, S); } catch (error) { fail(error, 'view'); return; }
    forms(root);
    for (const el of root.querySelectorAll('[title]')) { el.dataset.title = el.title; el.removeAttribute('title'); }
    retype();
    list();
    for (const el of root.querySelectorAll('[data-popup]')) {
      const box = el.getBoundingClientRect(), dx = Math.min(0, innerWidth - 4 - box.right), dy = Math.min(0, innerHeight - 4 - box.bottom);
      if (dx || dy) el.style.translate = `${Math.max(dx, 4 - box.left)}px ${Math.max(dy, 4 - box.top)}px`;
    }
    const kept = {};
    for (const [key, el] of scrollers()) if (S.sys.scroll[key]) {
      [el.scrollLeft, el.scrollTop] = S.sys.scroll[key];
      if (el.scrollLeft || el.scrollTop) kept[key] = [el.scrollLeft, el.scrollTop];
    }
    S.sys.scroll = kept;
    const wanted = root.querySelector('[autofocus]'), auto = wanted && typing(wanted) !== undefined ? spine(wanted) : null;
    if (auto !== S.sys.auto) {
      S.sys.auto = auto;
      if (auto) S.sys.focus = { ...place(wanted), start: 0, end: wanted.value.length };
    }
    const focused = S.sys.focus && placed(S.sys.focus);
    if (focused) {
      focused.focus({ preventScroll: true });
      if (textual(focused)) focused.setSelectionRange(S.sys.focus.start, S.sys.focus.end);
    } else S.sys.focus = null;
    hover();
  }
  function sync() {
    const el = document.activeElement;
    if (el && el !== document.body && root.contains(el) && typing(el) !== undefined) {
      S.sys.focus = { ...place(el), ...(textual(el) ? { start: el.selectionStart, end: el.selectionEnd } : { start: 0, end: 0 }) };
    } else S.sys.focus = null;
    S.sys.scroll = Object.fromEntries(scrollers().filter(([, box]) => box.scrollLeft || box.scrollTop).map(([key, box]) => [key, [box.scrollLeft, box.scrollTop]]));
  }
  function fire(call, given, typed = {}) {
    const before = JSON.stringify(S.data);
    try { run(app, S, call, given); S = clone(S); } catch (error) { fail(error, call); }
    S.sys.typed = JSON.stringify(S.data) === before ? { ...S.sys.typed, ...typed } : typed;
    draw();
  }

  function owner(op, target) {
    if (!target || !root.contains(target)) return null;
    const label = op === 'click' && target.closest('label');
    if (label) {
      const inner = label.control || label.querySelector('[data-onclick], [data-onchange]');
      if (inner && root.contains(inner) && !target.closest('[data-onclick]')?.matches(':is(label *)')) return inner.disabled ? null : inner;
    }
    const el = target.closest({
      click: '[data-onclick], [data-ondblclick], [data-option], [data-oninput], [data-onchange], [data-onslide], [data-stop]', dblclick: '[data-ondblclick], [data-onclick], [data-option], [data-oninput], [data-onchange], [data-onslide], [data-stop]', contextmenu: '[data-oncontextmenu]',
      drag: '[data-drag], [data-ondragstart]', drop: '[data-ondrop]',
    }[op]);
    if (!el || el.closest(':disabled') || el.dataset.stop !== undefined && op.endsWith('click')) return null;
    if (op === 'click' && el.dataset.onclick === undefined && el.dataset.ondblclick !== undefined && el.dataset.oninput === undefined) return owner(op, el.parentElement) ?? el;
    return el;
  }
  const placeOf = el => { const { left, top, right, bottom, width, height } = el.getBoundingClientRect(); return { left, top, right, bottom, width, height, x: left, y: top }; };
  const sliding = el => el && (el.dataset.onslide !== undefined || el.matches('input[type=range]'));
  function thumb() {
    const rule = /slider-thumb[^}]*?[^-]width:\s*(\d+)px/.exec(document.getElementById('style').textContent);
    return rule ? Number(rule[1]) : 16;
  }
  function slide(held, x, y) {
    const el = nthOf(held);
    if (!el) return;
    const box = el.getBoundingClientRect(), part = (at, from, size) => Math.min(1, Math.max(0, (at - from) / size));
    if (el.dataset.onslide !== undefined) { fire(el.dataset.onslide, { x: part(x, box.left, box.width), y: part(y, box.top, box.height) }); return; }
    const width = thumb(), [min, max, step] = [Number(el.min || 0), Number(el.max || 100), Number(el.step || 1)];
    const upright = box.height > box.width, along = upright ? 1 - part(y, box.top + width / 2, box.height - width) : part(x, box.left + width / 2, box.width - width);
    setRange(el, min + Math.round(along * (max - min) / step) * step);
  }
  function setRange(el, value) {
    const step = String(el.step || 1), digits = (step.split('.')[1] || '').length, next = Math.min(Number(el.max || 100), Math.max(Number(el.min || 0), value)).toFixed(digits);
    S.sys.focus = { ...place(el), start: 0, end: 0 };
    if (Number(next) !== Number(el.value)) fire(typing(el), { value: next });
  }
  const nthOf = ({ attribute, key, n }) => placed({ attribute, key, n });
  const held = (el, attribute) => ({ attribute, key: el.getAttribute(attribute), n: same(el, attribute).indexOf(el) });

  function dismiss() {
    if (S.sys.select) { S.sys.select = null; draw(); } else fire('dismiss()');
  }
  function down(event) {
    S.sys.pointer = [event.clientX, event.clientY];
    S.sys.tip = false;
    press = null;
    let target = event.target;
    if (event.button > 0 && event.button !== 2) return;
    if (root.querySelector('[data-popup]') && !target.closest('[data-popup], .rt-shade')) {
      const bar = target.closest('[data-menubar]');
      event.preventDefault();
      dismiss();
      if (!bar) { press = { over: true }; return; }
      target = document.elementFromPoint(event.clientX, event.clientY);
    }
    if (event.button === 2) return;
    const el = owner('click', target);
    if (el?.matches('select')) {
      event.preventDefault();
      S.sys.select = place(el);
      draw();
      press = { over: true };
    } else if (sliding(el)) {
      event.preventDefault();
      press = { slide: el.dataset.onslide !== undefined ? held(el, 'data-onslide') : place(el), end: el.dataset.oninput !== undefined && el.dataset.onchange };
      slide(press.slide, event.clientX, event.clientY);
    } else {
      const item = owner('drag', target);
      press = { x: event.clientX, y: event.clientY, item: item && !textual(target) ? { ...held(item, item.dataset.drag === undefined ? 'data-ondragstart' : 'data-drag'), name: dragged(item, S), start: item.dataset.ondragstart } : null };
      if (!textual(target)) {
        event.preventDefault();
        if (document.activeElement !== document.body) document.activeElement?.blur();
        S.sys.focus = null;
        const field = el && textual(el) ? el : null;
        if (field) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); }
      }
    }
  }
  function move(event) {
    S.sys.pointer = [event.clientX, event.clientY];
    S.sys.tip = !press;
    if (press?.slide) { slide(press.slide, event.clientX, event.clientY); return; }
    if (press?.item && !press.ghost && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 4) {
      const el = nthOf(press.item), box = el.getBoundingClientRect(), ghost = el.cloneNode(true);
      ghost.style.cssText += `;position:fixed;left:0;top:0;width:${box.width}px;height:${box.height}px;margin:0;opacity:.8;pointer-events:none;z-index:99999;box-sizing:border-box`;
      Object.assign(press, { ghost, dx: box.left - press.x, dy: box.top - press.y });
      root.append(ghost);
    }
    hover();
    if (press?.ghost) {
      press.ghost.style.translate = `${event.clientX + press.dx}px ${event.clientY + press.dy}px`;
      root.querySelectorAll('.drop').forEach(el => el.classList.remove('drop'));
      owner('drop', document.elementFromPoint(event.clientX, event.clientY))?.classList.add('drop');
    }
  }
  function up(event) {
    const was = press;
    press = null;
    S.sys.pointer = [event.clientX, event.clientY];
    if (event.button !== 0 || !was || was.over) return;
    const target = document.elementFromPoint(event.clientX, event.clientY);
    if (was.slide) { if (was.end) fire(was.end, { value: nthOf(was.slide)?.value }); return; }
    if (was.ghost) {
      was.ghost.remove();
      const under = owner('drop', target), box = under?.getBoundingClientRect();
      if (under) fire(under.dataset.ondrop, { drag: was.item.name, start: was.item.start, x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height });
      else draw();
      return;
    }
    const line = target?.closest('[data-option]');
    if (line) {
      const select = placed(S.sys.select), value = select.options[Number(line.dataset.option)].value;
      S.sys.select = null;
      fire(select.dataset.onchange ?? select.dataset.oninput, { value });
      return;
    }
    let el = owner(event.detail === 2 ? 'dblclick' : 'click', target);
    if (!el || el.disabled) { sync(); hover(); return; }
    if (el.dataset.onclick === undefined && el.matches('input[type=checkbox], input[type=radio]')) { fire(typing(el), { value: el.value, checked: !el.checked }); return; }
    const call = event.detail === 2 && el.dataset.ondblclick !== undefined ? el.dataset.ondblclick : el.dataset.onclick;
    if (call !== undefined) { if (textual(el)) sync(); fire(call, { value: el.value, checked: !el.checked, x: event.clientX, y: event.clientY, box: placeOf(el) }); } else { sync(); hover(); }
  }
  function combo(event) {
    const names = { ' ': 'space', arrowup: 'up', arrowdown: 'down', arrowleft: 'left', arrowright: 'right', '+': 'plus' }, name = event.key.toLowerCase();
    return [event.ctrlKey || event.metaKey ? 'ctrl+' : '', event.altKey ? 'alt+' : '', event.shiftKey ? 'shift+' : '', names[name] || name].join('');
  }
  function key(event) {
    if (['Control', 'Shift', 'Alt', 'Meta'].includes(event.key)) return;
    const name = combo(event), el = document.activeElement, field = textual(el) ? el : null;
    if (name === 'escape') {
      event.preventDefault();
      if (S.sys.select || root.querySelector('[data-popup], [data-modal]')) { dismiss(); return; }
    }
    if (name === 'enter' && (S.ui?.rtAsk || S.ui?.rtNote !== undefined)) { event.preventDefault(); fire('rtAnswer(true)'); return; }
    if (name === 'enter' && field) {
      if (field.dataset.onenter !== undefined) { event.preventDefault(); sync(); fire(field.dataset.onenter, { value: field.value }); return; }
      if (field.matches('textarea')) return;
    }
    if (el?.matches?.('input[type=range]') && ['left', 'right', 'up', 'down'].includes(name)) {
      event.preventDefault();
      setRange(el, Number(el.value) + (name === 'right' || name === 'up' ? 1 : -1) * Number(el.step || 1));
      return;
    }
    const own = app.keys[name] ?? app.keys[name.replace('plus', '+')], editing = field && !/^(ctrl|alt)\+(?![acvxzy]$)|^f\d+$|^enter$|^escape$/.test(name);
    if (own !== undefined && !editing) { event.preventDefault(); sync(); fire(/\(/.test(own) ? own : `${own}()`, {}); }
  }

  document.addEventListener('mousedown', down, true);
  document.addEventListener('mousemove', move, true);
  document.addEventListener('mouseup', up, true);
  document.addEventListener('click', event => { if (!event.target.closest('label')?.control?.matches(TEXTUAL)) event.preventDefault(); }, true);
  document.addEventListener('contextmenu', event => {
    event.preventDefault();
    if (press?.over) return;
    const el = owner('contextmenu', document.elementFromPoint(event.clientX, event.clientY));
    if (el) fire(el.dataset.oncontextmenu, { x: event.clientX, y: event.clientY, box: placeOf(el) });
  }, true);
  document.addEventListener('keydown', key, true);
  document.addEventListener('input', event => {
    const el = event.target;
    if (!textual(el) || typing(el) === undefined) return;
    sync();
    fire(typing(el), { value: el.value }, { [named(el)]: { given: el.defaultValue, text: el.value } });
  }, true);
  document.addEventListener('scroll', () => { sync(); hover(); }, true);
  document.addEventListener('dragstart', event => event.preventDefault(), true);

  function set(state) {
    S = { ...clone(state), sys: { pointer: null, focus: null, scroll: {}, select: null, auto: null, typed: {}, ...clone(state.sys || {}) } };
    draw();
  }
  document.getElementById('style').textContent = document.getElementById('style').textContent.replace(/:hover\b/g, '.hover').replace(/\[title/g, '[data-title');
  const frame = () => new Promise(done => requestAnimationFrame(done));
  async function steady() {
    const el = document.activeElement;
    if (!textual(el)) return;
    const range = [el.selectionStart, el.selectionEnd];
    el.blur();
    await frame();
    await frame();
    el.focus({ preventScroll: true });
    el.setSelectionRange(...range);
    await frame();
  }
  // What a slow computer shows while it works on the last input. It lies over the page and belongs to no state.
  function busy(kind, turn) {
    document.getElementById('busy')?.remove();
    if (!kind) return;
    const over = document.createElement('div'), color = getComputedStyle(root.querySelector('*') || root).color;
    over.id = 'busy';
    over.style.cssText = 'position:fixed;inset:0;z-index:100000';
    const ring = `<div style="position:absolute;left:50%;top:50%;width:36px;height:36px;margin:-18px;border-radius:50%;border:4px solid rgba(128,128,128,.35);border-top-color:#2f7bd9;transform:rotate(${turn * 73}deg)"></div>`;
    const dots = Array.from({ length: 8 }, (_, i) => `<div style="position:absolute;left:50%;top:50%;width:6px;height:6px;margin:-3px;border-radius:50%;background:#555;opacity:${0.15 + 0.85 * ((i + turn * 3) % 8) / 7};transform:rotate(${i * 45}deg) translateY(-15px)"></div>`).join('');
    over.innerHTML = {
      ring: `<div style="position:absolute;inset:0;background:rgba(255,255,255,.45)"></div>${ring}`,
      dots: `<div style="position:absolute;left:50%;top:50%;width:64px;height:64px;margin:-32px;border-radius:8px;background:rgba(255,255,255,.95);box-shadow:0 1px 6px rgba(0,0,0,.4)"></div>${dots}`,
      bar: `<div style="position:absolute;left:0;top:0;height:3px;width:${12 + (turn * 29) % 80}%;background:#2f7bd9"></div>`,
      grey: '<div style="position:absolute;inset:0;background:rgba(245,245,245,.6)"></div>',
    }[kind];
    document.body.append(over);
  }
  try { app = make(); set(app.state); } catch (error) { fail(error, 'start'); }
  return {
    set, steady, busy, get: () => { sync(); return clone(S); }, errors, tell, missing, make, within, run, html, forms, dragged, clone, verb, owner, scrollers, typing, textual, placed, same, thumb, root, draw, esc, icons,
    get app() { return app; }, get initial() { return clone(make().state); },
  };
})();
