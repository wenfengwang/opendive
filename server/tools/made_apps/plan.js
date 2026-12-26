// Finds out whether the goals that a model wrote for an application can be reached the way it says, and finds the way to a goal from any screen.
const Plan = (() => {
  const { clone } = RT, { controls, after, draw, usual, verb, menu } = Probe;
  const OPS = { click: ['click'], dblclick: ['dblclick'], rightclick: ['rightclick'], type: ['type'], select: ['select'], slide: ['range', 'slide'], drag: ['drop'], key: ['key'] };
  const KEYS = /^(ctrl\+)?(alt\+)?(shift\+)?(enter|tab|escape|space|backspace|delete|home|end|pageup|pagedown|up|down|left|right|f\d+|[a-z0-9`\-=[\]\\;',./])$/;
  const SAID = /^(?:[\p{L}\p{M} .,'’&!?，。、！？-]+|\d+(?:[.,]\d+)?|\d{1,2}:\d{2}|\d{4}([-/])\d{1,2}\1\d{1,2})$/u;
  // A box that asks something is agreed to, unless a step says otherwise.
  const AGREE = 'rtAnswer(true)', ANSWERS = { ok: AGREE, yes: AGREE, cancel: 'rtAnswer(false)', no: 'rtAnswer(false)' };
  const OVER = '[data-modal], [data-popup]', PATIENCE = 25_000;
  const copy = text => JSON.stringify(text);

  // The goals as the model wrote them, each with the code that it needs. Mistakes that the model often makes are put right: a sentence in braces without
  // `return`, a sentence in place of a function, a semicolon at the end of an object, an array of cases in place of a function, and ${} in plain quotes.
  const compiled = new Map();
  const called = (g, name) => (...args) => (typeof g[name] === 'function' ? g[name](...args) : g[name]);
  // The sentence, which is the last thing in an entry, in the ways in which it may have been meant.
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

  // Where two states differ, as paths with the new value.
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
  // Whether a state is what was asked for: all of `data` as wanted, and what has to be seen.
  const met = (state, wanted) => copy(state.data) === copy(wanted.data) && Object.entries(wanted.seen).every(([path, value]) => copy(valueAt(state.ui, path) ?? null) === copy(value));

  const now = words => new RegExp(`\\b(?:is|are|now|been|turned|switched|set to)\\s+(?:${words})\\b(?!\\s+(?:the|an?|page|tab|in|at)\\b)`, 'i');
  const ON = now('on|open|opened|shown|visible|enabled|expanded|checked'), OFF = now('off|closed|hidden|disabled|collapsed|unchecked'), INVERSE = /collaps|hid|mute|lock|disab|clos|paus|fold|off|minimi|\bun|\bno/i;
  const COUNTED = /\b(show\w*|display\w*|list\w*|find\w*|found|contain\w*|only)\s+(only\s+|the\s+|all\s+|exactly\s+)*(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(\w+\s+){0,3}(entries|items|results|records|rows|matches|\w+s)\b/i;
  const plainly = text => String(text).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
  const literals = call => [...call.matchAll(/'([^']*)'|"([^"]*)"|\b(\d+(?:\.\d+)?)\b/g)].map(m => m[1] ?? m[2] ?? m[3]);

  const ALIAS = { contextmenu: 'rightclick', 'right-click': 'rightclick', doubleclick: 'dblclick', 'double-click': 'dblclick', input: 'type', change: 'select', range: 'slide', drop: 'drag', press: 'key' };
  // A step as { op, call, value }. Arguments may stand on their own, ['click', 'open', 'b7'] for open('b7'), and a text may stand in the call, ['type', "setName('Ann')"].
  function read(step) {
    const [given, name, ...rest] = step.map(each => (typeof each === 'string' ? each : each ?? '')), op = ALIAS[given] || given, quoted = all => all.map(each => (typeof each === 'string' ? `'${each}'` : each));
    if (op.endsWith('click')) return { op, call: op === 'click' && ANSWERS[String(name).toLowerCase()] || (/\(/.test(name) ? name : `${name}(${quoted(rest).join(', ')})`) };
    if (!['type', 'select', 'slide'].includes(op)) return { op, call: name, value: rest[0] };
    const inside = literals(String(name));
    if (!rest.length && inside.length) return { op, call: `${verb(name)}(${[...quoted(inside.slice(0, -1)), 'value'].join(', ')})`, value: inside.at(-1) };
    const value = rest.pop();
    return { op, call: rest.length && !/\(/.test(name) ? `${name}(${[...quoted(rest), 'value'].join(', ')})` : name, value };
  }

  const placeless = call => usual(call).replace(/(,-?\d+(?:\.\d+)?)+\)$/, ')');
  const only = list => (new Set(list.map(c => `${c.op} ${c.call}`)).size === 1 ? list[0] : undefined);
  const low = text => String(text ?? '').trim().toLowerCase();
  // What the steps are to lead to, which tells apart fields that a step names alike: `used` has the fields that were taken already, `leaves` the names and values
  // that change.
  const aim = (changed = {}) => {
    const leaves = [], walk = (key, value) => { if (value && typeof value === 'object') Object.entries(value).forEach(([name, each]) => walk(name, each)); else leaves.push([low(key), low(value)]); };
    for (const [path, value] of Object.entries(changed)) walk(path.split('.').at(-1), value);
    return { used: new Set(), fits: (c, value) => literals(c.call).some(name => leaves.some(leaf => leaf[0] === low(name) && leaf[1] === low(value))) };
  };
  const SAVES = /^(?:save|ok|done|confirm|finish|submit|apply|rename|commit|end|stop)/i;
  // The control on this page that a step means, or null. The model often names it only roughly: whether that was right shows in the state at the end.
  function find(app, page, state, step, to = aim()) {
    const { op, call, value } = read(step);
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
    if (!found && ['type', 'select', 'slide'].includes(op)) {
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
    return ['type', 'range', 'slide'].includes(found.op) ? { ...found, value: value === undefined ? found.value : String(value) } : found;
  }
  // The state after a step that `find` has found, with a note which field was typed into last.
  function take(app, state, c) {
    const next = after(app, state, c, c.el);
    next.sys.typed = c.op === 'type' ? c.call : null;
    return next;
  }
  const plain = c => ({ op: c.op, call: c.call, ...(c.start ? { start: c.start } : {}), ...(c.value !== undefined ? { value: c.value } : {}), ...(c.label ? { label: c.label } : {}), ...(c.keys ? { keys: c.keys } : {}) });
  // The step as the model would have to write it.
  const again = c => (c.op === 'key' ? ['key', c.keys] : c.op === 'drop' ? ['drag', c.value, c.call] : c.op === 'range' || c.op === 'slide' ? ['slide', c.call, c.value] : c.op.endsWith('click') ? [c.op, c.call] : [c.op, c.call, c.value]);
  // How many inputs of the model a step takes: a field has to be clicked before typing, and a list opened before choosing.
  const inputs = c => (c.op === 'type' ? 2 : c.op === 'select' ? 2 : 1);

  // The buttons that people press to get rid of a dialog come before all others.
  const LEAVE = /close|dismiss|cancel|later|skip|not now|got it|\bok\b|\bno\b|^[×✕✖x]$|关闭|取消|稍后|以后|知道|跳过|忽略|确定|暂不/i;
  const leaves = c => LEAVE.test(`${c.el.textContent.trim()} ${c.el.title}`) || LEAVE.test(verb(c.call));
  const first = options => [...options.filter(leaves), ...options.filter(c => !leaves(c))];

  // Steps that may be left out if there is nothing to close or to confirm.
  const NEEDLESS = /^(?:act\.)?(?:ok|yes|cancel|dismiss|close|hide|escape)\w*(?:\([^()]*\))?$/i;
  // Until when missing steps are looked for. It is only done when goals are proved.
  let patience = 0;
  // Carries out steps from a state. Gives the steps as they were found, or says which one is not there.
  function follow(app, state, steps, from = 0, to = aim()) {
    let skipped;
    const way = [], states = [state], go = c => {
      const before = copy([state.data, state.ui]);
      state = take(app, state, c);
      if (['type', 'key'].includes(c.op) || copy([state.data, state.ui]) !== before) { way.push(plain(c)); states.push(state); }
    };
    const agree = () => { const page = draw(app, state), el = page.querySelector('.rt-box button:last-child'); if (el) go({ op: 'click', call: AGREE, el }); return !!el; };
    // What lies over the screen and is not a part of the steps is closed first.
    const uncover = () => {
      const page = draw(app, state), over = page.querySelectorAll(OVER);
      const ways = over.length ? [...first(controls(page).filter(c => c.op === 'click' && over[over.length - 1].contains(c.el))), { op: 'key', keys: 'escape', call: 'dismiss()' }] : [], count = over.length;
      for (const c of ways) {
        let then;
        try { then = take(app, state, c); } catch { continue; }
        if (copy(then.data) === copy(state.data) && draw(app, then).querySelectorAll(OVER).length < count) { go(c); return true; }
      }
      return false;
    };
    const seek = step => find(app, draw(app, state), state, step, to);
    // One more step that only shows something else, such as the next page or a section that is closed, after which the control is there.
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
      while (!c && (agree() || uncover())) c = seek(steps[i]);
      if (!c && NEEDLESS.test(steps[i][1])) continue;
      if (!c && patience && bridge(steps[i])) c = seek(steps[i]);
      if (!c && patience && i + 1 < steps.length && (seek(steps[i + 1]) || bridge(steps[i + 1]))) { skipped ??= i; continue; }
      if (!c) return { way, state, states, missing: i };
      to.used.add(c.call);
      go(c);
    }
    while (state.ui.rtAsk && agree());
    return { way, state, states, skipped };
  }

  // The state at the end of a way, or null if one of its controls is not there.
  function walk(app, state, way) {
    for (const step of way) {
      const page = draw(app, state), options = controls(page), alike = c => c.op === step.op && c.call === step.call && (['type', 'range', 'slide', 'drop'].includes(c.op) || String(c.value ?? '') === String(step.value ?? ''));
      const there = step.op === 'key' ? (step.keys === 'escape' ? page.querySelector(OVER) : step.keys !== 'enter' || find(app, page, state, ['key', 'enter'])?.call === step.call) : options.find(alike);
      if (!there || step.op === 'drop' && !options.some(c => c.op === 'drag' && c.call === step.value)) return null;
      state = take(app, state, { ...step, el: there.el });
    }
    return state;
  }
  // The way without the steps that are not needed, such as choosing an item that the next step names itself.
  function trim(app, start, wanted, way) {
    for (let i = way.length - 1; i >= 0; i--) {
      const less = way.toSpliced(i, 1);
      try { const end = walk(app, start, less); if (end && met(end, wanted)) way = less; } catch { /* the step is needed */ }
    }
    return way;
  }

  // The shortest way found from a state to what is wanted, trying the later part of the known steps first and other screens after that.
  function shortest(app, start, wanted, steps, depth = 2, budget = 1500) {
    const seen = new Set([copy([start.data, start.ui])]), begun = performance.now();
    let level = [{ state: start, way: [] }], best = null;
    if (met(start, wanted)) return [];
    const cost = way => way.reduce((sum, c) => sum + inputs(c), 0);
    for (let d = 0; d <= depth && !best; d++) {
      const next = [];
      for (const { state, way } of level) {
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
        const escape = { op: 'key', keys: 'escape', call: 'dismiss()' };
        const over = page.querySelector('[data-modal]');
        if (page.querySelector('[data-popup]')) options.unshift(escape); else if (over) options.push(escape);
        for (const c of over ? first(options.filter(c => c.el)).concat(options.filter(c => !c.el)) : options) {
          let then;
          const step = c.op === 'type' ? { ...c, value: '' } : c;
          try { then = take(app, state, step); } catch { continue; }
          if (copy(then.data) !== copy(state.data)) continue;
          const id = copy([then.data, then.ui]);
          if (seen.has(id)) continue;
          seen.add(id);
          next.push({ state: then, way: [...way, plain(step)] });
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

  // What an application writes down for itself, such as a history or the item that was open last, may change along the way without being asked for.
  const ASIDE = /(^|\.)(selected\w*|active\w*|history|logs?|activity|activities|audit\w*|recent\w*|updatedAt|updated|modified\w*|lastModified|lastUpdated|lastSaved|nextId|seq|notifications?|toasts?)(\.|$)/i;
  // Some sentences are written from what is there before and others, such as those about new things, from what is there afterwards.
  function sentence(g, states, p) {
    let text, broken;
    for (const state of states) {
      try { text = g.result(clone(state), p); } catch (error) { broken = error; continue; }
      if (typeof text === 'string' && !/undefined|\[object|NaN/.test(text)) return text;
    }
    if (text === undefined && broken) throw broken;
    return text;
  }
  // A new thing may come first in the goal and last in the application, or the other way round.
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
    // Where on the screen a menu was opened does not matter.
    const placed = (path, value) => (value && Number.isFinite(value.x) && Number.isFinite(value.y) ? Object.entries(value).filter(([key]) => !['x', 'y'].includes(key)).map(([key, each]) => [`${path}.${key}`, each]) : [[path, value]]);
    const seen = Object.fromEntries((kept.length ? kept : Object.keys(all)).flatMap(path => placed(path, all[path])));
    const claimed = value => typeof result === 'string' && value !== '' && value != null && new RegExp(`(^|[^\\p{L}\\p{N}])${String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\p{L}\\p{N}])`, 'iu').test(result);
    const fresh = path => path.split('.').some((key, i, keys) => {
      if (!/^\d+$/.test(key)) return false;
      const were = valueAt(state.data, keys.slice(0, i).join('.')), are = valueAt(goal.data, keys.slice(0, i).join('.')), it = are?.[key];
      return Array.isArray(were) && Array.isArray(are) && are.length > were.length && it !== undefined && !were.some(each => (it?.id !== undefined ? each?.id === it.id : copy(each) === copy(it)));
    });
    const at = (data, path) => (path ? valueAt(data, path) : data), equal = (a, b) => copy(a ?? null) === copy(b ?? null) || alike(a, b);
    // `exact` is for steps that were only tried: there a new thing has to have everything that the goal gives it, except for its number and the like.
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
  // The steps may go on after the end, or lack the last one, such as saving.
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

  // Steps without which the same is reached are left out, such as closing a section and opening it again.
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

  // The steps of a goal, with what was put right when it was proved.
  const stepsOf = (g, p, state, given = p) => g.known.get(copy(p)) ?? g.steps(state, given);
  // What is there once a goal is reached from the first screen with this data, or why the goal and its steps do not go together.
  function outcome(app, g, data, p) {
    const first = RT.initial, state = { data: clone(data), ui: first.ui }, target = clone(state);
    let steps, result, done;
    // Without a case the goal has to do without one.
    const given = p?.none ? new Proxy(p, { get: (at, key) => { if (typeof key === 'string' && !(key in at)) throw new Error(`choices is empty, so there is no ${key}`); return at[key]; } }) : p;
    try { g.goal(target, given); steps = stepsOf(g, p, clone(state), given); result = sentence(g, [state, target], given); } catch (error) { return { problem: `fails for ${copy(p)}: ${error.name}: ${error.message}` }; }
    if (!Array.isArray(steps) || !steps.length) return { problem: 'there are no steps' };
    const odd = steps.map(read).find(step => step.op === 'type' && step.value !== '' && !SAID.test(step.value));
    if (odd) return { problem: `the text ${copy(odd.value) ?? 'of a type step is missing, or'} cannot be said aloud and typed from hearing: use words, or a plain number, time or date` };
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
    if (patience && !g.known.has(copy(p))) done = shorten(app, g, { ...clone(state), sys: {} }, done, right);
    if (look) for (const path of Object.keys(seen)) seen[path] = valueAt(done.state.ui, path) ?? null;
    if (typeof result !== 'string' || /undefined|\[object|NaN/.test(result)) return { problem: `result is wrong for ${copy(p)}: ${result}` };
    if (COUNTED.test(result.replace(/"[^"]*"|“[^”]*”/g, ''))) return { problem: `result tells how many there are (${result.slice(0, 120)}), which the user learns only afterwards. Leave the number out` };
    if (/\btoggl/i.test(result)) return { problem: `result says that something is toggled (${result.slice(0, 120)}), which leaves open how it is then. Say how it is at the end, such as on, off, shown, hidden, open or closed` };
    const flags = Object.entries(look ? seen : changed).filter(([path]) => !ASIDE.test(path)), stated = result.replace(/"[^"]*"|“[^”]*”/g, '');
    if (flags.length === 1 && typeof flags[0][1] === 'boolean' && !INVERSE.test(flags[0][0]) && (flags[0][1] ? OFF : ON).test(stated) && !(flags[0][1] ? ON : OFF).test(stated)) return { problem: `result says "${result.slice(0, 120)}", but ${flags[0][0]} is ${flags[0][1]} at the end` };
    const known = copy(state.data), entered = new Set(done.way.map(c => low(c.value))), own = [];
    const collect = (value, key = '') => {
      if (value && typeof value === 'object') Object.entries(value).forEach(([name, each]) => collect(each, name));
      else if ((/^(\w*id|key|no|code|number)$/i.test(key) || /^\p{L}{1,6}[-_ ]?\d[\d-]+$/u.test(value)) && !known.includes(String(value)) && !entered.has(low(value)) && judge.claimed(value)) own.push(value);
    };
    Object.values(differences(state.data, done.state.data)).forEach(value => { if (value && typeof value === 'object') collect(value); });
    if (own.length) return { problem: `result says ${copy(own[0])}, which the application gives the new thing by itself, so that the user cannot ask for it. Leave it out` };
    const often = done.way.find(c => c.op === 'click' && done.way.filter(d => d.call === c.call).length > 2);
    if (often && !Object.values({ ...changed, ...seen }).some(value => computed(value) && judge.claimed(value))) return { problem: `${often.call} is clicked several times, but result does not say how much it is at the end. The user would have to ask for the number: put it into the sentence` };
    const said = plainly(result), unsaid = done.way.filter(c => ['type', 'select', 'range'].includes(c.op) && c.value !== '' && ![c.value, c.label].some(text => text && said.includes(plainly(text))));
    if (unsaid.length) return { problem: `${copy(unsaid[0].label || unsaid[0].value)} is ${unsaid[0].op === 'type' ? 'typed' : 'chosen'}, but result does not say so for ${copy(p).slice(0, 120)}. The user would have to ask for it: put it into the sentence, or leave the step out` };
    steps = done.way.map(again);
    return { steps, typed: steps.map(read).filter(step => step.op === 'type' && step.value !== '').map(step => String(step.value)), result, data: clone(done.state.data), seen: look ? seen : {}, look, inputs: done.way.reduce((sum, c) => sum + inputs(c), 0) };
  }

  // Several goals one after the other, or null if they do not go together.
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
  // The state in which all of these goals are reached and nothing else is different from the first screen.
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

  // Tries every goal from the first screen, with up to `most` of its cases, and says what is wrong with it.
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
        const got = outcome(app, g, first.data, p);
        if (got.problem) { bad(p?.none ? `choices is empty in the first state, and without a choice: ${got.problem}` : got.problem); continue; }
        g.known.set(copy(p), got.steps);
        row.cases.push({ p, result: got.result, typed: got.typed, inputs: got.inputs, look: got.look, steps: got.steps });
      }
    }
    patience = 0;
    return { goals: out };
  }
  return { compile, verify, reach, follow, met, differences, find, take, inputs, plain, combine, reached, stepsOf };
})();
