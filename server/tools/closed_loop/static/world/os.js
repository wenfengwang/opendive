(() => {
  const q = new URLSearchParams(location.search);
  const sid = q.get("sid") || "dev";
  const lang = q.get("lang") || "en";
  const zh = lang === "zh";
  const APPS = [
    { id: "mail", icon: "mail", color: "#1a73e8", name: { en: "Mail", zh: "邮件" } },
    { id: "calendar", icon: "calendar", color: "#0b8043", name: { en: "Calendar", zh: "日历" } },
    { id: "chat", icon: "chat", color: "#7b1fa2", name: { en: "Chat", zh: "聊天" } },
    { id: "shop", icon: "bag", color: "#e8710a", name: { en: "Marketly", zh: "优选商城" } },
    { id: "sheet", icon: "sheet", color: "#188038", name: { en: "Sheets", zh: "表格" } },
    { id: "docs", icon: "doc", color: "#4285f4", name: { en: "Docs", zh: "文档" } },
    { id: "drive", icon: "cloud", color: "#f29900", name: { en: "Drive", zh: "云盘" } },
    { id: "photos", icon: "image", color: "#d81b60", name: { en: "Photos", zh: "照片" }, asked: true },
    { id: "settings", icon: "settings", color: "#5f6368", name: { en: "Settings", zh: "设置" } },
  ];
  history.replaceState(null, "", location.pathname);
  const bar = (q.get("bar") || "").split(",");
  APPS.sort((a, b) => bar.indexOf(a.id) - bar.indexOf(b.id));
  const only = q.get("apps") ? q.get("apps").split(",") : APPS.filter((a) => !a.asked).map((a) => a.id);
  const [left, top, width, height, zoom = 1] = (q.get("window") || "").split(",").map(Number);
  const OS = window.OS = {
    lang, sid, apps: APPS, frames: {}, active: q.get("app") || "mail", notes: [], pops: {}, log: [], closed: [], center: false, grid: false, clicks: [], badges: {}, clip: "",
    prefs: { dark: q.get("dark") === "1", clock24: q.get("clock24") === "1", dnd: q.get("dnd") === "1", wifi: true, volume: 60 },
  };
  const NOW = Date.parse(`${q.get("now") || "2026-12-16T09:41"}:00Z`) + 1000 * Number(q.get("sec") || 0);
  let base = { vt: 0, at: performance.now(), rate: 1, paused: false }, local = false, began = null;
  OS.vt = () => (base.paused ? base.vt : base.vt + (performance.now() - base.at) * base.rate);
  OS.ran = () => (began === null ? 0 : OS.vt() - began);
  let synced;
  OS.synced = new Promise((resolve) => { synced = resolve; });
  const poll = async () => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1000);
    try {
      const j = await (await fetch(`/vt?sid=${sid}`, { cache: "no-store", signal: ctrl.signal })).json();
      if (j.vt <= -1e8) { if (!local) { local = true; base = { vt: 0, at: performance.now(), rate: 1, paused: false }; } }
      else { local = false; base = { vt: j.vt, at: performance.now(), rate: j.rate, paused: j.paused }; }
      if (began === null && OS.vt() > -600000) began = OS.vt();
      synced();
    } catch (e) {}
    clearTimeout(timer);
    setTimeout(poll, 25);
  };
  poll();
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const app = (id) => APPS.find((a) => a.id === id);
  const win = (id) => { const f = OS.frames[id]; return f && f.contentWindow && f.contentWindow.K ? f.contentWindow : null; };
  OS.emit = (type, data) => { for (const id of Object.keys(OS.frames)) { const w = win(id); if (w) w.K._emit(type, data); } OS.report(); };
  OS.setPref = (key, value) => { OS.prefs[key] = value; document.body.classList.toggle("dark", !!OS.prefs.dark); OS.emit("prefs", { ...OS.prefs }); drawBar(); };
  OS.late = () => (Math.random() < Number(q.get("late") || 0) ? 1000 + 8000 * Math.random() : 0);
  const open = { [OS.active]: -Infinity };
  const cover = () => { $("#opening").hidden = open[OS.active] <= OS.vt(); };
  OS.activate = (id, data) => {
    if (!OS.frames[id]) return;
    OS.active = id;
    if (!(id in open)) { open[id] = OS.vt() + OS.late(); setTimer(open[id], () => { cover(); OS.report(); }); }
    cover();
    OS.grid = false;
    for (const [k, f] of Object.entries(OS.frames)) f.classList.toggle("on", k === id);
    const w = win(id);
    if (w) { w.K._emit("activate", data || null); OS.frames[id].contentWindow.focus(); }
    drawBar(); drawPanels(); OS.report();
  };
  OS.badge = (id, n) => { OS.badges[id] = n; drawBar(); };
  OS.click = (name) => { OS.clicks.push({ vt: Math.round(OS.vt()), id: name }); if (OS.clicks.length > 30) OS.clicks.shift(); OS.report(); };
  let seq = 0;
  OS.notify = (n) => {
    const note = { id: ++seq, app: n.app, title: n.title, body: n.body || "", open: n.open, at: OS.vt() };
    OS.log.unshift(note);
    if (!OS.prefs.dnd && !(OS.prefs.muted || {})[n.app]) { OS.notes.push(note); const ms = n.ms || 7000; setTimer(note.at + ms, () => dismiss(note.id)); }
    drawToasts(); drawBar(); OS.report();
  };
  const timers = [];
  const setTimer = (vt, fn) => timers.push({ vt, fn });
  setInterval(() => { const now = OS.vt(); for (const t of timers.filter((x) => x.vt <= now)) { timers.splice(timers.indexOf(t), 1); t.fn(); } }, 50);
  const comesUp = async (id) => {
    const p = (await (await fetch("popups.json", { cache: "no-store" })).json()).find((x) => x.id === id);
    const look = (color) => ({ "": "", none: "border-color:transparent;background:none", "#fff": "border-color:#fff;background:#fff;color:#1a73e8" }[color] ?? `border-color:${color};background:${color};color:#fff`);
    const el = document.createElement("div");
    el.id = "popup";
    el.className = p.look;
    el.style = p.place;
    el.innerHTML = `${p.icon ? ICON(p.icon, 22) : ""}<div class="tx"><b>${esc(p.title)}</b><div>${esc(p.text)}</div></div>
      <div class="bt">${p.buttons.map(([name, label, color]) => `<button class="btn" data-r="os.popup_${name}" style="${look(color ?? "")}">${esc(label)}</button>`).join("")}</div>`;
    el.addEventListener("click", (e) => {
      const n = [...el.querySelectorAll("button")].indexOf(e.target.closest("button"));
      if (n < 0) return;
      const [pressed, , , does] = p.buttons[n];
      OS.popup = { id, open: false, pressed, does: does ?? null };
      el.remove();
      OS.report();
    });
    const wait = setInterval(() => {
      if (OS.ran() < p.at * 1000) return;
      clearInterval(wait);
      OS.popup = { id, open: true, pressed: null, does: null };
      $("#desk").appendChild(el);
      OS.report();
    }, 50);
  };
  if (q.get("popup")) comesUp(q.get("popup"));
  const dismiss = (id) => { const i = OS.notes.findIndex((n) => n.id === id); if (i >= 0) { OS.notes.splice(i, 1); drawToasts(); OS.report(); } };
  const showPop = (pop, until) => {
    if (pop.look === "note") { OS.notify({ app: pop.in, title: pop.title, body: pop.text }); return; }
    const w = win(OS.active);
    if (!w || !w.K.ready) { setTimer(OS.vt() + 500, () => showPop(pop, until)); return; }
    OS.pops[pop.id] = "up";
    w.K.pop(pop, (how) => { OS.pops[pop.id] = how; });
    if (until !== undefined) setTimer(until, () => { if (w.K.popup && w.K.popup.pop === pop) w.K.popup.end("gone"); });
  };
  const planPops = async () => {
    const plan = (q.get("pops") || "").split(",").filter(Boolean).map((each) => each.split("@"));
    if (!plan.length) return;
    const all = await (await fetch("data/pops.json", { cache: "no-store" })).json();
    await OS.synced;
    for (const [id, times] of plan) {
      const [from, until] = times.split("~").map((t) => 1000 * Number(t));
      setTimer(from, () => showPop(all.find((pop) => pop.id === id), until));
    }
  };
  planPops();
  const openNote = (note) => { dismiss(note.id); OS.center = false; OS.activate(note.app, { note: note.open }); };

  for (const a of APPS.filter((a) => only.includes(a.id))) {
    const f = document.createElement("iframe");
    f.src = `${a.id}.html?${q.toString()}`;
    f.dataset.app = a.id;
    $("#apps").appendChild(f);
    OS.frames[a.id] = f;
  }
  if (!OS.frames[OS.active]) OS.active = Object.keys(OS.frames)[0];
  OS.frames[OS.active].classList.add("on");
  document.body.classList.toggle("dark", OS.prefs.dark);
  if (width) {
    $("#desk").classList.toggle("window", left + top > 0);
    Object.assign($("#desk").style, { left: `${left}px`, top: `${top}px`, width: `${width / zoom}px`, height: `${height / zoom}px`, transform: zoom === 1 ? "" : `scale(${zoom})` });
  }
  document.documentElement.classList.toggle("still", q.get("still") === "1");

  const clockText = () => {
    const d = new Date(NOW + OS.ran());
    const h = d.getUTCHours(), m = String(d.getUTCMinutes()).padStart(2, "0");
    const wd = (zh ? ["周日", "周一", "周二", "周三", "周四", "周五", "周六"] : ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])[d.getUTCDay()];
    const time = zh || OS.prefs.clock24 ? `${h}:${m}` : `${((h + 11) % 12) + 1}:${m} ${h < 12 ? "AM" : "PM"}`;
    const date = zh ? `${d.getUTCMonth() + 1}月${d.getUTCDate()}日 ${wd}` : `${wd}, ${d.toLocaleString("en-US", { month: "short", timeZone: "UTC" })} ${d.getUTCDate()}`;
    return `${time}<br><span style="color:#9aa0a6">${date}</span>`;
  };
  let lastClock = "";
  setInterval(() => { const c = clockText(); if (c !== lastClock) { lastClock = c; $("#clock").innerHTML = c; } }, 500);
  const drawBar = () => {
    $(".launch").innerHTML = ICON("grid", 18);
    $("#tbs").innerHTML = APPS.filter((a) => OS.frames[a.id]).map((a) => `<button class="tb ${OS.active === a.id ? "on" : ""}" data-r="os.app_${a.id}" data-app="${a.id}">
      <span class="sq" style="background:${a.color}">${ICON(a.icon, 16)}</span>${OS.badges[a.id] ? `<span class="badge">${OS.badges[a.id]}</span>` : ""}<span class="tipx">${a.name[lang]}</span></button>`).join("");
    $("#tray").innerHTML = (OS.prefs.wifi ? ICON("wifi", 15) : ICON("x", 15)) + ICON("volume", 15) + ICON("battery", 15);
    $("#bell").innerHTML = (OS.prefs.dnd ? ICON("belloff", 16) : ICON("bell", 16)) + (OS.notes.length ? `<span class="badge">${OS.notes.length}</span>` : "");
    lastClock = clockText();
    $("#clock").innerHTML = lastClock;
  };
  const drawToasts = () => {
    $("#toasts").innerHTML = OS.notes.map((n) => { const a = app(n.app); return `<div class="toast" data-r="os.note_${n.id}" data-note="${n.id}">
      <span class="sq" style="background:${a.color}">${ICON(a.icon, 16)}</span>
      <div class="grow"><div class="tiny" style="color:#80868b">${a.name[lang]} · ${zh ? "刚刚" : "now"}</div><b>${esc(n.title)}</b><div class="tx">${esc(n.body)}</div></div>
      <button class="ib sm cl" data-r="os.note_close_${n.id}" data-close="${n.id}">${ICON("x", 14)}</button></div>`; }).join("");
  };
  const drawPanels = () => {
    const c = $("#center");
    c.hidden = !OS.center;
    if (OS.center) c.innerHTML = `<div class="hd"><span class="grow">${zh ? "通知" : "Notifications"}</span><button class="btn link" data-r="os.center_clear" data-clear="1">${zh ? "全部清除" : "Clear all"}</button></div>
      <div class="scroll" style="flex:1">${OS.log.length ? OS.log.map((n) => { const a = app(n.app); return `<div class="it" data-r="os.center_${n.id}" data-open="${n.id}"><span class="sq" style="background:${a.color};width:26px;height:26px;border-radius:6px;color:#fff;display:flex;align-items:center;justify-content:center;flex:none">${ICON(a.icon, 14)}</span>
      <div class="grow"><b>${esc(n.title)}</b><div class="small muted ellipsis">${esc(n.body)}</div></div></div>`; }).join("") : `<div class="muted" style="padding:24px;text-align:center">${zh ? "没有新通知" : "No new notifications"}</div>`}</div>`;
    const g = $("#grid");
    g.hidden = !OS.grid;
    if (OS.grid) g.innerHTML = APPS.filter((a) => OS.frames[a.id]).map((a) => `<div class="gi" data-r="os.grid_${a.id}" data-app="${a.id}"><span class="sq" style="background:${a.color}">${ICON(a.icon, 20)}</span>${a.name[lang]}</div>`).join("");
  };
  document.addEventListener("click", (e) => {
    const t = e.target;
    const close = t.closest("[data-close]");
    if (close) { const n = OS.notes.find((x) => x.id === +close.dataset.close); if (n) OS.closed.push({ id: n.id, app: n.app, title: n.title }); dismiss(+close.dataset.close); return; }
    const note = t.closest("[data-note]");
    if (note) { const n = OS.notes.find((x) => x.id === +note.dataset.note); if (n) openNote(n); return; }
    const a = t.closest("[data-app]");
    if (a) { OS.activate(a.dataset.app); return; }
    if (t.closest("[data-clear]")) { OS.log = []; OS.notes = []; drawToasts(); drawPanels(); drawBar(); OS.report(); return; }
    const op = t.closest("[data-open]");
    if (op) { const n = OS.log.find((x) => x.id === +op.dataset.open); if (n) openNote(n); return; }
    if (t.closest("#bell")) { OS.center = !OS.center; OS.grid = false; drawPanels(); OS.report(); return; }
    if (t.closest(".launch")) { OS.grid = !OS.grid; OS.center = false; drawPanels(); OS.report(); return; }
    if (t.closest("#tray")) { OS.activate("settings", { page: "wifi" }); return; }
    if (!t.closest("#center") && !t.closest("#grid") && (OS.center || OS.grid)) { OS.center = OS.grid = false; drawPanels(); OS.report(); }
  });
  document.addEventListener("mousemove", () => { const w = win(OS.active); if (w && (w.K.pointer || w.K.hover)) { w.K.pointer = w.K.hover = null; OS.report(); } }, true);
  drawBar(); drawToasts();

  const inside = (el, hit) => hit && (el === hit || el.contains(hit));
  const box = (el, fx, fy, scale = 1) => {
    const b = el.getBoundingClientRect();
    if (b.width <= 0 || b.height <= 0) return null;
    let [l, t, r, bt] = [b.left, b.top, b.right, b.bottom];
    const sc = el.parentElement && el.parentElement.closest("[data-scroll]");
    if (sc) { const c = sc.getBoundingClientRect(); l = Math.max(l, c.left); t = Math.max(t, c.top); r = Math.min(r, c.right); bt = Math.min(bt, c.bottom); }
    // Enough to see what it is.
    if (r - l < 2 || bt - t < Math.max(2, Math.min(24, b.height * 0.6))) return null;
    return [l * scale + fx, t * scale + fy, (r - l) * scale, (bt - t) * scale, (l + r) / 2, (t + bt) / 2];
  };
  let covered = [], unseen = [];
  const rects = () => {
    const out = {};
    covered = [];
    unseen = [];
    document.querySelectorAll("#bar [data-r], #desk > div:not(#apps) [data-r]").forEach((el) => {
      const b = box(el, 0, 0);
      if (b && inside(el, document.elementFromPoint(b[4], b[5]))) out[el.dataset.r] = b.slice(0, 4).map(Math.round);
    });
    const f = OS.frames[OS.active], w = win(OS.active);
    if (f && w) {
      const fb = f.getBoundingClientRect();
      w.document.querySelectorAll("[data-r]").forEach((el) => {
        const b = box(el, fb.left, fb.top, zoom);
        if (!b) return;
        const name = `${OS.active}.${el.dataset.r}`;
        const top = document.elementFromPoint(b[4] * zoom + fb.left, b[5] * zoom + fb.top);
        if (top !== f) { if (top && top.closest("#toasts")) covered.push(name); return; }
        const hit = w.document.elementFromPoint(b[4], b[5]);
        if (inside(el, hit)) {
          out[name] = b.slice(0, 4).map(Math.round);
          if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) unseen.push(name);
        }
        else if (hit && hit.closest("[data-blocker]") && !el.closest("[data-blocker]")) covered.push(name);
      });
    }
    return out;
  };
  const collect = () => {
    const os = { active: OS.active, notes: OS.notes.map((n) => ({ id: n.id, app: n.app, title: n.title })), pops: { ...OS.pops }, closed: OS.closed, center: OS.center, grid: OS.grid, prefs: { ...OS.prefs }, clip: OS.clip,
      focus: null, pointer: null, blockers: [], loading: !$("#opening").hidden, ...(OS.popup ? { popup: OS.popup } : {}) };
    const state = { os };
    for (const id of Object.keys(OS.frames)) {
      const w = win(id);
      if (w && w.K.ready) { try { state[id] = w.K.snapshot(); } catch (e) { (os.errors = os.errors || []).push(`${id}: ${e}`); } }
    }
    const w = win(OS.active);
    if (w && w.K.ready) {
      const ae = w.document.activeElement;
      const el = ae && ae !== w.document.body && ae.closest ? ae.closest("[data-r]") : null;
      if (el && w.document.hasFocus()) {
        os.focus = `${OS.active}.${el.dataset.r}`;
        if (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA") os.field = { value: ae.value, sel: [ae.selectionStart, ae.selectionEnd] };
      }
      os.pointer = w.K.pointer ? `${OS.active}.${w.K.pointer}` : null;
      os.hover = w.K.hover ? `${OS.active}.${w.K.hover}` : null;
      os.blockers = w.K.allBlockers();
      os.loading ||= !!w.document.querySelector(".spinner, .skel");
    }
    for (const n of OS.notes) os.blockers.push({ id: `note_${n.id}`, modal: false, dismiss: [`os.note_close_${n.id}`] });
    return state;
  };
  let last = "", pending = false, inflight = false, again = false;
  const send = (force) => {
    pending = false;
    if (inflight) { again = true; return; }
    let state;
    const t0 = performance.now();
    try { state = collect(); } catch (e) { console.error(e); return; }
    const r = rects();
    state.os.covered = covered;
    state.os.unseen = unseen;
    const body = JSON.stringify({ state: { ...state, clicks: OS.clicks }, rects: r, vt: OS.vt(), t: Date.now() / 1000,
      geom: { sx: screenX, sy: screenY, ow: outerWidth, oh: outerHeight, iw: innerWidth, ih: innerHeight } });
    const key = body.replace(/"vt":[^,]*,"t":[^,]*,/, "");
    OS.cost = performance.now() - t0;
    if (!force && key === last) return;
    last = key;
    inflight = true;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1500);
    fetch(`/state?sid=${sid}`, { method: "POST", body, signal: ctrl.signal }).catch(() => { last = ""; again = true; })
      .finally(() => { clearTimeout(timer); inflight = false; if (again) { again = false; send(false); } });
  };
  OS.report = () => { if (!pending) { pending = true; setTimeout(() => send(false), 0); } };
  setInterval(() => send(false), 400);
  addEventListener("load", () => send(true));
  addEventListener("resize", () => OS.report());
})();
