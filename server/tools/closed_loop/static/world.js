(() => {
  const q = new URLSearchParams(location.search);
  const W = window.W = { sid: q.get("sid") || "dev", lang: q.get("lang") || "en", q, clicks: [], state: {}, extra: () => ({}), synced: false };
  let base = { vt: 0, at: performance.now(), rate: 1, paused: false };
  W.vt = () => (base.paused ? base.vt : base.vt + (performance.now() - base.at) * base.rate);
  const poll = async () => {
    try {
      const j = await (await fetch(`/vt?sid=${W.sid}`, { cache: "no-store" })).json();
      base = { vt: j.vt, at: performance.now(), rate: j.rate, paused: j.paused };
      W.synced = true;
    } catch (e) {}
    setTimeout(poll, 25);
  };
  poll();
  W.t = (dict) => (dict[W.lang] || dict.en);
  W.apply = (dict) => document.querySelectorAll("[data-i]").forEach((el) => { el.textContent = W.t(dict)[el.dataset.i] ?? el.textContent; });
  const rects = () => {
    const out = {};
    document.querySelectorAll("[data-r]").forEach((el) => {
      const b = el.getBoundingClientRect();
      if (b.width > 0 && b.height > 0 && getComputedStyle(el).visibility !== "hidden") out[el.dataset.r] = [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)];
    });
    return out;
  };
  let last = "";
  const send = (force) => {
    const body = JSON.stringify({
      state: { ...W.state, ...W.extra(), clicks: W.clicks.slice(-60), scroll: Math.round(scrollY) }, rects: rects(), vt: W.vt(), t: Date.now() / 1000,
      geom: { sx: screenX, sy: screenY, ow: outerWidth, oh: outerHeight, iw: innerWidth, ih: innerHeight },
    });
    const key = body.replace(/"vt":[^,]*,"t":[^,]*,/, "");
    if (force || key !== last) { last = key; fetch(`/state?sid=${W.sid}`, { method: "POST", body, keepalive: body.length < 60000 }).catch(() => {}); }
  };
  W.report = () => send(true);
  setInterval(() => send(false), 50);
  document.addEventListener("mousedown", (e) => {
    const el = e.target.closest("[data-r]");
    W.clicks.push({ vt: Math.round(W.vt()), id: el ? el.dataset.r : null, x: e.clientX, y: e.clientY, t: Date.now() / 1000 });
    setTimeout(W.report, 0);
  }, true);
  document.addEventListener("input", () => setTimeout(W.report, 0), true);
  document.addEventListener("scroll", () => setTimeout(W.report, 0), true);
  addEventListener("load", () => W.report());
})();
