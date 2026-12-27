// Finds out whether the goals that a model wrote for an application can be reached the way it says, and finds the way to a goal from any screen.
const Plan = (() => {
  const { clone } = RT, { controls, after, draw, usual, verb, menu } = Probe;
  const OPS = { click: ['click'], dblclick: ['dblclick'], rightclick: ['rightclick'], type: ['type'], replace: ['type'], select: ['select'], slide: ['range', 'slide'], drag: ['drop'], key: ['key'] };
  const KEYS = /^(ctrl\+)?(alt\+)?(shift\+)?(enter|tab|escape|space|backspace|delete|home|end|pageup|pagedown|up|down|left|right|f\d+|[a-z0-9`\-=[\]\\;',./])$/;
  const SAID = /^(?:[\p{L}\p{M} .,'’&!?，。、！？-]+|\d+(?:[.,]\d+)?|\d{1,2}:\d{2}|\d{4}([-/])\d{1,2}\1\d{1,2})$/u;
  const NUMBERS = /\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|dot|underscore|dash|hyphen|slash)\b/gi;
  // Whether a text is written down as it is spoken: "ann at example dot com", "ten by ten", "Warehouse Three", "沪B-九九九九".
  const spelled = text => (text.match(NUMBERS)?.length ?? 0) * 3 >= text.split(/\s+/).length || /\bdot\s+(?:com|net|org)\b|[零一二三四五六七八九十百千]{2,}|艾特|下划线|点\s*(?:com|cn)/i.test(text);
  const AGREE = 'rtAnswer(true)', REFUSE = 'rtAnswer(false)', ANSWERS = { ok: AGREE, yes: AGREE, cancel: REFUSE, no: REFUSE };
  const OVER = '[data-modal], [data-popup]', PATIENCE = 25_000;
  const copy = text => JSON.stringify(text);

  const compiled = new Map();
  const called = (g, name) => (...args) => (typeof g[name] === 'function' ? g[name](...args) : g[name]);
  function sentences(code) {
    const found = /\bresult\s*(?:\(([^()]*)\)\s*(?=\{)|:\s*(?:\(([^()]*)\)\s*(?:=>)?|function\s*\(([^()]*)\))?\s*)/.exec(code);
    if (!found) return [code];
    const head = code.slice(0, found.index), body = code.slice(found.index + found[0].length).replace(/[\s;]*\}\s*$/, '').replace(/[\s,;]+$/, '');
    const inner = /^\{([^]*)\}$/.exec(body)?.[1].trim().replace(/[\s,;]+$/, ''), out = [];
    if (inner !== undefined && !/\breturn\b/.test(inner)) out.push(`(${inner})`, `\`${inner.replace(/`/g, "'")}\``);
    out.push(body);
    return [code, ...out.map(text => `${head}result: (s, p) => ${text} }`)];
  }
  function compile(list) {
    const key = copy(list);
    if (!compiled.has(key)) compiled.set(key, list.map(({ id, before, code }) => {
      let broken;
      const quoted = code.replace(/`(?:[^`\\]|\\[^])*`|'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"/g, text => text[0] !== '`' && /\$\{[^}]+\}/.test(text) ? '`' + text.slice(1, -1).replace(/`/g, "'") + '`' : text);
      const [plain, ...others] = sentences(quoted.replace(/;(\s*\})$/, '$1')), silent = /\bresult\s*(?::\s*(?:\([^()]*\)|function\s*\([^()]*\))\s*(?:=>)?|\([^()]*\))\s*\{(?![^]*\breturn\b)/.test(plain);
      for (const text of silent ? [...others, plain] : [plain, ...others]) {
        try {
          const g = RT.within(`${before}\n;return (${text}\n);`), choices = called(g, 'choices');
          return { id, known: new Map(), choices: s => { const all = choices(s); return Array.isArray(all) && !all.length ? [{ none: true }] : all; }, goal: (s, p) => g.goal(s, p), steps: called(g, 'steps'), result: called(g, 'result') };
        } catch (error) { broken ||= `${error.name}: ${error.message}`; }
      }
      return { id, broken };
    }));
    return compiled.get(key);
  }

  function differences(a, b, path = '', out = {}) {
    if (copy(a) === copy(b)) return out;
    if (a && b && typeof a === 'object' && typeof b === 'object' && Array.isArray(a) === Array.isArray(b)) {
      for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) differences(a[key], b[key], path ? `${path}.${key}` : key, out);
      return out;
    }
    out[path] = b === undefined ? null : b;
    return out;
  }
  const valueAt = (state, path) => path.split('.').reduce((at, key) => at?.[key], state);
  const met = (state, wanted) => copy(state.data) === copy(wanted.data) && Object.entries(wanted.seen).every(([path, value]) => copy(valueAt(state.ui, path) ?? null) === copy(value));

  const now = words => new RegExp(`\\b(?:is|are|now|been|turned|switched|set to)\\s+(?:${words})\\b(?!\\s+(?:the|an?|page|tab|in|at)\\b)`, 'i');
  const either = (a, b) => new RegExp(`${a.source}|${b.source}`, 'i'), INVERSE = /collaps|hid|mute|(?<![bc])lock|disab|clos|paus|fold(?!er)|off(?!s)|minimi|\bun(?!i)|\bno(?!t)/i;
  const ON = either(now('on|open|opened|shown|visible|enabled|expanded|checked'), /已(?:经)?(?:开启|打开|启用|显示|展开|勾选)/), OFF = either(now('off|closed|hidden|disabled|collapsed|unchecked'), /已(?:经)?(?:关闭|关掉|隐藏|停用|禁用|收起|折叠|取消勾选)/);
  // A goal that only looks at something, and the words that say that it can be seen then.
  const READS = /^(?:view|see|look|show|open|read|inspect|check)(?![a-z])/, SEEN = /\b(?:now|set|show(?:s|n|ing)?|open(?:s|ed)?|select(?:s|ed|ion)?|display(?:s|ed|ing)?|visible|view(?:s|ed|ing)?|switched|sorted|filter(?:s|ed|ing)?|updated|cancelled|closed|collapsed|expanded|highlighted|active|current(?:ly)?|page|tab|list(?:s|ed)?)\b|显示|打开|选中|选择|选定|展开|收起|可见|查看|看到|列出|筛选|排序|高亮|当前|界面|页面|标签|切换|已/i;
  const COUNTED = /\b(show\w*|display\w*|list\w*|find\w*|found|contain\w*|only)\s+(only\s+|the\s+|all\s+|exactly\s+)*(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(\w+\s+){0,3}(entries|items|results|records|rows|matches|\w+s)\b/i;
  const plainly = text => String(text).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
  const literals = call => [...call.matchAll(/'([^']*)'|"([^"]*)"|\b(\d+(?:\.\d+)?)\b/g)].map(m => m[1] ?? m[2] ?? m[3]);

  const ALIAS = { contextmenu: 'rightclick', 'right-click': 'rightclick', doubleclick: 'dblclick', 'double-click': 'dblclick', input: 'type', change: 'select', range: 'slide', drop: 'drag', press: 'key' };
  // A step as { op, call, value }, and for some words in a long text also `old`, the words that stand there. Arguments may stand on their own, ['click', 'open', 'b7'] for open('b7'), and a text may stand in the call, ['type', "setName('Ann')"].
  function read(step) {
    const [given, name, ...rest] = step.map(each => (typeof each === 'string' ? each : each ?? '')), op = ALIAS[given] || given, quoted = all => all.map(each => (typeof each === 'string' ? `'${each}'` : each));
    if (op.endsWith('click')) return { op, call: op === 'click' && ANSWERS[String(name).toLowerCase()] || (/\(/.test(name) ? name : `${name}(${quoted(rest).join(', ')})`) };
    if (op === 'replace') return { ...read(['type', name, ...rest.slice(0, -2), rest.at(-1)]), op, old: rest.at(-2) };
    if (!['type', 'select', 'slide'].includes(op)) return { op, call: name, value: rest[0] };
    const inside = literals(String(name));
    if (!rest.length && inside.length) return { op, call: `${verb(name)}(${[...quoted(inside.slice(0, -1)), 'value'].join(', ')})`, value: inside.at(-1) };
    const value = rest.pop();
    return { op, call: rest.length && !/\(/.test(name) ? `${name}(${[...quoted(rest), 'value'].join(', ')})` : name, value };
  }

  const placeless = call => usual(call).replace(/(,-?\d+(?:\.\d+)?)+\)$/, ')');
  const only = list => (new Set(list.map(c => `${c.op} ${c.call}`)).size === 1 ? list[0] : undefined);
  const low = text => String(text ?? '').trim().toLowerCase();
  const aim = (changed = {}) => {
    const leaves = [], walk = (key, value) => { if (value && typeof value === 'object') Object.entries(value).forEach(([name, each]) => walk(name, each)); else leaves.push([low(key), low(value)]); };
    for (const [path, value] of Object.entries(changed)) walk(path.split('.').at(-1), value);
    return { used: new Set(), fits: (c, value) => literals(c.call).some(name => leaves.some(leaf => leaf[0] === low(name) && leaf[1] === low(value))) };
  };
  const SAVES = /^(?:save|ok|done|confirm|finish|submit|apply|rename|commit|end|stop)/i;
  function find(app, page, state, step, to = aim()) {
    const { op, call, value, old } = read(step);
    if (op === 'key') {
      if (call === 'escape') return page.querySelector(OVER) ? { op: 'key', keys: 'escape', call: 'dismiss()' } : null;
      if (call === 'enter') {
        const field = [...page.querySelectorAll('[data-onenter]')].find(el => state.sys?.typed && (el.dataset.oninput ?? el.dataset.onchange) === state.sys.typed) || page.querySelector('[autofocus][data-onenter]');
        if (field) return { op: 'key', keys: 'enter', call: field.dataset.onenter, el: field };
      }
      const own = KEYS.test(call) && app.keys[call];
      return own ? { op: 'key', keys: call, call: /\(/.test(own) ? own : `${own}()` } : null;
    }
    const kinds = OPS[op], wanted = usual(op === 'drag' ? value : call), options = controls(page), name = verb(call), given = literals(call);
    if (!kinds) return null;
    const clicks = options.filter(c => c.op.endsWith('click')), right = c => kinds.includes(c.op) && (c.op !== 'select' || [low(c.value), low(c.label)].includes(low(value)));
    const among = found => { const all = options.filter(c => right(c) && found(c)); return all.find(c => to.fits(c, value)) || all.find(c => !to.used.has(c.call)) || all[0]; };
    let found = among(c => usual(c.call) === wanted);
    if (!found && op.endsWith('click')) {
      const alike = clicks.filter(c => verb(c.call) === name);
      found = clicks.find(c => usual(c.call) === wanted) || only(clicks.filter(c => placeless(c.call) === placeless(call))) || (given.length ? only(alike.filter(c => literals(c.call)[0] === given[0])) : null) || only(alike.filter(c => c.op === op))
        || (/\((?:s|state)?\)$|^[\w$.]+$/.test(call) ? only(alike) : null);
      if (!found && state.sys?.typed) {
        const field = [...page.querySelectorAll('[data-onenter]')].find(el => (el.dataset.oninput ?? el.dataset.onchange) === state.sys.typed);
        if (field && (verb(field.dataset.onenter) === name || SAVES.test(name))) found = { op: 'key', keys: 'enter', call: field.dataset.onenter, el: field };
      }
    }
    if (!found && ['type', 'replace', 'select', 'slide'].includes(op)) {
      const word = low(call).replace(/^act\.|\W+$/g, ''), named = c => literals(c.call).some(each => low(each) === word) || low(verb(c.call)).endsWith(word), plain = /^[\w$.]+$/.test(call);
      found = among(c => verb(c.call) === name && literals(c.call).every(each => given.includes(each))) || among(c => verb(c.call) === name) || (plain ? among(named) : null)
        || (op === 'type' ? options.find(c => c.op === 'select' && [low(c.value), low(c.label)].includes(low(value)) && (verb(c.call) === name || plain && named(c))) : null)
        || only(clicks.filter(c => c.op === 'click' && verb(c.call) === name && low(literals(c.call).at(-1)) === low(value)));
    }
    if (!found) return null;
    if (op === 'drag') {
      const from = options.find(c => c.op === 'drag' && c.call === String(call));
      return from ? { ...found, value: String(call), start: from.start } : null;
    }
    if (op === 'replace') return replacing(found, String(old ?? ''), String(value ?? ''));
    return ['type', 'range', 'slide'].includes(found.op) ? { ...found, value: value === undefined ? found.value : String(value) } : found;
  }
  // The words that go in and out, and the place where they stand. They must stand there exactly once.
  function replacing(field, old, text) {
    const whole = field.el.value ?? field.el.textContent, at = whole.indexOf(old);
    if (!field.el.matches('textarea') || !old || !text || at < 0 || whole.indexOf(old, at + 1) >= 0) return null;
    return { ...field, value: whole.slice(0, at) + text + whole.slice(at + old.length), part: { old, text, at } };
  }
  function take(app, state, c) {
    const next = after(app, state, c, c.el);
    next.sys.typed = c.op === 'type' ? c.call : null;
    return next;
  }
  const bare = el => !!el && el.matches('button, [data-onclick]') && !/[\p{L}\p{N}]/u.test(el.textContent) && !!el.querySelector('svg, img');
  const plain = c => ({ op: c.op, call: c.call, ...(c.op === 'click' && bare(c.el) ? { bare: true } : {}), ...(c.start ? { start: c.start } : {}), ...(c.value !== undefined ? { value: c.value } : {}), ...(c.part ? { part: c.part } : {}), ...(c.label ? { label: c.label } : {}), ...(c.keys ? { keys: c.keys } : {}) });
  const again = c => (c.part ? ['replace', c.call, c.part.old, c.part.text] : c.op === 'key' ? ['key', c.keys] : c.op === 'drop' ? ['drag', c.value, c.call] : c.op === 'range' || c.op === 'slide' ? ['slide', c.call, c.value] : c.op.endsWith('click') ? [c.op, c.call] : [c.op, c.call, c.value]);
  const inputs = c => (c.op === 'type' ? 2 : c.op === 'select' ? 2 : 1);

  // What is open from the beginning, or was opened by mistake, is left without a yes to anything. Only what has a single button may be read and put away with it.
  const LEAVE = /close|dismiss|cancel|later|skip|not now|got it|\bno\b|^[×✕✖x]$|关闭|取消|稍后|以后|知道|跳过|忽略|暂不/i;
  const RISKY = /\b(?:ok|okay|yes|confirm|accept|agree|allow|save|delete|remove|clear|reset|send|submit|apply|update|install|restart|export|print|continue|proceed|finish|done|pay|publish|share)\b|确定|确认|接受|同意|允许|保存|删除|移除|清空|重置|发送|提交|应用|更新|安装|重启|导出|打印|继续|完成|支付|发布|分享/i;
  const READ = /^(?:ok|okay|got it|understood|close|dismiss|确定|好的?|我?知道了|关闭|[×✕✖x])$/i;
  const wordsOf = c => `${c.el.textContent.trim()} ${c.el.title || c.el.dataset.title || ''}`.trim();
  const leaves = c => !RISKY.test(wordsOf(c)) && LEAVE.test(/\p{L}/u.test(wordsOf(c)) ? wordsOf(c) : verb(c.call));
  const told = (el, box) => READ.test(el.textContent.trim()) && box.matches('[data-modal]') && box.querySelectorAll('[data-onclick]').length === 1;
  const ESCAPE = { op: 'key', keys: 'escape', call: 'dismiss()' };
  const wants = (steps, state) => !!state.ui.rtAsk && steps.some(step => usual(String(read(step).call)) === usual(state.ui.rtAsk.call));

  const NEEDLESS = /^(?:act\.)?(?:ok|yes|cancel|dismiss|close|hide|escape)\w*(?:\([^()]*\))?$/i;
  let patience = 0;
  function follow(app, state, steps, from = 0, to = aim()) {
    let skipped, ours = wants(steps, state);
    const way = [], states = [state], go = c => {
      const before = copy([state.data, state.ui]);
      state = take(app, state, c);
      if (['type', 'key'].includes(c.op) || copy([state.data, state.ui]) !== before) { way.push(plain(c)); states.push(state); }
    };
    const answer = () => {
      const buttons = draw(app, state).querySelectorAll('.rt-box button');
      if (buttons.length) go(ours || buttons.length === 1 ? { op: 'click', call: AGREE, el: buttons[buttons.length - 1] } : { op: 'click', call: REFUSE, el: buttons[0] });
      return buttons.length > 0;
    };
    const uncover = () => {
      const page = draw(app, state), over = page.querySelectorAll(OVER), count = over.length, top = over[count - 1];
      if (!top) return false;
      const ways = controls(page).filter(c => c.op === 'click' && top.contains(c.el) && (leaves(c) || told(c.el, top)));
      for (const c of top.matches('[data-popup]') ? [ESCAPE, ...ways] : [...ways, ESCAPE]) {
        let then;
        try { then = take(app, state, c); } catch { continue; }
        if (copy(then.data) === copy(state.data) && draw(app, then).querySelectorAll(OVER).length < count) { go(c); return true; }
      }
      return false;
    };
    const seek = step => find(app, draw(app, state), state, step, to);
    const bridge = step => {
      const tally = {};
      for (const c of controls(draw(app, state))) {
        if (!c.op.endsWith('click') || performance.now() > patience || (tally[verb(c.call)] = (tally[verb(c.call)] || 0) + 1) > 6) continue;
        let then;
        try { then = take(app, state, c); if (copy(then.data) !== copy(state.data) || !find(app, draw(app, then), then, step, to)) continue; } catch { continue; }
        go(c);
        return true;
      }
      return false;
    };
    for (let i = from; i < steps.length; i++) {
      let c = seek(steps[i]);
      while (!c && (answer() || uncover())) c = seek(steps[i]);
      if (!c && NEEDLESS.test(steps[i][1])) continue;
      if (!c && patience && bridge(steps[i])) c = seek(steps[i]);
      if (!c && patience && i + 1 < steps.length && (seek(steps[i + 1]) || bridge(steps[i + 1]))) { skipped ??= i; continue; }
      if (!c) return { way, state, states, missing: i };
      to.used.add(c.call);
      go(c);
      ours = true;
    }
    while (state.ui.rtAsk && answer());
    return { way, state, states, skipped };
  }

  function walk(app, state, way) {
    for (const step of way) {
      const page = draw(app, state), options = controls(page), alike = c => c.op === step.op && c.call === step.call && (['type', 'range', 'slide', 'drop'].includes(c.op) || String(c.value ?? '') === String(step.value ?? ''));
      const there = step.op === 'key' ? (step.keys === 'escape' ? page.querySelector(OVER) : step.keys !== 'enter' || find(app, page, state, ['key', 'enter'])?.call === step.call) : options.find(alike);
      if (!there || step.op === 'drop' && !options.some(c => c.op === 'drag' && c.call === step.value)) return null;
      state = take(app, state, { ...step, el: there.el });
    }
    return state;
  }
  function trim(app, start, wanted, way) {
    for (let i = way.length - 1; i >= 0; i--) {
      const less = way.toSpliced(i, 1);
      try { const end = walk(app, start, less); if (end && met(end, wanted)) way = less; } catch { /* the step is needed */ }
    }
    return way;
  }

  function shortest(app, start, wanted, steps, depth = 2, budget = 1500) {
    const seen = new Set([copy([start.data, start.ui])]), begun = performance.now();
    let level = [{ state: start, way: [], foreign: true }], best = null;
    if (met(start, wanted)) return [];
    const cost = way => way.reduce((sum, c) => sum + inputs(c), 0);
    for (let d = 0; d <= depth && !best; d++) {
      const next = [];
      for (const { state, way, foreign } of level) {
        if (performance.now() - begun > budget) return best;
        for (let from = steps.length - 1; from >= 0; from--) {
          let done;
          try { done = follow(app, state, steps, from); } catch { continue; }
          if (done.missing !== undefined || !met(done.state, wanted)) continue;
          const whole = [...way, ...done.way];
          if (!best || cost(whole) < cost(best)) best = whole;
          break;
        }
        if (d === depth || best) continue;
        let page;
        try { page = draw(app, state); } catch { continue; }
        const options = controls(page).filter(c => ['click', 'dblclick', 'rightclick'].includes(c.op) || c.op === 'type' && c.el.getAttribute('value'));
        const over = page.querySelector(OVER), menu = page.querySelector('[data-popup]'), usable = options.filter(c => !RISKY.test(wordsOf(c)) && !(foreign && over && c.el.closest(OVER) && !leaves(c)));
        for (const c of menu ? [ESCAPE, ...usable] : over ? [...usable.filter(leaves), ...usable.filter(c => !leaves(c)), ESCAPE] : usable) {
          let then;
          const step = c.op === 'type' ? { ...c, value: '' } : c;
          try { then = take(app, state, step); } catch { continue; }
          if (copy(then.data) !== copy(state.data)) continue;
          const id = copy([then.data, then.ui]);
          if (seen.has(id)) continue;
          seen.add(id);
          next.push({ state: then, way: [...way, plain(step)], foreign: foreign && !!over });
        }
      }
      level = next;
    }
    return best;
  }

  function reach(app, start, wanted, steps) {
    const way = shortest(app, start, wanted, steps);
    return way && trim(app, start, wanted, way);
  }

  // A step that opens one of several things of the same kind, though any other would do as well. Nobody can know from the request which one is meant.
  function arbitrary(app, state, wanted, way) {
    for (const [i, step] of way.entries()) {
      const others = step.op.endsWith('click') && literals(step.call).length ? controls(draw(app, state)).filter(c => c.op === step.op && c.call !== step.call && verb(c.call) === verb(step.call)).slice(0, 3) : [];
      for (const other of others) {
        try { const done = follow(app, take(app, state, other), way.slice(i + 1).map(again)); if (done.missing === undefined && met(done.state, wanted)) return step; } catch { /* the other one does not do */ }
      }
      state = walk(app, state, [step]);
      if (!state) return null;
    }
    return null;
  }
  const nearer = (was, now, wanted) => Object.entries(wanted.seen).some(([path, value]) => copy(valueAt(now.ui, path) ?? null) === copy(value) && copy(valueAt(was.ui, path) ?? null) !== copy(value));
  // Whether a wrong step can be taken back at once: nothing asks or tells anything after it, and in the end everything is as if it had not been done.
  function harmless(app, state, step, wanted, steps, end) {
    const c = controls(draw(app, state)).find(c => c.op === step.op && c.call === step.call && String(c.value ?? '') === String(step.value ?? ''));
    if (!c || RISKY.test(wordsOf(c))) return false;
    const then = take(app, state, c), way = !then.ui.rtAsk && then.ui.rtNote === undefined && reach(app, then, wanted, steps), last = way && walk(app, then, way);
    return !!last && copy(last.ui) === copy(end.ui);
  }
  // The way without one of the things that are filled in, up to a button that then does nothing but say so. Afterwards the application still waits for what is missing.
  function early(app, state, way) {
    const last = way.findLastIndex(c => ['click', 'key'].includes(c.op)), open = at => draw(app, at).querySelectorAll('[data-modal]').length;
    for (let i = last - 1; i >= 0; i--) {
      if (!['type', 'select'].includes(way[i].op) || way[i].part) continue;
      const less = way.slice(0, last).toSpliced(i, 1);
      try {
        const before = walk(app, state, less), then = before && walk(app, before, [way[last]]);
        if (then && copy(then.data) === copy(state.data) && copy(then.ui) !== copy(before.ui) && !then.ui.rtAsk && open(then) === open(before) && RT.html(app, clone(then)).length > RT.html(app, clone(before)).length + 10) return [...less, way[last]];
      } catch { /* another one, then */ }
    }
    return null;
  }
  // Whether a part of what is asked for looks the same before and after, such as a branch of a tree that is open from the beginning although nothing says so in the state.
  function unseen(app, start, end, views) {
    const alike = (state, view, other) => { const changed = clone(state); for (const path of Object.keys(view)) put(changed.ui, path, valueAt(other.ui, path)); return RT.html(app, changed) === RT.html(app, clone(state)); };
    return views.some(view => alike(start, view, end) && alike(end, view, start));
  }

  // What an application writes down for itself, such as a history or the item that was open last, may change along the way without being asked for.
  const ASIDE = /(^|\.)(selected\w*|active\w*|history|logs?|activity|activities|audit\w*|recent\w*|updatedAt|updated|modified\w*|lastModified|lastUpdated|lastSaved|nextId|seq|notifications?|toasts?)(\.|$)/i;
  function sentence(g, states, p) {
    let text, broken;
    for (const state of states) {
      try { text = g.result(clone(state), p); } catch (error) { broken = error; continue; }
      if (typeof text === 'string' && !/undefined|\[object|NaN/.test(text)) return text.trim().replace(/^"((?:[^"]|(?<=[\s(])"[^"]+")*)"$/, '$1');
    }
    if (text === undefined && broken) throw broken;
    return text;
  }
  function lineUp(before, goal, have) {
    if (!before || !goal || !have || typeof have !== 'object') return have;
    if (!Array.isArray(have)) return Object.fromEntries(Object.entries(have).map(([key, value]) => [key, lineUp(before[key], goal[key], value)]));
    if (!Array.isArray(before) || !Array.isArray(goal)) return have;
    if (goal.length === before.length || goal.length !== have.length || ![...goal, ...have].every(each => each?.id !== undefined)) return have.map((each, i) => lineUp(before[i], goal[i], each));
    const known = new Set(before.map(each => each?.id)), rest = have.filter(each => !known.has(each.id));
    return goal.map(each => (known.has(each.id) ? have.find(one => one.id === each.id) ?? null : rest.shift() ?? null));
  }
  const scalar = value => value === null || typeof value !== 'object';
  const alike = (a, b) => scalar(a) && scalar(b) && a != null && b != null && low(a) === low(b);
  const computed = value => typeof value === 'number' || typeof value === 'string' && /^[^\p{L}\p{N}]{0,3}\d[\d\s.,:/-]*[^\p{L}\p{N}]{0,2}[\p{L}%]{0,6}$/u.test(value);
  const GIVEN = /(^|\.)(\w*id|key|uid|no|code|number|created\w*|updated\w*|added\w*|date|time|order|index|position)$/i;
  const NOTICE = /(^|\.)(\w*toast\w*|notice|flash|snack\w*|message)(\.|$)/i;

  // What is wrong in a state if `goal` is wanted. The steps show what the application really does. They are right where the goal is only inexact: 63 and "63", the
  // place of a new thing in a list, what the application itself writes into a new thing, and numbers that it works out. What the sentence says must be so.
  function judged(state, goal, result) {
    const changed = differences(state.data, goal.data), all = differences(state.ui, goal.ui), look = !Object.keys(changed).length, kept = Object.keys(all).filter(path => !NOTICE.test(path));
    const placed = (path, value) => (value && Number.isFinite(value.x) && Number.isFinite(value.y) ? Object.entries(value).filter(([key]) => !['x', 'y'].includes(key)).map(([key, each]) => [`${path}.${key}`, each]) : [[path, value]]);
    const seen = Object.fromEntries((kept.length ? kept : Object.keys(all)).flatMap(path => placed(path, all[path])));
    const claimed = value => typeof result === 'string' && value !== '' && value != null && new RegExp(`(^|[^\\p{L}\\p{N}])${String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\p{L}\\p{N}])`, 'iu').test(result);
    const fresh = path => path.split('.').some((key, i, keys) => {
      if (!/^\d+$/.test(key)) return false;
      const were = valueAt(state.data, keys.slice(0, i).join('.')), are = valueAt(goal.data, keys.slice(0, i).join('.')), it = are?.[key];
      return Array.isArray(were) && Array.isArray(are) && are.length > were.length && it !== undefined && !were.some(each => (it?.id !== undefined ? each?.id === it.id : copy(each) === copy(it)));
    });
    const at = (data, path) => (path ? valueAt(data, path) : data), equal = (a, b) => copy(a ?? null) === copy(b ?? null) || alike(a, b);
    const allowed = (path, is, was, some, exact) => alike(is, was) || fresh(path) && scalar(was ?? null) && !claimed(was) && (!exact || was == null || was === '' || GIVEN.test(path)) || some && computed(is) && computed(was) && !claimed(is) && !claimed(was);
    const off = (data, exact) => {
      const some = Object.entries(changed).some(([path, was]) => equal(at(data, path), was));
      return Object.entries(differences(goal.data, data)).filter(([path, is]) => (path in changed || !ASIDE.test(path)) && !allowed(path, is, at(goal.data, path), some, exact));
    };
    return { changed, seen, look, claimed, wrong(end, exact) {
      if (!look && copy(end.data) === copy(state.data)) return Object.entries(changed).map(([path, was]) => [`data.${path}`, at(end.data, path), was]);
      const [least] = [off(end.data, exact), off(lineUp(state.data, goal.data, end.data), exact)].sort((a, b) => a.length - b.length);
      return [...least.map(([path, is]) => [`data.${path}`, is, at(goal.data, path)]), ...(look ? Object.entries(seen).filter(([path, was]) => !equal(valueAt(end.ui, path), was)).map(([path, was]) => [`ui.${path}`, valueAt(end.ui, path) ?? null, was]) : [])];
    } };
  }
  const texts = new Map();
  // All words that a state shows, also those that are further down in a list.
  function text(app, state) {
    const key = copy([state.data, state.ui]);
    if (!texts.has(key)) {
      const page = draw(app, state), walk = document.createTreeWalker(page, NodeFilter.SHOW_TEXT), found = [];
      while (walk.nextNode()) found.push(walk.currentNode.data);
      for (const el of page.querySelectorAll('input, textarea, option, [title], [placeholder], [aria-label]')) found.push(el.getAttribute('value'), el.value, el.title, el.getAttribute('placeholder'), el.getAttribute('aria-label'));
      const raw = found.filter(Boolean).join('\n').toLowerCase();
      texts.set(key, { raw, plain: plainly(raw) });
    }
    return texts.get(key);
  }
  const word = value => new RegExp(`(?<![\\p{L}\\p{N}])${low(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}])`, 'gu');
  const shown = (views, value) => views.some(({ raw, plain }) => word(value).test(raw) || plainly(value).length > 5 && plain.includes(plainly(value)));

  // Every list in the data. An object that has only entries is a list too.
  function lists(at, path = '', out = []) {
    if (!at || typeof at !== 'object') return out;
    const each = Object.values(at);
    if (path && each.length > 1 && each.every(one => one && typeof one === 'object' && !Array.isArray(one))) out.push(path);
    for (const [key, one] of Object.entries(at)) lists(one, path ? `${path}.${key}` : key, out);
    return out;
  }
  const keyed = (list, other) => new Map(Object.entries(list).map(([at, one]) => [one?.id !== undefined ? low(one.id) : !Array.isArray(list) ? at : list.length === other?.length ? `#${at}` : copy(one), one]));
  const values = one => Object.entries(one).filter(([, value]) => ['string', 'number'].includes(typeof value) && low(value).length > (typeof value === 'string' ? 1 : 0));
  // What came into a list of plain values and what went, such as the open branches of a tree, for each of the paths that lies in such a list.
  function swaps(was, is, paths) {
    const all = [...new Set(paths.map(path => path.replace(/\.\d+$/, '')))].map(path => [path, valueAt(was, path), valueAt(is, path)]);
    return new Map(all.filter(([, a, b]) => [a, b].every(list => Array.isArray(list) && list.every(scalar))).map(([path, a, b]) => [path, { came: b.filter(one => !a.includes(one)), went: a.filter(one => !b.includes(one)) }]));
  }
  // How many letters two names have in common, in the same order.
  function common(a, b) {
    let row = Array(b.length + 1).fill(0);
    for (const x of a) { const next = [0]; for (let j = 0; j < b.length; j++) next.push(x === b[j] ? row[j] + 1 : Math.max(row[j + 1], next[j])); row = next; }
    return row.at(-1);
  }
  const NAMES = ['name', 'title', 'label', 'subject'], nameOf = one => low(NAMES.map(key => one[key]).find(value => typeof value === 'string') ?? values(one).find(([key, value]) => key !== 'id' && /\p{L}/u.test(value))?.[1]);
  const mixed = (a, b) => a !== b && Math.min(a.length, b.length) > 2 && 2 * common([...a.slice(0, 60)], [...b.slice(0, 60)]) / (Math.min(60, a.length) + Math.min(60, b.length)) >= 0.75;
  // How much of an entry is in a new one, which is most for the entry that the new one is a copy of.
  const likeness = (one, made) => values(one).filter(([key]) => key !== 'id').reduce((sum, [key, value]) => sum + (low(made[key]) === low(value) ? 1 : low(made[key]).includes(low(value)) ? 0.9 : 0), 0);
  // Whether the sentence is about the entry of a list that changes. It has to name it with words that the user can see and that fit no other entry of the list.
  function naming(app, state, done, seen, result) {
    const look = Object.keys(seen).length > 0, views = [state, done.state, ...(done.states ?? [])];
    const swapped = swaps(state.ui, done.state.ui, Object.keys(seen)), picked = new Set([...swapped.values()].flatMap(({ came, went }) => [...came, ...went]).concat(Object.entries(seen).filter(([path]) => !swapped.has(path.replace(/\.\d+$/, ''))).flatMap(([path, value]) => [path.split('.').at(-1), value]))
      .filter(value => scalar(value) && typeof value !== 'boolean').map(low));
    const found = lists(state.data).map(path => [path, valueAt(state.data, path), valueAt(done.state.data, path)]).map(([path, were, are]) => [path, keyed(were, are), are && typeof are === 'object' ? keyed(are, were) : new Map()]);
    const claims = new Set(), all = new Set(found.flatMap(([, entries]) => [...entries.values()].flatMap(values).map(([, value]) => low(value))).filter(value => low(result).includes(value)));
    let rest = low(result);
    for (const value of [...all].sort((a, b) => b.length - a.length)) if (word(value).test(rest)) { claims.add(value); rest = rest.replace(word(value), ' '); }
    const claimed = one => values(one).filter(([, value]) => claims.has(low(value))), title = one => values(one).find(([key, value]) => key !== 'id' && /\p{L}/u.test(value))?.[1] ?? null;
    const readable = one => claimed(one).filter(([key, value]) => key !== 'id' || !/\p{L}.*\d/u.test(value) || shown(views.map(each => text(app, each)), value));
    const wantedOnes = new Set(), collect = value => { if (value && typeof value === 'object') Object.values(value).forEach(collect); else wantedOnes.add(low(value)); };
    collect([seen, Object.keys(seen).map(path => path.split('.').at(-1)), differences(state.data, done.state.data)]);
    const open = new Set(Object.values(state.ui).filter(value => typeof value === 'string').map(low)), told = plainly(result), placed = /\b(first|last|oldest|newest|latest|earliest|top|bottom|next|only|all|every|each)\b|第一|最后|最早|最新|最近|最旧|全部|所有|唯一/i.test(result);
    let named = false, other, several, unseen, silent, idle, moved = false, near = false;
    for (const [, before, after] of found) {
      const changed = ([key, one]) => !after.has(key) || Object.keys(differences(one, after.get(key))).some(name => !ASIDE.test(name));
      const added = [...after].filter(([key]) => !before.has(key)).map(([, one]) => one), touched = [...before].filter(each => (look ? picked.has(each[0]) : changed(each))).map(([, one]) => one), others = [...before.values()].filter(one => !touched.includes(one));
      const fits = said => others.some(one => said.every(([, value]) => values(one).some(([, its]) => low(its) === low(value))));
      const stranger = others.map(one => claimed(one).find(([key, value]) => others.filter(each => low(each[key]) === low(value)).length === 1)).find(Boolean)?.[1];
      const spoken = others.find(one => claimed(one).some(([, value]) => value === stranger));
      if (added.length || touched.length) moved = true;
      else if (stranger !== undefined && ![stranger, spoken.id, ...values(spoken).map(([, value]) => value)].some(value => wantedOnes.has(low(value)))) idle ??= stranger;
      if (added.length) {
        const own = added.flatMap(values).map(([, value]) => low(value)), most = Math.max(...others.map(one => likeness(one, added[0])));
        const source = others.find(one => claimed(one).some(([, value]) => value === stranger) && likeness(one, added[0]) === most);
        if (source) named ||= readable(source).length > 0;
        else if (stranger !== undefined && !own.some(value => word(value).test(low(result)) || value.includes(low(stranger)))) other ??= [stranger, title(added[0])];
        if (source && !named) unseen ??= stranger;
        continue;
      }
      if (touched.length && touched.length < 4) near ||= touched.some(one => others.some(each => mixed(nameOf(one), nameOf(each))));
      for (const one of touched) {
        const said = claimed(one), clear = readable(one);
        if (clear.length && !fits(clear)) named = true;
        else if (clear.length) several ??= clear.map(([, value]) => value);
        else if (said.length) unseen ??= said[0][1];
        else if (!placed && touched.length === 1 && before.size > 2 && typeof one.id === 'string' && !open.has(low(one.id)) && !values(one).some(([, value]) => plainly(value).length > 3 && told.includes(plainly(value)))) silent ??= title(one) ?? one.id;
      }
      if (touched.length && stranger !== undefined) other ??= [stranger, title(touched[0])];
    }
    return { named, near, other, several, unseen, silent, idle: moved ? undefined : idle };
  }

  const NUMBER = /(?<![\w#.:/-]|[A-Z]\w* )\d+(?:,\d{3})*(?:\.\d+)?(?![\d:/-])(?![a-z]*\d)/g, DATE = /\d{4}-\d{2}-\d{2}/g, UPWARD = /\bascend|\blow(?:est)? to high|small(?:est)? to larg|(?:oldest|earliest) first|\ba to z\b|从小到大|从低到高|从旧到新|从早到晚|升序|正序/i, DOWNWARD = /\bdescend|\bhigh(?:est)? to low|larg(?:est)? to small|(?:newest|latest|most recent) first|\bz to a\b|从大到小|从高到低|从新到旧|从晚到早|降序|倒序/i;
  const figure = value => (typeof value === 'number' ? value : typeof value === 'string' && /^\s*[¥$€£]?\s*-?\d+(?:,\d{3})*(?:\.\d+)?\s*[%\p{L}°]{0,4}\s*$/u.test(value) ? Number(value.replace(/[^\d.-]/g, '')) : null);
  const scalars = (at, path = '') => (at && typeof at === 'object' ? Object.entries(at).flatMap(([key, value]) => scalars(value, path ? `${path}.${key}` : key)) : [[path, at]]);
  function direction([path, value]) {
    if (!/sort|order/i.test(path)) return 0;
    const last = path.split('.').at(-1), flag = typeof value === 'boolean';
    if (flag && /asc|desc/i.test(last)) return value === /asc/i.test(last) ? 1 : -1;
    return /^(asc|ascending|up)$/i.test(value) ? 1 : /^(desc|descending|down)$/i.test(value) ? -1 : 0;
  }
  // What a sentence says though something else is there at the end: the value from before ("the volume is 50" where it goes from 50 to 60), the other direction or column of a table, or what a new entry has not got.
  function belied(state, end, paths, look, result) {
    const bare = result.replace(/"[^"]*"|“[^”]*”/g, ' '), numbers = [...bare.replace(DATE, ' ').matchAll(NUMBER)].map(([text]) => Number(text.replace(/,/g, ''))), says = value => new RegExp(`(^|[^\\p{L}\\p{N}])${String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\p{L}\\p{N}])`, 'iu').test(result);
    const [was, is] = look ? [state.ui, end.ui] : [state.data, end.data];
    const moved = path => path.split('.').some((key, i, keys) => { const [a, b] = [was, is].map(at => valueAt(at, keys.slice(0, i).join('.')) ?? at); return Array.isArray(a) && (!Array.isArray(b) || a.length !== b.length || a[key]?.id !== b[key]?.id); });
    for (const path of paths.filter(path => !moved(path))) {
      const [a, b] = [valueAt(was, path), valueAt(is, path)];
      if (figure(a) !== null && figure(b) !== null && figure(a) !== figure(b) && numbers.includes(figure(a)) && !numbers.includes(figure(b))) return `result says ${a}, which is ${path} from before. At the end it is ${b}`;
      if (typeof a === 'string' && typeof b === 'string' && /\p{L}{3}/u.test(a) && !/\s/.test(a) && says(a) && !says(b)) return `result says ${copy(a)}, which is ${path} from before. At the end it is ${copy(b)}`;
    }
    const turns = scalars(end.ui).map(direction).filter(Boolean), said = UPWARD.test(bare) - DOWNWARD.test(bare);
    if (said && turns.length && turns.every(turn => turn !== said)) return `result says that the order is ${said > 0 ? 'ascending' : 'descending'}, but at the end it is the other way round`;
    const columns = new Set(lists(state.data).flatMap(path => Object.values(valueAt(state.data, path)).slice(0, 3)).flatMap(each => Object.keys(each)).filter(key => key.length > 3).map(low));
    for (const path of look ? paths : []) {
      const column = valueAt(end.ui, path), by = /\bby\b(.*)/i.exec(bare)?.[1].toLowerCase() ?? '';
      if (!/sort|order/i.test(path) || typeof column !== 'string' || direction([path, column]) || !columns.has(low(column)) || by.includes(low(column))) continue;
      const other = [...columns].find(key => new RegExp(`\\b${key}\\b`).test(by));
      if (other) return `result says that the list is sorted by ${other}, but at the end it is sorted by ${column}`;
    }
    const added = lists(end.data).flatMap(path => { const before = valueAt(state.data, path), after = valueAt(end.data, path); return Array.isArray(before) && Array.isArray(after) && after.length > before.length ? after.filter(each => !before.some(one => (each.id !== undefined ? one.id === each.id : copy(one) === copy(each)))) : []; });
    if (added.length) {
      const got = scalars(added).map(([, value]) => value), held = copy(added), lost = numbers.find(n => !got.some(value => figure(value) === n) && !new RegExp(`(?<![\\d.])${String(n).replace('.', '\\.')}(?![\\d.]*\\d)`).test(held));
      if (lost !== undefined) return `result says ${lost}, but the new entry has no such number: ${held.slice(0, 200)}`;
      const day = [...result.matchAll(DATE)].map(([text]) => text).find(text => !held.includes(text));
      if (day && held.search(DATE) >= 0) return `result says ${day}, but the new entry has another date: ${held.slice(0, 200)}`;
    }
    return null;
  }

  function finish(app, done, right) {
    const early = done.states.findIndex(state => right(state));
    if (early > 0) return { way: done.way.slice(0, early), state: done.states[early] };
    const page = draw(app, done.state), over = [...page.querySelectorAll(OVER)].at(-1), field = [...page.querySelectorAll('[data-onenter]')].find(el => done.state.sys?.typed && (el.dataset.oninput ?? el.dataset.onchange) === done.state.sys.typed);
    const clicks = controls(page).filter(c => c.op === 'click' && (!over || over.contains(c.el))).slice(0, 80).map(c => ['click', c.call]);
    for (const step of [...(field ? [['key', 'enter']] : []), ...clicks]) {
      if (performance.now() > patience) return null;
      try {
        const more = follow(app, done.state, [step]);
        if (more.missing === undefined && right(more.state, true)) return { way: [...done.way, ...more.way], state: more.state };
      } catch { continue; }
    }
    return null;
  }

  function shorten(app, g, state, done, right) {
    const tried = kept => {
      if (kept.length === done.way.length || performance.now() > patience) return null;
      try { const less = follow(app, state, kept.map(i => again(done.way[i]))); return less.missing === undefined && less.way.length <= kept.length && right(less.state) ? less : null; } catch { return null; }
    };
    let kept = done.way.map((_, i) => i), best = done;
    if (g.kept && g.kept.at(-1) < done.way.length && (best = tried(g.kept))) return best;
    best = done;
    for (const size of [2, 1]) for (let i = kept.length - size; i >= 0; i--) {
      if (kept.length <= size) break;
      const fewer = kept.toSpliced(i, size), less = tried(fewer);
      if (less) { kept = fewer; best = less; }
    }
    g.kept = kept;
    return best;
  }

  const stepsOf = (g, p, state, given = p) => g.known.get(copy(p)) ?? g.steps(state, given);
  function outcome(app, g, data, p) {
    const first = RT.initial, state = { data: clone(data), ui: first.ui }, target = clone(state);
    let steps, result, done;
    const given = p?.none ? new Proxy(p, { get: (at, key) => { if (typeof key === 'string' && !(key in at)) throw new Error(`choices is empty, so there is no ${key}`); return at[key]; } }) : p;
    try { g.goal(target, given); steps = stepsOf(g, p, clone(state), given); result = sentence(g, [state, target], given); } catch (error) { return { problem: `fails for ${copy(p)}: ${error.name}: ${error.message}` }; }
    if (!Array.isArray(steps) || !steps.length) return { problem: 'there are no steps' };
    const odd = steps.map(read).flatMap(step => (step.op === 'type' ? [step.value] : step.op === 'replace' ? [step.old, step.value] : [])).find(text => text !== '' && (!SAID.test(text) || spelled(String(text))));
    if (odd !== undefined) return { problem: `the text ${copy(odd) ?? 'of a type step is missing, or'} cannot be said aloud and typed from hearing: use words, or a plain number, time or date` };
    const goal = clone(target), judge = judged(state, goal, result), { changed, seen, look } = judge, right = (end, exact = false) => !judge.wrong(end, exact).length;
    const notice = look && Object.entries(differences(state.ui, goal.ui)).find(([path, value]) => value && NOTICE.test(path));
    if (notice) return { problem: `goal changes nothing but what is selected and shows a notice (${copy(notice[1]).slice(0, 80)}), so that nobody can see afterwards whether it was done. Ask for something else` };
    if (look && right({ ...clone(state), sys: {} })) return { problem: `goal changes nothing in the state for ${copy(p)}. If nothing in the state changes, ask for something else` };
    try { done = follow(app, { ...clone(state), sys: {} }, steps, 0, aim({ ...changed, ...seen })); } catch (error) { return { problem: `the steps fail for ${copy(p)}: ${error.name}: ${error.message}` }; }
    if (done.missing !== undefined || !right(done.state)) {
      const better = patience ? finish(app, done, right) : null, missing = done.missing ?? done.skipped;
      if (!better && missing !== undefined) return { problem: `step ${missing + 1}, ${copy(steps[missing])}, finds no such control. The screen has at that moment: ${menu(controls(draw(app, done.state)), 420)}` };
      if (!better) return { problem: `for ${copy(p).slice(0, 120)} the steps and goal do not lead to the same state: ${judge.wrong(done.state).slice(0, 4).map(([path, is, was]) => `${path} is ${copy(is ?? null).slice(0, 80)} after the steps, but ${copy(was ?? null).slice(0, 80)} after goal`).join('; ')}. Correct whichever is wrong` };
      done = better;
    }
    if (patience && !g.known.has(copy(p))) {
      const last = done.way.at(-1), less = shorten(app, g, { ...clone(state), sys: {} }, done, right);
      if (last.op !== 'key' && ![AGREE, REFUSE].includes(last.call) && !NEEDLESS.test(last.call) && !less.way.some(c => copy(again(c)) === copy(again(last)))) return { problem: `goal is reached before the last step, ${copy(again(last))}, for ${copy(p).slice(0, 120)}. Put into goal what that step changes, or leave the step out` };
      done = less;
    }
    if (look) for (const path of Object.keys(seen)) seen[path] = valueAt(done.state.ui, path) ?? null;
    if (typeof result !== 'string' || /undefined|\[object|NaN/.test(result)) return { problem: `result is wrong for ${copy(p)}: ${result}` };
    if (COUNTED.test(result.replace(/"[^"]*"|“[^”]*”/g, ''))) return { problem: `result tells how many there are (${result.slice(0, 120)}), which the user learns only afterwards. Leave the number out` };
    if (/\btoggl/i.test(result)) return { problem: `result says that something is toggled (${result.slice(0, 120)}), which leaves open how it is then. Say how it is at the end, such as on, off, shown, hidden, open or closed` };
    const [had, has, paths] = look ? [state.ui, done.state.ui, Object.keys(seen)] : [state.data, done.state.data, Object.keys(changed)], swapped = [...swaps(had, has, paths)];
    const flags = swapped.length === 1 && paths.every(path => path.startsWith(`${swapped[0][0]}`)) && swapped[0][1].came.length + swapped[0][1].went.length === 1 ? [[swapped[0][0], swapped[0][1].came.length === 1]] : Object.entries(look ? seen : changed).filter(([path]) => !ASIDE.test(path));
    const stated = result.replace(/"[^"]*"|“[^”]*”/g, '');
    if (flags.length === 1 && typeof flags[0][1] === 'boolean' && !INVERSE.test(flags[0][0]) && (flags[0][1] ? OFF : ON).test(stated) && !(flags[0][1] ? ON : OFF).test(stated)) return { problem: `result says "${result.slice(0, 120)}", but ${flags[0][0]} is ${flags[0][1]} at the end` };
    if (look && READS.test(g.id) && !SEEN.test(stated)) return { problem: `goal only shows something, but result says how it has been all the time (${result.slice(0, 120)}), so that the user would ask for nothing. Say what is open, shown or selected at the end` };
    const wrong = belied(state, done.state, paths.filter(path => !ASIDE.test(path)), look, result);
    if (wrong) return { problem: `${wrong}, for ${copy(p).slice(0, 120)}. Say in the sentence what is there at the end, or change goal and steps so that it comes true` };
    const known = copy(state.data), entered = new Set(done.way.map(c => low(c.value))), own = [];
    const collect = (value, key = '') => {
      if (value && typeof value === 'object') Object.entries(value).forEach(([name, each]) => collect(each, name));
      else if ((/^(\w*id|key|no|code|number)$/i.test(key) || /^\p{L}{1,6}[-_ ]?\d[\d-]+$/u.test(value)) && !known.includes(String(value)) && !entered.has(low(value)) && judge.claimed(value)) own.push(value);
    };
    Object.values(differences(state.data, done.state.data)).forEach(value => { if (value && typeof value === 'object') collect(value); });
    if (own.length) return { problem: `result says ${copy(own[0])}, which the application gives the new thing by itself, so that the user cannot ask for it. Leave it out` };
    const often = done.way.find(c => c.op === 'click' && done.way.filter(d => d.call === c.call).length > 2);
    if (often && !Object.values({ ...changed, ...seen }).some(value => computed(value) && judge.claimed(value))) return { problem: `${often.call} is clicked several times, but result does not say how much it is at the end. The user would have to ask for the number: put it into the sentence` };
    const said = plainly(result), unsaid = done.way.filter(c => ['type', 'select', 'range'].includes(c.op) && c.value !== '' && !(c.part ? said.includes(plainly(c.part.text)) && said.includes(plainly(c.part.old)) : [c.value, c.label].some(text => text && said.includes(plainly(text)))));
    if (unsaid[0]?.part) return { problem: `${copy(unsaid[0].part.old)} is replaced by ${copy(unsaid[0].part.text)}, but result does not have both for ${copy(p).slice(0, 120)}` };
    if (unsaid.length) return { problem: `${copy(unsaid[0].label || unsaid[0].value)} is ${unsaid[0].op === 'type' ? 'typed' : 'chosen'}, but result does not say so for ${copy(p).slice(0, 120)}. The user would have to ask for it: put it into the sentence, or leave the step out` };
    const about = naming(app, state, done, look ? seen : {}, result);
    if (about.idle) return { problem: `result says ${copy(about.idle)}, but nothing of it is chosen or changes, neither in the data nor in ui. Put it into goal, or leave it out of the sentence` };
    if (!about.named && about.unseen) return { problem: `result says ${copy(about.unseen)}, which is on no screen, so that the user cannot know it. Name the thing as the screen does` };
    if (!about.named && about.several) return { problem: `result names ${about.several.map(copy).join(' and ')}, but there are others like that. Say something that only this one has, or leave it out of choices` };
    if (!about.named && about.other) return { problem: `result says ${copy(about.other[0])}, but for ${copy(p).slice(0, 120)} it is ${copy(about.other[1] ?? null)} that changes. Take the name from the choice p` };
    if (!about.named && about.silent) return { problem: `result says ${copy(result.slice(0, 120))}, but not that it is about ${copy(about.silent)}. Name what the steps choose, or leave it out of the goal` };
    steps = done.way.map(again);
    return { named: about.named, near: about.near, bare: done.way.some(c => c.bare), steps, typed: steps.map(read).filter(step => ['type', 'replace'].includes(step.op) && step.value !== '').map(step => String(step.value)), result, data: clone(done.state.data), seen: look ? seen : {}, look, inputs: done.way.reduce((sum, c) => sum + inputs(c), 0) };
  }

  function combine(app, list, picks) {
    const goals = compile(list), first = RT.initial, seen = {}, touched = new Set(), views = [], asked = [], steps = [], typed = [];
    let data = first.data;
    for (const [id, p] of picks) {
      const g = goals.find(g => g.id === id);
      if (!g.choices({ data: clone(data), ui: first.ui }).some(c => copy(c) === copy(p))) return null;
      const got = outcome(app, g, data, p);
      if (got.problem) return null;
      for (const path of Object.keys(differences(data, got.data)).filter(path => !ASIDE.test(path))) { if (touched.has(path)) return null; touched.add(path); }
      if (Object.keys(got.seen).some(path => path in seen)) return null;
      Object.assign(seen, got.seen);
      if (got.look) views.push(got.seen);
      asked.push(got.result);
      steps.push(...got.steps);
      typed.push(...got.typed);
      data = got.data;
    }
    return { wanted: { data, seen }, steps, asked, views, typed };
  }
  function reached(app, list, picks) {
    const made = combine(app, list, picks), state = made && { data: made.wanted.data, ui: RT.initial.ui };
    if (made) for (const [path, value] of Object.entries(made.wanted.seen)) put(state.ui, path, value);
    return state;
  }
  function put(at, path, value) {
    const keys = path.split('.'), end = keys.pop();
    for (const key of keys) at = at[key] ??= {};
    at[end] = value;
  }

  function prove(list, p) {
    const [g] = compile(list);
    patience = performance.now() + PATIENCE;
    try { return g.broken ? { problem: g.broken } : outcome(RT.make(), g, RT.initial.data, p); } finally { patience = 0; }
  }
  function verify(list, most) {
    const app = RT.make(), first = RT.initial, out = [];
    patience = performance.now() + PATIENCE;
    for (const g of compile(list)) {
      const row = { id: g.id, cases: [], problems: [] }, told = new Set();
      out.push(row);
      const bad = text => { const id = text.replace(/'[^']*'|"[^"]*"|\d+/g, '#').slice(0, 60); if (!told.has(id) && told.size < 2) row.problems.push(text); told.add(id); };
      if (g.broken) { bad(`the code of this entry fails: ${g.broken}`); continue; }
      let choices;
      try { choices = g.choices(clone(first)); } catch (error) { bad(`choices fails: ${error.message}`); continue; }
      if (!Array.isArray(choices)) { bad('choices does not return an array'); continue; }
      const spread = choices.length <= most ? choices : Array.from({ length: most }, (_, i) => choices[Math.floor(i * choices.length / most)]);
      for (const p of spread) {
        let got;
        try { got = outcome(app, g, first.data, p); } catch (error) { got = { problem: `the page cannot be drawn after the steps for ${copy(p).slice(0, 120)}: ${error.name}: ${error.message}` }; }
        if (got.problem) { bad(p?.none ? `choices is empty in the first state, and without a choice: ${got.problem}` : got.problem); continue; }
        g.known.set(copy(p), got.steps);
        row.cases.push({ p, result: got.result, typed: got.typed, inputs: got.inputs, look: got.look, near: got.near, bare: got.bare, steps: got.steps, named: got.named, there: { data: got.data, seen: got.seen }, end: copy([got.data, got.seen]) });
      }
      const alone = c => c.named || !row.cases.some(d => d.result === c.result && d.end !== c.end), lost = row.cases.find(c => !alone(c));
      if (lost) bad(`result is the same for several choices, though different things change: ${lost.result.slice(0, 120)}. Say what p is`);
      row.cases = row.cases.filter(alone).map(({ named, end, there, ...c }, i, all) => (i === 0 || i === all.length - 1 ? { ...c, there } : c));
    }
    patience = 0;
    return { goals: out, first: { data: first.data, ui: first.ui } };
  }
  return { compile, verify, prove, bare, early, reach, follow, met, differences, find, take, inputs, plain, combine, reached, stepsOf, arbitrary, unseen, harmless, nearer, walk, leaves, told, spelled };
})();
