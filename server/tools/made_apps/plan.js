// Finds out whether the goals that a model wrote for an application can be reached the way it says, and finds the way to a goal from any screen.
const Plan = (() => {
  const { clone } = RT, { controls, after, draw, usual, verb, menu } = Probe;
  const OPS = { click: ['click'], dblclick: ['dblclick'], rightclick: ['rightclick'], type: ['type'], select: ['select'], slide: ['range', 'slide'], drag: ['drop'], key: ['key'] };
  const KEYS = /^(ctrl\+)?(alt\+)?(shift\+)?(enter|tab|escape|space|backspace|delete|home|end|pageup|pagedown|up|down|left|right|f\d+|[a-z0-9`\-=[\]\\;',./])$/;
  const SAID = /^(?:[\p{L}\p{M} .,'’&!?，。、！？-]+|\d+(?:[.,]\d+)?|\d{1,2}:\d{2}|\d{4}([-/])\d{1,2}\1\d{1,2})$/u;
  // A box that asks something is agreed to, unless a step says otherwise.
  const AGREE = 'rtAnswer(true)', ANSWERS = { ok: AGREE, yes: AGREE, cancel: 'rtAnswer(false)', no: 'rtAnswer(false)' };
  const OVER = '[data-modal], [data-popup]';
  const copy = text => JSON.stringify(text);

  // The goals as the model wrote them, each with the code that it needs. Mistakes that the model often makes are put right: a sentence in braces without
  // `return`, a sentence in place of a function, a semicolon at the end of an object, and an array of cases in place of a function.
  const compiled = new Map();
  const called = (g, name) => (...args) => (typeof g[name] === 'function' ? g[name](...args) : g[name]);
  function compile(list) {
    const key = copy(list);
    if (!compiled.has(key)) compiled.set(key, list.map(({ id, before, code }) => {
      let broken;
      for (const each of [code, code.replace(/;(\s*\})$/, '$1')]) {
        const text = each.replace(/(result\s*:\s*\([^()]*\)\s*=>\s*)\{\s*(`[^`]*`|"[^"\n]*"|'[^'\n]*');?\s*\}/, '$1$2').replace(/(\bresult\s*:\s*)`/, '$1(s, p) => `');
        try {
          const g = RT.within(`${before}\n;return (${text}\n);`), choices = called(g, 'choices');
          return { id, choices: s => { const all = choices(s); return Array.isArray(all) && !all.length ? [{ none: true }] : all; }, goal: (s, p) => g.goal(s, p), steps: called(g, 'steps'), result: called(g, 'result') };
        } catch (error) { broken = `${error.name}: ${error.message}`; }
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

  // The control on this page that a step means, or null.
  function find(app, page, state, step) {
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
    const kinds = OPS[op], wanted = usual(op === 'drag' ? value : call), options = controls(page);
    if (!kinds) return null;
    const right = c => kinds.includes(c.op) && (c.op !== 'select' || [String(c.value), c.label].includes(String(value)));
    const among = found => options.find(c => right(c) && found(c));
    let found = among(c => usual(c.call) === wanted);
    if (!found && op.endsWith('click')) found = options.find(c => ['click', 'dblclick'].includes(c.op) && usual(c.call) === wanted);
    if (!found && ['type', 'select', 'slide'].includes(op)) found = among(c => verb(c.call) === verb(call) && literals(c.call).every(each => literals(call).includes(each))) || (/\(/.test(call) ? null : among(c => verb(c.call) === call));
    if (!found) return null;
    if (op === 'drag') {
      const from = options.find(c => c.op === 'drag' && c.call === String(call));
      return from ? { ...found, value: String(call), start: from.start } : null;
    }
    return op === 'select' ? found : { ...found, value: value === undefined ? found.value : String(value) };
  }
  // The state after a step that `find` has found, with a note which field was typed into last.
  function take(app, state, c) {
    const next = after(app, state, c, c.el);
    next.sys.typed = c.op === 'type' ? c.call : null;
    return next;
  }
  const plain = c => ({ op: c.op, call: c.call, ...(c.start ? { start: c.start } : {}), ...(c.value !== undefined ? { value: c.value } : {}), ...(c.label ? { label: c.label } : {}), ...(c.keys ? { keys: c.keys } : {}) });
  // How many inputs of the model a step takes: a field has to be clicked before typing, and a list opened before choosing.
  const inputs = c => (c.op === 'type' ? 2 : c.op === 'select' ? 2 : 1);

  // The buttons that people press to get rid of a dialog come before all others.
  const LEAVE = /close|dismiss|cancel|later|skip|not now|got it|\bok\b|\bno\b|^[×✕✖x]$|关闭|取消|稍后|以后|知道|跳过|忽略|确定|暂不/i;
  const leaves = c => LEAVE.test(`${c.el.textContent.trim()} ${c.el.title}`) || LEAVE.test(verb(c.call));
  const first = options => [...options.filter(leaves), ...options.filter(c => !leaves(c))];

  // Carries out steps from a state. Gives the steps as they were found, or says which one is not there.
  function follow(app, state, steps, from = 0) {
    const way = [], go = c => {
      const before = copy([state.data, state.ui]);
      state = take(app, state, c);
      if (['type', 'key'].includes(c.op) || copy([state.data, state.ui]) !== before) way.push(plain(c));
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
    for (let i = from; i < steps.length; i++) {
      let c = find(app, draw(app, state), state, steps[i]);
      while (!c && (agree() || uncover())) c = find(app, draw(app, state), state, steps[i]);
      if (!c) return { way, state, missing: i };
      go(c);
    }
    while (state.ui.rtAsk && agree());
    return { way, state };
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
        const page = draw(app, state), options = controls(page).filter(c => ['click', 'dblclick', 'rightclick'].includes(c.op) || c.op === 'type' && c.el.getAttribute('value'));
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
  // What is there once a goal is reached from the first screen with this data, or why the goal and its steps do not go together.
  function outcome(app, g, data, p) {
    const first = RT.initial, state = { data: clone(data), ui: first.ui }, target = clone(state);
    let steps, result, done;
    try { g.goal(target, p); steps = g.steps(clone(state), p); result = sentence(g, [state, target], p); } catch (error) { return { problem: `fails for ${copy(p)}: ${error.name}: ${error.message}` }; }
    if (!Array.isArray(steps) || !steps.length) return { problem: 'there are no steps' };
    const odd = steps.map(read).find(step => step.op === 'type' && step.value !== '' && !SAID.test(step.value));
    if (odd) return { problem: `the text ${copy(odd.value) ?? 'of a type step is missing, or'} cannot be said aloud and typed from hearing: use words, or a plain number, time or date` };
    const goal = clone(target), changed = differences(state.data, goal.data), seen = differences(state.ui, goal.ui), look = !Object.keys(changed).length;
    if (look && !Object.keys(seen).length) return { problem: `goal changes nothing in the state for ${copy(p)}. If nothing in the state changes, ask for something else` };
    try { done = follow(app, { ...clone(state), sys: {} }, steps); } catch (error) { return { problem: `the steps fail for ${copy(p)}: ${error.name}: ${error.message}` }; }
    if (done.missing !== undefined) return { problem: `step ${done.missing + 1}, ${copy(steps[done.missing])}, finds no such control. The screen has at that moment: ${menu(controls(draw(app, done.state)), 420)}` };
    const beyond = Object.entries(differences(goal.data, done.state.data)), wrong = beyond.filter(([path]) => path in changed || !ASIDE.test(path)).map(([path, value]) => [`data.${path}`, value, valueAt(goal.data, path)]);
    if (look) for (const [path, value] of Object.entries(seen)) if (copy(valueAt(done.state.ui, path) ?? null) !== copy(value)) wrong.push([`ui.${path}`, valueAt(done.state.ui, path) ?? null, value]);
    if (wrong.length) return { problem: `for ${copy(p).slice(0, 120)} the steps and goal do not lead to the same state: ${wrong.slice(0, 4).map(([path, is, was]) => `${path} is ${copy(is ?? null).slice(0, 80)} after the steps, but ${copy(was ?? null).slice(0, 80)} after goal`).join('; ')}. Correct whichever is wrong` };
    if (typeof result !== 'string' || /undefined|\[object|NaN/.test(result)) return { problem: `result is wrong for ${copy(p)}: ${result}` };
    if (COUNTED.test(result.replace(/"[^"]*"|“[^”]*”/g, ''))) return { problem: `result tells how many there are (${result.slice(0, 120)}), which the user learns only afterwards. Leave the number out` };
    const said = plainly(result), unsaid = done.way.filter(c => ['type', 'select', 'range'].includes(c.op) && c.value !== '' && ![c.value, c.label].some(text => text && said.includes(plainly(text))));
    if (unsaid.length) return { problem: `${copy(unsaid[0].label || unsaid[0].value)} is ${unsaid[0].op === 'type' ? 'typed' : 'chosen'}, but result does not say so for ${copy(p).slice(0, 120)}. The user would have to ask for it: put it into the sentence, or leave the step out` };
    return { steps, typed: steps.map(read).filter(step => step.op === 'type' && step.value !== '').map(step => String(step.value)), result, data: beyond.length ? clone(done.state.data) : goal.data, seen: look ? seen : {}, look, inputs: done.way.reduce((sum, c) => sum + inputs(c), 0) };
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
        if (got.problem) bad(p?.none ? `choices is empty in the first state, and without a choice: ${got.problem}` : got.problem); else row.cases.push({ p, result: got.result, typed: got.typed, inputs: got.inputs, look: got.look });
      }
    }
    return { goals: out };
  }
  return { compile, verify, reach, follow, met, differences, find, take, inputs, plain, combine, reached };
})();
