(async () => {
  const key = W.q.get("s");
  const spec = await (await fetch(`/spec/${key}`, { cache: "no-store" })).json();
  const lang = spec.lang;
  const tr = (en, zh) => (lang === "zh" ? zh : en);
  const S = { key, values: {}, pressed: [], submits: {}, opened: [], removed: [], applied: {}, sort: {}, kanban: {}, menu: null, modal: null,
    overlay: false, toast: false, undone: false, early: 0, errors: 0, dragging: null, over: null, nav: spec.nav ? spec.nav.active : null, enabled: [] };
  const T = spec.theme;
  const root = document.documentElement.style;
  for (const [k, v] of Object.entries(T.vars)) root.setProperty("--" + k, v);
  document.title = spec.title;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const comps = {};
  const paints = [];
  const painters = [];
  const report = () => setTimeout(W.report, 0);

  const status = (c, holder) => { const s = el("span", "done"); s.dataset.status = c.id; holder.appendChild(s); return s; };
  const press = (c) => {
    if (c.submit) {
      const missing = (c.required || []).filter((id) => !String(S.values[id] ?? "").trim());
      if (missing.length) { S.errors++; for (const e of document.querySelectorAll(`[data-status="${c.id}"]`)) { e.className = "err"; e.textContent = tr("Please fill in all required fields.", "请填写所有必填项。"); } report(); return; }
      S.submits[c.id] = Object.fromEntries(c.submit.map((id) => [id, S.values[id]]));
    }
    S.pressed.push(c.id);
    if (c.remove) S.removed.push(c.remove);
    for (const e of document.querySelectorAll(`[data-status="${c.id}"]`)) { e.className = "done"; e.textContent = "✓ " + (c.done || tr("Done", "已完成")); }
    if (c.remove) repaint();
    report();
  };
  const confirmThen = (c) => {
    const m = c.confirm;
    S.modal = m.id;
    const back = el("div", "modal"); back.dataset.modal = m.id;
    const box = el("div"); box.appendChild(el("h3", "", m.title)); box.appendChild(el("p", "note", m.text));
    const row = el("div", "btns"); row.style.justifyContent = "flex-end";
    const close = () => { back.remove(); S.modal = null; };
    const cancel = el("button", "btn secondary", m.cancel.label); cancel.dataset.r = m.cancel.id; cancel.onclick = () => { close(); report(); };
    const ok = el("button", "btn " + (m.danger ? "danger" : ""), m.ok.label); ok.dataset.r = m.ok.id; ok.onclick = () => { close(); press(c); };
    row.append(cancel, ok); box.appendChild(row); back.appendChild(box); document.body.appendChild(back); report();
  };
  const activate = (c) => {
    if (c.enable_at !== undefined && W.vt() < c.enable_at) { S.early++; report(); return; }
    if (c.confirm) confirmThen(c); else press(c);
  };
  const button = (c) => {
    const b = el("button", "btn " + (c.variant || ""), c.label); b.dataset.r = c.id;
    if (c.enable_at !== undefined) { b.dataset.timed = c.enable_at; b.dataset.variant = c.variant || ""; }
    b.onclick = (e) => { e.stopPropagation(); activate(c); };
    return b;
  };

  const R = {};
  R.text = (c) => { const p = el("p", c.muted ? "note" : "", c.text); if (c.restored) p.dataset.restored = "1"; return p; };
  R.stat = (c) => { const d = el("div", "stat"); d.appendChild(el("span", "lbl", c.label)); d.appendChild(el("b", "", c.value)); return d; };
  R.code = (c) => { const d = el("div"); d.appendChild(el("div", "lbl", c.label)); d.appendChild(el("span", "code", c.value)); return d; };
  R.button = (c) => { const d = el("div", "row"); d.appendChild(button(c)); status(c, d); return d; };
  R.buttons = (c) => { const d = el("div", "btns"); for (const b of c.items) { d.appendChild(button(b)); status(b, d); } return d; };
  R.toggle = (c) => {
    S.values[c.id] ??= c.on;
    const d = el("div", "row between"); d.appendChild(el("span", "", c.label));
    const sw = el("div", "sw"); sw.dataset.r = c.id;
    const paint = () => sw.classList.toggle("on", !!S.values[c.id]);
    sw.onclick = () => { S.values[c.id] = !S.values[c.id]; paint(); report(); };
    paint(); d.appendChild(sw); return d;
  };
  R.check = (c) => {
    S.values[c.id] ??= c.on;
    const d = el("div", "row"); d.dataset.r = c.id; d.style.cursor = "pointer"; d.style.display = "inline-flex";
    const box = el("div", "chk"); d.append(box, el("span", "", c.label));
    const paint = () => { box.classList.toggle("on", !!S.values[c.id]); box.textContent = S.values[c.id] ? "✓" : ""; };
    d.onclick = () => { S.values[c.id] = !S.values[c.id]; paint(); report(); };
    paint(); return d;
  };
  R.radio = (c) => {
    S.values[c.id] ??= c.value;
    const d = el("div"); d.appendChild(el("div", "lbl", c.label));
    const opts = c.options.map((o) => { const e = el("span", "opt"); e.dataset.r = o.id; e.append(el("span", "dot"), el("span", "", o.label)); e.onclick = () => { S.values[c.id] = o.id; paint(); report(); }; d.appendChild(e); return [o, e]; });
    const paint = () => opts.forEach(([o, e]) => e.classList.toggle("on", S.values[c.id] === o.id));
    paint(); return d;
  };
  R.select = (c) => {
    S.values[c.id] ??= c.value;
    const d = el("div", "dd"); d.appendChild(el("div", "lbl", c.label));
    const btn = el("div", "field ddbtn"); btn.dataset.r = c.id; d.appendChild(btn);
    let menu = null;
    const paint = () => {
      const cur = c.options.find((o) => o.id === S.values[c.id]);
      btn.innerHTML = ""; btn.append(el("span", "", cur ? cur.label : c.placeholder || "—"), el("span", "", "▾"));
      if (menu) { menu.remove(); menu = null; }
      if (S.menu === c.id) {
        menu = el("div", "ddmenu");
        for (const o of c.options) { const e = el("div", S.values[c.id] === o.id ? "on" : "", o.label); e.dataset.r = o.id; e.onmousedown = (ev) => { ev.stopPropagation(); S.values[c.id] = o.id; S.menu = null; paint(); report(); }; menu.appendChild(e); }
        d.appendChild(menu);
      }
    };
    btn.onmousedown = (ev) => { ev.stopPropagation(); const was = S.menu === c.id; closeMenus(); S.menu = was ? null : c.id; paint(); report(); };
    paints.push(() => { if (S.menu !== c.id && menu) paint(); });
    paint(); return d;
  };
  R.input = (c) => {
    S.values[c.id] ??= c.value || "";
    const d = el("div"); d.appendChild(el("div", "lbl", c.label + (c.req ? " *" : "")));
    const f = el(c.multiline ? "textarea" : "input", "field"); if (!c.multiline) f.type = "text"; else f.rows = 3;
    f.dataset.r = c.id; f.placeholder = c.placeholder || ""; f.value = S.values[c.id]; f.autocomplete = "off"; f.spellcheck = false;
    f.oninput = () => { S.values[c.id] = f.value; };
    if (c.enter) f.onkeydown = (e) => { if (e.key === "Enter" && !c.multiline) { e.preventDefault(); activate(comps[c.enter]); } };
    d.appendChild(f); return d;
  };
  R.stepper = (c) => {
    S.values[c.id] ??= c.value;
    const d = el("div", "row between"); d.appendChild(el("span", "", c.label));
    const s = el("div", "step"); const minus = el("button", "", "−"); minus.dataset.r = c.minus; const v = el("b"); const plus = el("button", "", "+"); plus.dataset.r = c.plus;
    const paint = () => { v.textContent = S.values[c.id]; };
    minus.onclick = () => { S.values[c.id] = Math.max(c.min, S.values[c.id] - 1); paint(); report(); };
    plus.onclick = () => { S.values[c.id] = Math.min(c.max, S.values[c.id] + 1); paint(); report(); };
    s.append(minus, v, plus); d.appendChild(s); paint(); return d;
  };
  R.slider = (c) => {
    S.values[c.id] ??= c.value;
    const d = el("div", "row"); d.style.userSelect = "none"; d.appendChild(el("span", "", c.label));
    const track = el("div", "track"); const fill = el("div", "fill"); const knob = el("div", "knob"); knob.dataset.r = c.knob;
    const end = el("div"); end.dataset.r = c.end; end.style.cssText = "position:absolute;right:-10px;top:-14px;width:36px;height:36px;pointer-events:none";
    const start = el("div"); start.dataset.r = c.start; start.style.cssText = "position:absolute;left:-26px;top:-14px;width:36px;height:36px;pointer-events:none";
    const val = el("b"); val.style.width = "46px";
    const paint = () => { knob.style.left = S.values[c.id] + "%"; fill.style.width = S.values[c.id] + "%"; val.textContent = S.values[c.id]; };
    knob.addEventListener("mousedown", (e) => { S.dragging = c.id; e.preventDefault(); report(); });
    document.addEventListener("mousemove", (e) => { if (S.dragging !== c.id) return; const b = track.getBoundingClientRect(); S.values[c.id] = Math.round(Math.min(100, Math.max(0, (e.clientX - b.left) / b.width * 100))); paint(); report(); });
    document.addEventListener("mouseup", () => { if (S.dragging === c.id) { S.dragging = null; report(); } });
    track.append(fill, start, end, knob); d.append(track, val); paint(); return d;
  };
  R.tabs = (c) => {
    S.values[c.id] ??= c.active;
    const d = el("div"); const head = el("div", "tabs"); const body = el("div"); d.append(head, body);
    const paint = () => {
      head.innerHTML = ""; body.innerHTML = "";
      for (const t of c.tabs) { const h = el("div", "tab" + (S.values[c.id] === t.id ? " on" : ""), t.label); h.dataset.r = t.id; h.onclick = () => { S.values[c.id] = t.id; paint(); report(); }; head.appendChild(h); }
      const cur = c.tabs.find((t) => t.id === S.values[c.id]);
      for (const it of cur.items) body.appendChild(item(it));
    };
    paint(); return d;
  };
  R.accordion = (c) => {
    S.values[c.id] ??= [...c.open];
    const d = el("div");
    const paint = () => {
      d.innerHTML = "";
      for (const sec of c.sections) {
        const open = S.values[c.id].includes(sec.id);
        const a = el("div", "acc"); const h = el("div", "acch"); h.dataset.r = sec.id; h.append(el("span", "", sec.label), el("span", "", open ? "▴" : "▾"));
        h.onclick = () => { S.values[c.id] = open ? S.values[c.id].filter((x) => x !== sec.id) : [...S.values[c.id], sec.id]; paint(); report(); };
        a.appendChild(h);
        if (open) { const b = el("div", "accb"); for (const it of sec.items) b.appendChild(item(it)); a.appendChild(b); }
        d.appendChild(a);
      }
    };
    paint(); return d;
  };
  const rowLine = (c, r, onOpen) => {
    const line = el("div", "lrow"); line.dataset.r = r.id;
    if (r.check) { S.values[r.check] ??= false; const box = el("div", "chk"); box.dataset.r = r.check; const p = () => { box.classList.toggle("on", !!S.values[r.check]); box.textContent = S.values[r.check] ? "✓" : ""; }; box.onclick = (e) => { e.stopPropagation(); S.values[r.check] = !S.values[r.check]; p(); report(); }; p(); line.appendChild(box); }
    if (r.color) { const i = el("div", "ico", r.title.slice(0, 1).toUpperCase()); i.style.background = r.color; line.appendChild(i); }
    const t = el("div", "t"); t.appendChild(el("div", "", r.title)); if (r.sub) t.appendChild(el("div", "s", r.sub)); line.appendChild(t);
    if (r.badge) line.appendChild(el("span", "badge " + (r.tone || ""), r.badge));
    if (r.meta) line.appendChild(el("span", "note", r.meta));
    for (const a of r.actions || []) { const b = button(a); b.classList.add("small"); line.appendChild(b); }
    line.onclick = () => onOpen(r);
    return line;
  };
  R.list = (c) => {
    const d = el("div"); const info = el("div", "note"); info.style.minHeight = "1.4em";
    const paint = () => {
      d.innerHTML = "";
      for (const r of c.rows) if (!S.removed.includes(r.id)) d.appendChild(rowLine(c, r, (row) => { S.opened.push(row.id); info.textContent = tr("Opened: ", "已打开：") + row.title; info.className = "done"; report(); }));
      d.appendChild(info);
    };
    painters.push(paint);
    paint(); return d;
  };
  R.table = (c) => {
    S.sort[c.id] ??= null;
    const d = el("div");
    const paint = () => {
      d.innerHTML = "";
      const t = el("table"); const hr = el("tr");
      if (c.checks) hr.appendChild(el("th", "", ""));
      for (const col of c.columns) { const th = el("th", S.sort[c.id] === col.key ? "on" : "", col.label + (S.sort[c.id] === col.key ? " ↓" : "")); if (col.sid) { th.dataset.r = col.sid; th.onclick = () => { S.sort[c.id] = col.key; paint(); report(); }; } hr.appendChild(th); }
      if (c.actions) hr.appendChild(el("th", "", ""));
      t.appendChild(hr);
      let rows = c.rows.filter((r) => !S.removed.includes(r.id));
      if (S.sort[c.id]) { const i = c.columns.findIndex((x) => x.key === S.sort[c.id]); rows = [...rows].sort((a, b) => (typeof a.cells[i] === "number" ? a.cells[i] - b.cells[i] : String(a.cells[i]).localeCompare(String(b.cells[i]), lang))); }
      for (const r of rows) {
        const tr_ = el("tr"); tr_.dataset.r = r.id;
        if (c.checks) { S.values[r.check] ??= false; const td = el("td"); const box = el("div", "chk"); box.dataset.r = r.check; const p = () => { box.classList.toggle("on", !!S.values[r.check]); box.textContent = S.values[r.check] ? "✓" : ""; }; box.onclick = () => { S.values[r.check] = !S.values[r.check]; p(); report(); }; p(); td.appendChild(box); tr_.appendChild(td); }
        for (const cell of r.cells) tr_.appendChild(el("td", "", c.format && typeof cell === "number" ? c.format.replace("#", cell.toLocaleString("en-US")) : cell));
        if (c.actions) { const td = el("td"); for (const a of r.actions || []) { const b = button(a); b.classList.add("small"); td.appendChild(b); } tr_.appendChild(td); }
        t.appendChild(tr_);
      }
      d.appendChild(t);
    };
    painters.push(paint);
    paint(); return d;
  };
  R.search = (c) => {
    S.applied[c.id] ??= null;
    S.values[c.input] ??= "";
    const d = el("div"); const bar = el("div", "row");
    const f = el("input", "field"); f.type = "text"; f.dataset.r = c.input; f.placeholder = c.placeholder; f.autocomplete = "off"; f.spellcheck = false;
    f.oninput = () => { S.values[c.input] = f.value; };
    const go = el("button", "btn", c.label); go.dataset.r = c.button;
    const out = el("div"); const info = el("div", "note");
    const norm = (s) => String(s).toLowerCase().replace(/[\s\p{P}]+/gu, "");
    const paint = () => {
      out.innerHTML = "";
      const q = S.applied[c.id];
      const rows = q === null ? c.items.filter((r) => r.recent) : c.items.filter((r) => norm(q) && (norm(r.title).includes(norm(q)) || (r.tags || []).some((t) => norm(t).includes(norm(q)))));
      if (q !== null) out.appendChild(el("div", "lbl", tr(`${rows.length} results for "${q}"`, `“${q}”的搜索结果：${rows.length} 条`)));
      else if (rows.length) out.appendChild(el("div", "lbl", tr("Recent", "最近")));
      for (const r of rows) out.appendChild(rowLine(c, r, (row) => { S.opened.push(row.id); info.textContent = tr("Opened: ", "已打开：") + row.title; info.className = "done"; report(); }));
    };
    const run = () => { S.applied[c.id] = f.value; paint(); report(); };
    go.onclick = run; f.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } };
    bar.append(f, go); d.append(bar, out, info); paint(); return d;
  };
  R.kanban = (c) => {
    S.kanban[c.id] ??= Object.fromEntries(c.columns.map((k) => [k.id, k.cards.map((x) => x.id)]));
    const label = Object.fromEntries(c.columns.flatMap((k) => k.cards.map((x) => [x.id, x.label])));
    const d = el("div", "board"); let ghost = null;
    const colAt = (x, y) => { for (const k of c.columns) { const b = document.querySelector(`[data-r="${k.id}"]`).getBoundingClientRect(); if (x >= b.left && x <= b.right && y >= b.top && y <= b.bottom) return k.id; } return null; };
    const paint = () => {
      d.innerHTML = "";
      for (const k of c.columns) {
        const col = el("div", "col" + (S.over === k.id && S.dragging ? " over" : "")); col.dataset.r = k.id; col.appendChild(el("h3", "", k.label));
        for (const id of S.kanban[c.id][k.id]) {
          const e = el("div", "kcard", label[id]); e.dataset.r = id; e.style.opacity = S.dragging === id ? "0.3" : "1";
          e.addEventListener("mousedown", (ev) => { if (ev.button !== 0) return; S.dragging = id; ghost = e.cloneNode(true); delete ghost.dataset.r; ghost.style.cssText = `position:fixed;width:${e.offsetWidth}px;pointer-events:none;opacity:.9;box-shadow:0 6px 18px rgba(0,0,0,.3);left:${ev.clientX - 20}px;top:${ev.clientY - 20}px`; document.body.appendChild(ghost); S.over = colAt(ev.clientX, ev.clientY); paint(); report(); ev.preventDefault(); });
          col.appendChild(e);
        }
        d.appendChild(col);
      }
    };
    document.addEventListener("mousemove", (ev) => { if (!S.dragging || !label[S.dragging]) return; ghost.style.left = ev.clientX - 20 + "px"; ghost.style.top = ev.clientY - 20 + "px"; const o = colAt(ev.clientX, ev.clientY); if (o !== S.over) { S.over = o; paint(); report(); } });
    document.addEventListener("mouseup", () => { if (!S.dragging || !label[S.dragging]) return; if (S.over) { for (const k of Object.keys(S.kanban[c.id])) S.kanban[c.id][k] = S.kanban[c.id][k].filter((x) => x !== S.dragging); S.kanban[c.id][S.over].push(S.dragging); } S.dragging = null; S.over = null; ghost.remove(); ghost = null; paint(); report(); });
    paint(); return d;
  };

  const item = (c) => { const w = el("div", "item"); w.appendChild(R[c.type](c)); return w; };
  const register = (c) => {
    if (!c || typeof c !== "object") return;
    if (c.btn) comps[c.id] = c;
    for (const v of Object.values(c)) if (Array.isArray(v)) v.forEach(register); else if (v && typeof v === "object") register(v);
  };
  register(spec);
  const closeMenus = () => { S.menu = null; paints.forEach((p) => p()); };
  const repaint = () => painters.forEach((p) => p());

  const app = el("div");
  const bar = el("div", "top"); bar.appendChild(el("div", "brand", spec.brand));
  const nav = el("div", "nav");
  const navLinks = [];
  if (spec.nav && spec.nav.pos === "top") spec.nav.items.forEach((n, i) => { const a = el("a", i === spec.nav.active ? "on" : "", n); a.href = "#"; a.onclick = (e) => { e.preventDefault(); S.nav = i; navLinks.forEach((x, j) => x.classList.toggle("on", j === i)); report(); }; navLinks.push(a); nav.appendChild(a); });
  bar.appendChild(nav);
  if (spec.user) bar.appendChild(el("div", "avatar", spec.user));
  app.appendChild(bar);
  const shell = el("div", "shell");
  if (spec.nav && spec.nav.pos === "left") {
    const side = el("div", "side");
    spec.nav.items.forEach((n, i) => { const a = el("a", i === spec.nav.active ? "on" : "", n); a.href = "#"; a.onclick = (e) => { e.preventDefault(); S.nav = i; navLinks.forEach((x, j) => x.classList.toggle("on", j === i)); report(); }; navLinks.push(a); side.appendChild(a); });
    shell.appendChild(side);
  }
  const main = el("div", "main"); const inner = el("div", "inner");
  const head = el("div", "pagehead"); head.appendChild(el("h1", "", spec.heading)); if (spec.sub) head.appendChild(el("span", "", spec.sub)); inner.appendChild(head);
  const grid = el("div", "grid");
  for (const b of spec.blocks) {
    const card = el("div", "card"); if (b.span === "full") card.style.gridColumn = "1 / -1";
    if (b.title) card.appendChild(el("h2", "", b.title));
    for (const it of b.items) card.appendChild(item(it));
    grid.appendChild(card);
  }
  inner.appendChild(grid); main.appendChild(inner); shell.appendChild(main); app.appendChild(shell);
  document.getElementById("root").appendChild(app);

  document.addEventListener("mousedown", (e) => { if (S.menu && !e.target.closest(".dd")) closeMenus(); report(); });
  if (spec.start_bottom) scrollTo(0, document.documentElement.scrollHeight);

  let bannerEl = null;
  if (spec.banner) {
    const b = spec.banner; S.overlay = true;
    bannerEl = el("div", "banner"); bannerEl.dataset.r = b.id; bannerEl.style[b.pos === "top" ? "top" : "bottom"] = "0"; bannerEl.style.minHeight = b.height + "px";
    bannerEl.appendChild(el("p", "", b.text));
    for (const a of [b.decline, b.accept].filter(Boolean)) { const x = el("button", "btn " + (a === b.accept ? "" : "secondary"), a.label); x.dataset.r = a.id; x.onclick = (e) => { e.stopPropagation(); S.overlay = false; S.values[b.id] = a === b.accept ? "accepted" : "declined"; bannerEl.remove(); report(); }; bannerEl.appendChild(x); }
    document.body.appendChild(bannerEl);
  }
  if (spec.intro) {
    const m = spec.intro; S.modal = m.id;
    const back = el("div", "modal"); back.dataset.modal = m.id; const box = el("div");
    box.append(el("h3", "", m.title), el("p", "note", m.text));
    const row = el("div", "btns"); row.style.justifyContent = "flex-end";
    for (const a of [m.close, m.ok].filter(Boolean)) { const x = el("button", "btn " + (a === m.ok ? "" : "secondary"), a.label); x.dataset.r = a.id; x.onclick = () => { back.remove(); S.modal = null; report(); }; row.appendChild(x); }
    box.appendChild(row); back.appendChild(box); document.body.appendChild(back);
  }
  let toastEl = null;
  if (spec.toast) {
    const t = spec.toast;
    toastEl = el("div", "toast"); toastEl.appendChild(el("span", "", t.text));
    const u = el("button", "btn", t.action.label); u.dataset.r = t.action.id; u.onclick = () => { S.undone = true; toastEl.style.display = "none"; S.toast = false; const n = document.querySelector("[data-restored]"); if (n) { n.textContent = "✓ " + t.restored; n.className = "done"; } report(); };
    toastEl.appendChild(u); document.body.appendChild(toastEl);
  }
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (S.menu) { closeMenus(); report(); return; }
    const m = document.querySelector(".modal"); if (m && spec.intro && m.dataset.modal === spec.intro.id && spec.intro.escape) { m.remove(); S.modal = null; report(); }
  });
  const tick = () => {
    const vt = W.vt();
    const enabled = [];
    for (const b of document.querySelectorAll("[data-timed]")) { const on = vt >= Number(b.dataset.timed); b.className = "btn " + (on ? "ready" : "off"); if (on) enabled.push(b.dataset.r); }
    if (enabled.join() !== (S.enabled || []).join()) { S.enabled = enabled; report(); }
    if (toastEl) { const show = !S.undone && vt < spec.toast.until; if (show !== S.toast) { S.toast = show; toastEl.style.display = show ? "flex" : "none"; report(); } }
  };
  setInterval(tick, 40); tick();

  const focusId = () => { const a = document.activeElement; return a && a.dataset && a.dataset.r ? a.dataset.r : null; };
  const where = () => {
    const out = {};
    for (const e of document.querySelectorAll("[data-r]")) { const b = e.getBoundingClientRect(); if (b.width <= 0) continue; const cy = (b.top + b.bottom) / 2; if (cy < 0) out[e.dataset.r] = -1; else if (cy > innerHeight) out[e.dataset.r] = 1; }
    return out;
  };
  W.extra = () => ({ ...JSON.parse(JSON.stringify(S)), focus: focusId(), where: where(), ready: true });
  W.report();
})();
