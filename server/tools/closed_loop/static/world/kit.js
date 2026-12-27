(() => {
  const OS = window.parent !== window ? window.parent.OS : null;
  const q = new URLSearchParams(location.search);
  const K = window.K = {
    os: OS, q, app: document.documentElement.dataset.app, lang: q.get("lang") || "en",
    lagx: parseFloat(q.get("lag") || "1"), state: () => ({}), blockers: () => [], ready: false, handlers: {},
  };
  const NOW = Date.parse(`${q.get("now") || "2026-12-16T09:41"}:00Z`) + 1000 * Number(q.get("sec") || 0);
  K.vt = () => (OS ? OS.vt() : performance.now());
  K.ran = () => (OS ? OS.ran() : performance.now());
  K.now = () => new Date(NOW + K.ran());
  const timers = [];
  // vt is 0 where the user's request ends, and a model must not be able to see that moment. So only what a task sets may count from it.
  // What the desktop does by itself counts from the start of the episode.
  K.at = (ms, fn) => { timers.push({ clock: K.vt, ms, fn }); };
  K.since = (ms, fn) => { timers.push({ clock: K.ran, ms, fn }); };
  K.event = (name, ms, fn) => (q.has(name) ? K.at(Number(q.get(name)) * 1000, fn) : K.since(ms, fn));
  K.after = (ms, fn) => K.at(K.vt() + ms, fn);
  K.lag = (ms) => ms * K.lagx;
  K.wait = (ms) => new Promise((resolve) => K.after(K.lag(ms) + (OS ? OS.late() : 0), resolve));
  setInterval(() => {
    const over = (t) => t.clock() - t.ms;
    const due = timers.filter((t) => over(t) >= 0).sort((a, b) => over(b) - over(a));
    if (!due.length) return;
    for (const t of due) timers.splice(timers.indexOf(t), 1);
    for (const t of due) { try { t.fn(); } catch (e) { console.error(e); } }
    K.report();
  }, 30);
  K.report = () => OS && OS.report();
  K.on = (type, fn) => { (K.handlers[type] = K.handlers[type] || []).push(fn); };
  K._emit = (type, data) => (K.handlers[type] || []).forEach((fn) => fn(data));
  K.emit = (type, data) => (OS ? OS.emit(type, data) : K._emit(type, data));
  K.notify = (n) => OS && OS.notify({ ...n, app: K.app });
  K.badge = (n) => OS && OS.badge(K.app, n);
  K.copy = (text) => { if (OS) OS.clip = text; };
  K.open = (app, data) => OS && OS.activate(app, data);
  K.has = (id) => !OS || id in OS.frames;
  K.peer = (id) => { const f = OS && OS.frames[id]; const k = f && f.contentWindow && f.contentWindow.K; return k && k.ready ? k : null; };
  K.people = async () => { const j = await K.data("people"); K.me = j.me; K.ppl = j.people; return j; };
  K.person = (id) => (K.ppl || []).find((p) => p.id === id || p.email === id || p.name === id);
  K.data = async (name) => { const j = await (await fetch(`data/${name}.json`, { cache: "no-store" })).json(); return j[K.lang] || j; };
  K.t = (dict, key) => (dict[K.lang] || dict.en)[key] ?? key;
  K.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  K.icon = (name, size, extra) => window.ICON(name, size, extra);
  K.zh = K.lang === "zh";
  const COLORS = ["#1a73e8", "#d93025", "#188038", "#e37400", "#a142f4", "#007b83", "#c5221f", "#3949ab", "#00897b", "#6d4c41", "#ad1457", "#5f6368"];
  K.color = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.codePointAt(0)) >>> 0; return COLORS[h % COLORS.length]; };
  K.initials = (name) => { const s = String(name).trim(); if (/[一-鿿]/.test(s)) return s.slice(-2); return s.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase(); };
  K.avatar = (name, cls = "") => `<span class="avatar ${cls}" style="background:${K.color(name)}">${K.esc(K.initials(name))}</span>`;
  K.hm = (hhmm) => {
    const [h, m] = hhmm.split(":").map(Number);
    if (K.zh || (OS && OS.prefs.clock24)) return `${h}:${String(m).padStart(2, "0")}`;
    return `${((h + 11) % 12) + 1}${m ? ":" + String(m).padStart(2, "0") : ""}${h < 12 ? " AM" : " PM"}`;
  };
  K.hmLong = (hhmm) => {
    const [h, m] = hhmm.split(":").map(Number);
    if (K.zh) return `${h < 12 ? "上午" : "下午"}${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")}`;
    return (OS && OS.prefs.clock24) ? `${h}:${String(m).padStart(2, "0")}` : `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
  };
  const WD = { en: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], zh: ["周日", "周一", "周二", "周三", "周四", "周五", "周六"] };
  const WDL = { en: ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"], zh: ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"] };
  const MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MOL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  K.date = (iso) => new Date(iso + "T00:00:00Z");
  K.iso = (d) => d.toISOString().slice(0, 10);
  K.addDays = (iso, n) => K.iso(new Date(K.date(iso).getTime() + n * 86400000));
  K.wd = (iso, long) => (long ? WDL : WD)[K.zh ? "zh" : "en"][K.date(iso).getUTCDay()];
  K.md = (iso) => { const d = K.date(iso); return K.zh ? `${d.getUTCMonth() + 1}月${d.getUTCDate()}日` : `${MO[d.getUTCMonth()]} ${d.getUTCDate()}`; };
  K.month = (iso, long = true) => { const d = K.date(iso); return K.zh ? `${d.getUTCFullYear()}年${d.getUTCMonth() + 1}月` : `${(long ? MOL : MO)[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  K.today = K.iso(new Date(NOW));
  K.ago = (iso) => {
    const d = iso.slice(0, 10);
    if (d === K.today) return K.hm(iso.slice(11, 16));
    if (d >= K.addDays(K.today, -6)) return K.wd(d);
    return K.md(d);
  };
  K.money = (v) => (K.zh ? "¥" : "$") + Number(v).toFixed(2);
  K.dlg = null;
  K.dialog = ({ title, html, buttons = [], r = "dlg", width, blocker = false, onClose }) => {
    K.closeDialog();
    const back = document.createElement("div");
    back.className = "backdrop";
    if (blocker) back.dataset.blocker = r;
    back.innerHTML = `<div class="dialog" data-r="${r}" ${width ? `style="width:${width}px"` : ""}>${title ? `<h3>${title}</h3>` : ""}<div class="dbody">${html || ""}</div>
      <div class="actions">${buttons.map((b, i) => `<button class="btn ${b.kind || ""}" data-i="${i}" data-r="${b.r}">${b.label}</button>`).join("")}</div></div>`;
    back.addEventListener("click", (e) => {
      const b = e.target.closest("[data-i]");
      if (b && !b.disabled) { const fn = buttons[+b.dataset.i].onClick; if (!fn || fn() !== false) K.closeDialog(); K.report(); }
    });
    document.body.appendChild(back);
    K.dlg = { el: back, r, blocker, cancel: buttons.filter((b) => b.cancel).map((b) => b.r), onClose };
    K.report();
    return back;
  };
  K.closeDialog = () => {
    if (!K.dlg) return;
    const d = K.dlg;
    K.dlg = null;
    d.el.remove();
    if (d.onClose) d.onClose();
    K.report();
  };
  K.popup = null;
  K.pop = (pop, ended) => {
    if (K.popup) K.popup.end("gone");
    const el = document.createElement("div"), main = pop.buttons.findIndex((_, i) => !pop.close.includes(i));
    el.className = `popup popup-${pop.look}${pop.filled ? " popup-filled" : ""}`;
    el.dataset.blocker = "pop";
    el.style.setProperty("--hue", pop.hue);
    el.innerHTML = `<div class="popup-box" data-r="pop">${pop.look === "dialog" && pop.art ? `<div class="popup-art"></div>` : ""}<div class="grow"><h4>${K.esc(pop.title)}</h4><p>${K.esc(pop.text)}</p></div>
      <div class="popup-acts">${pop.buttons.map((label, i) => `<button class="btn ${i === main ? "primary" : ""}" data-r="pop_${i}" data-press="${i}">${K.esc(label)}</button>`).join("")}</div>
      ${pop.close.includes("x") ? `<button class="ib sm popup-x" data-r="pop_x" data-press="x">${K.icon("x", 16)}</button>` : ""}</div>`;
    const end = (how) => {
      if (!K.popup || K.popup.end !== end) return;
      K.popup = null;
      el.remove();
      document.body.style.paddingTop = "";
      ended(how);
      if ((pop.after || [])[how]) K.snack(K.esc(pop.after[how]));
      K.report();
    };
    el.addEventListener("click", (e) => { const b = e.target.closest("[data-press]"); e.stopPropagation(); if (b) end(b.dataset.press); });
    document.body.appendChild(el);
    if (pop.look === "strip") document.body.style.paddingTop = `${el.offsetHeight}px`;
    K.popup = { pop, end };
    K.report();
  };
  K.menuOpen = null;
  K.menu = (anchor, items, { r = "menu", align = "left", above = false, onClose } = {}) => {
    K.closeMenu();
    const m = document.createElement("div");
    m.className = "menu";
    m.dataset.r = r;
    m.innerHTML = items.map((it, i) => it === "-" ? `<div class="sep"></div>` :
      `<div class="mi" data-i="${i}" data-r="${it.r}">${it.icon ? K.icon(it.icon, 16) : it.check !== undefined ? `<span style="width:16px">${it.check ? "✓" : ""}</span>` : ""}<span>${it.label}</span>${it.key ? `<span class="key">${it.key}</span>` : ""}${it.sub ? `<span class="key">▸</span>` : ""}</div>`).join("");
    document.body.appendChild(m);
    const b = anchor.getBoundingClientRect();
    const w = m.offsetWidth, h = m.offsetHeight;
    let x = align === "right" ? b.right - w : b.left, y = above ? b.top - h - 4 : b.bottom + 4;
    if (anchor.dataset.atx) { x = +anchor.dataset.atx; y = +anchor.dataset.aty; }
    x = Math.max(4, Math.min(x, innerWidth - w - 4));
    if (y + h > innerHeight - 4) y = Math.max(4, b.top - h - 4);
    m.style.left = x + "px"; m.style.top = y + "px";
    m.addEventListener("click", (e) => {
      const el = e.target.closest("[data-i]");
      if (!el) return;
      const it = items[+el.dataset.i];
      if (it.sub) { it.sub(el); return; }
      K.closeMenu();
      it.onClick && it.onClick();
      K.report();
    });
    m.addEventListener("mouseover", (e) => {
      const el = e.target.closest("[data-i]");
      if (el && items[+el.dataset.i].sub && items[+el.dataset.i].hover !== false) items[+el.dataset.i].sub(el);
    });
    K.menuOpen = { el: m, r, onClose };
    K.report();
    return m;
  };
  K.closeMenu = () => {
    if (!K.menuOpen) return;
    const m = K.menuOpen;
    K.menuOpen = null;
    m.el.remove();
    if (m.onClose) m.onClose();
    K.report();
  };
  document.addEventListener("mousedown", (e) => {
    if (K.menuOpen && !e.target.closest(".menu") && !e.target.closest("[data-keepmenu]")) K.closeMenu();
  }, true);
  const SHT = {
    en: { title: "Share", add: "Add people, groups and calendar events", people: "People with access", owner: "Owner", general: "General access", restricted: "Restricted", restrictedD: "Only people with access can open with the link",
      link: "Anyone with the link", linkD: "Anyone on the internet with the link can view", viewer: "Viewer", commenter: "Commenter", editor: "Editor", notify: "Notify people", message: "Message", copy: "Copy link", done: "Done", send: "Send", cancel: "Cancel", copied: "Link copied", you: "(you)" },
    zh: { title: "共享", add: "添加用户、群组和日历活动", people: "有权访问的用户", owner: "所有者", general: "一般访问权限", restricted: "受限", restrictedD: "只有拥有访问权限的用户才能通过链接打开",
      link: "知道链接的任何人", linkD: "互联网上知道链接的任何人都可以查看", viewer: "查看者", commenter: "评论者", editor: "编辑者", notify: "通知用户", message: "消息", copy: "复制链接", done: "完成", send: "发送", cancel: "取消", copied: "链接已复制", you: "（你）" },
  };
  K.shareState = null;
  K.share = ({ name, people = [], access = "restricted", url, onDone }) => {
    const t = SHT[K.lang] || SHT.en;
    const st = (K.shareState = { name, people: people.map((p) => ({ ...p })), access, pending: [], role: "editor", ac: [], notify: true });
    const draw = () => {
      const box = K.dlg && K.dlg.el.querySelector(".dbody");
      if (!box) return;
      const keep = box.querySelector("#sh_input") ? box.querySelector("#sh_input").value : "";
      const focused = document.activeElement && document.activeElement.id === "sh_input";
      box.innerHTML = `<div style="position:relative"><div class="row field" style="height:auto;min-height:40px;flex-wrap:wrap;gap:4px;padding:4px 8px">${st.pending.map((id) => `<span class="chip" data-r="sh_chip_${id}">${K.esc(K.person(id).name)}<span data-r="sh_rm_${id}" data-shrm="${id}" style="cursor:pointer">✕</span></span>`).join("")}
          <input id="sh_input" data-r="sh_input" placeholder="${st.pending.length ? "" : t.add}" autocomplete="off" style="border:0;outline:none;flex:1;min-width:160px;height:30px;background:transparent">
          ${st.pending.length ? `<button class="btn" style="height:30px" data-r="sh_role" data-shrole="pending">${t[st.role]} ${K.icon("down", 12)}</button>` : ""}</div>
        <div class="ac" id="sh_ac" ${st.ac.length ? "" : "hidden"}>${st.ac.map((id) => { const p = K.person(id); return `<div data-r="sh_ac_${id}" data-shac="${id}">${K.avatar(p.name, "sm")}<span><b>${K.esc(p.name)}</b> <span class="small muted">${p.email}</span></span></div>`; }).join("")}</div></div>
        ${st.pending.length ? `<label class="row small" style="gap:8px;margin:12px 0" data-r="sh_notify"><span class="cb on">${K.icon("check", 11)}</span>${t.notify}</label><textarea class="field" data-r="sh_msg" rows="3" placeholder="${t.message}"></textarea>` : `
        <div style="margin:16px 0 6px;font-weight:500">${t.people}</div>
        <div class="row" style="gap:10px;height:44px">${K.avatar(K.me.name)}<div class="grow"><div>${K.esc(K.me.name)} ${t.you}</div><div class="small muted">${K.me.email}</div></div><span class="muted small">${t.owner}</span></div>
        ${st.people.map((p) => `<div class="row" style="gap:10px;height:44px" data-r="sh_person_${p.id}">${K.avatar(K.person(p.id).name)}<div class="grow"><div>${K.esc(K.person(p.id).name)}</div><div class="small muted">${K.person(p.id).email}</div></div><button class="btn link" data-r="sh_prole_${p.id}" data-shrole="${p.id}">${t[p.role]} ${K.icon("down", 12)}</button></div>`).join("")}
        <div style="margin:16px 0 6px;font-weight:500">${t.general}</div>
        <div class="row" style="gap:10px"><span class="avatar" style="background:${st.access === "link" ? "#188038" : "#5f6368"}">${K.icon(st.access === "link" ? "globe" : "lock", 16)}</span><div class="grow"><button class="btn link" style="padding:0;font-weight:500;color:inherit" data-r="sh_access" data-shacc="1">${st.access === "link" ? t.link : t.restricted} ${K.icon("down", 12)}</button><div class="small muted">${st.access === "link" ? t.linkD : t.restrictedD}</div></div></div>`}`;
      const inp = box.querySelector("#sh_input");
      inp.value = keep;
      if (focused) inp.focus();
      inp.addEventListener("input", () => { const v = inp.value.trim().toLowerCase(); st.ac = v ? (K.ppl || []).filter((p) => !st.pending.includes(p.id) && !st.people.some((x) => x.id === p.id) && (p.name.toLowerCase().includes(v) || p.email.startsWith(v))).slice(0, 5).map((p) => p.id) : []; const ac = box.querySelector("#sh_ac"); ac.hidden = !st.ac.length; ac.innerHTML = st.ac.map((id) => { const p = K.person(id); return `<div data-r="sh_ac_${id}" data-shac="${id}">${K.avatar(p.name, "sm")}<span><b>${K.esc(p.name)}</b> <span class="small muted">${p.email}</span></span></div>`; }).join(""); K.report(); });
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && st.ac.length) { e.preventDefault(); pick(st.ac[0]); } });
      const foot = K.dlg.el.querySelector(".actions");
      foot.innerHTML = st.pending.length ? `<button class="btn" data-r="sh_cancel" data-shbtn="cancel">${t.cancel}</button><button class="btn primary" data-r="sh_send" data-shbtn="send">${t.send}</button>`
        : `<button class="btn" style="margin-right:auto" data-r="sh_copy" data-shbtn="copy">${K.icon("link", 15)}${t.copy}</button><button class="btn primary" data-r="sh_done" data-shbtn="done">${t.done}</button>`;
      K.report();
    };
    const pick = (id) => { st.pending.push(id); st.ac = []; const i = K.dlg.el.querySelector("#sh_input"); if (i) i.value = ""; draw(); K.dlg.el.querySelector("#sh_input").focus(); };
    const roleMenu = (who, anchor) => K.menu(anchor, ["viewer", "commenter", "editor"].map((r) => ({ r: `role_${r}`, label: t[r], check: (who === "pending" ? st.role : st.people.find((p) => p.id === who).role) === r,
      onClick: () => { if (who === "pending") st.role = r; else st.people.find((p) => p.id === who).role = r; draw(); } })), { r: "role_menu", align: "right" });
    const back = K.dialog({ title: `${t.title} “${K.esc(name)}”`, r: "share", width: 520, html: "", buttons: [], onClose: () => { K.shareState = null; } });
    K.dlg.cancel = ["sh_cancel"];
    back.addEventListener("click", (e) => {
      const ac = e.target.closest("[data-shac]"), rm = e.target.closest("[data-shrm]"), ro = e.target.closest("[data-shrole]"), acc = e.target.closest("[data-shacc]"), b = e.target.closest("[data-shbtn]");
      if (ac) pick(ac.dataset.shac);
      else if (rm) { st.pending = st.pending.filter((x) => x !== rm.dataset.shrm); draw(); }
      else if (ro) roleMenu(ro.dataset.shrole, ro);
      else if (acc) K.menu(acc, [{ r: "acc_restricted", icon: "lock", label: t.restricted, onClick: () => { st.access = "restricted"; draw(); } }, { r: "acc_link", icon: "globe", label: t.link, onClick: () => { st.access = "link"; draw(); } }], { r: "access_menu" });
      else if (b) {
        const k = b.dataset.shbtn;
        if (k === "cancel") { st.pending = []; draw(); }
        else if (k === "copy") { K.copy(url || `https://drive.northwind.io/${encodeURIComponent(name)}`); K.snack(t.copied); }
        else { if (k === "send") st.people.push(...st.pending.map((id) => ({ id, role: st.role }))); onDone && onDone(st.people, st.access); K.closeDialog(); }
      }
      K.report();
    });
    draw();
    setTimeout(() => { const i = K.dlg && K.dlg.el.querySelector("#sh_input"); if (i) i.focus(); K.report(); }, 0);
  };
  K.snackState = null;
  K.snack = (text, { action, onAction, ms = 5000, r = "snack" } = {}) => {
    K.hideSnack();
    const el = document.createElement("div");
    el.className = "snack";
    el.dataset.r = r;
    el.innerHTML = `<span>${text}</span>${action ? `<button data-r="${r}_action">${action}</button>` : ""}<button class="ib sm" style="color:#fff" data-r="${r}_close">${K.icon("x", 16)}</button>`;
    el.addEventListener("click", (e) => {
      if (e.target.closest(`[data-r="${r}_action"]`)) { onAction && onAction(); K.hideSnack(); }
      else if (e.target.closest(`[data-r="${r}_close"]`)) K.hideSnack();
      K.report();
    });
    document.body.appendChild(el);
    const token = {};
    K.snackState = { el, text, action: action || null, token };
    K.after(ms, () => { if (K.snackState && K.snackState.token === token) K.hideSnack(); });
    K.report();
  };
  K.hideSnack = () => { if (K.snackState) { K.snackState.el.remove(); K.snackState = null; K.report(); } };
  K.snapshot = () => {
    const s = K.state();
    if (K.error) s.error = K.error;
    if (K.snackState) s.snack = { text: K.snackState.text.replace(/<[^>]*>/g, ""), action: K.snackState.action };
    if (K.menuOpen) s.menu = K.menuOpen.r;
    if (K.shareState) { const i = K.dlg && K.dlg.el.querySelector("#sh_input"); s.share = { ...K.shareState, people: K.shareState.people.map((p) => ({ ...p })), pending: [...K.shareState.pending], ac: [...K.shareState.ac], input: i ? i.value : "" }; }
    if (K.dlg) s.dialog = K.dlg.r;
    return s;
  };
  K.allBlockers = () => {
    const out = [...K.blockers()];
    if (K.popup) out.push({ id: "pop", modal: K.popup.pop.look === "dialog", dismiss: K.popup.pop.close.map((c) => `${K.app}.pop_${c}`) });
    if (K.dlg && K.dlg.blocker) out.push({ id: K.dlg.r, modal: true, dismiss: K.dlg.cancel.map((r) => `${K.app}.${r}`), focus: K.dlg.el.contains(document.activeElement) });
    return out;
  };
  const editable = (el) => el && (el.isContentEditable || (el.tagName === "INPUT" && !["checkbox", "radio", "range"].includes(el.type)) || el.tagName === "TEXTAREA");
  K.editable = editable;
  document.addEventListener("paste", (e) => {
    if (!OS || !editable(document.activeElement)) return;
    e.preventDefault();
    if (OS.clip) document.execCommand("insertText", false, OS.clip);
  }, true);
  const copySel = () => {
    const a = document.activeElement;
    if (a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA")) return a.value.substring(a.selectionStart, a.selectionEnd);
    return String(getSelection());
  };
  document.addEventListener("copy", () => { const s = copySel(); if (s && OS) OS.clip = s; }, true);
  document.addEventListener("cut", () => { const s = copySel(); if (s && OS) OS.clip = s; }, true);
  const where = (e) => { const s = e.target.closest && e.target.closest("[data-scroll]"); return s ? s.dataset.scroll : null; };
  const hovered = (e) => { const r = e.target.closest && e.target.closest(".mr, .m"); return r ? r.dataset.r : null; };
  document.addEventListener("mousemove", (e) => { const p = where(e), h = hovered(e); if (p !== K.pointer || h !== K.hover) { K.pointer = p; K.hover = h; K.report(); } }, true);
  document.addEventListener("wheel", (e) => {
    K.pointer = where(e);
    let el = e.target.nodeType === 1 ? e.target : e.target.parentElement;
    for (; el && el !== document.body; el = el.parentElement) {
      const st = getComputedStyle(el);
      if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight) {
        e.preventDefault();
        el.scrollTop += Math.sign(e.deltaY) * 50;
        return;
      }
    }
  }, { capture: true, passive: false });
  document.addEventListener("mousedown", (e) => {
    const el = e.target.closest && e.target.closest("[data-r]");
    OS && OS.click(el ? `${K.app}.${el.dataset.r}` : null);
  }, true);
  for (const ev of ["input", "focusin", "focusout", "scroll", "keyup", "mouseup", "click"]) document.addEventListener(ev, () => setTimeout(K.report, 0), true);
  new MutationObserver(() => K.report()).observe(document.documentElement, { childList: true, subtree: true, attributes: true, characterData: true });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { if (K.menuOpen) K.closeMenu(); else if (K.dlg) { if (K.dlg.cancel.length) K.closeDialog(); } }
  });
  const dress = (prefs) => document.body.classList.toggle("dark", !!prefs.dark && K.app !== "shop");
  K.on("prefs", dress);
  document.documentElement.classList.toggle("still", q.get("still") === "1");
  K.start = async (fn) => {
    if (OS) await OS.synced;
    if (OS) dress(OS.prefs);
    try { await fn(); } catch (e) { K.error = String(e && e.stack || e); }
    K.ready = true;
    K.report();
  };
  addEventListener("error", (e) => { K.error = String(e.message); });
})();
