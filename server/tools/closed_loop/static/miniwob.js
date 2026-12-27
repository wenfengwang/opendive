// Begins the only episode of a page of MiniWoB++ the way LiveStage does, and reports how the page judges it.
(async () => {
  const { seed, seconds, before, covered } = await (await fetch("/spec/miniwob")).json();
  const state = { request: "", begun: false, done: false, raw: 0, reason: null };
  let last = "";
  const begin = () => {
    Math.seedrandom(seed);
    core.EPISODE_MAX_TIME = 1000 * seconds;
    core.startEpisodeReal();
    document.body.style.zoom = "2";
    Object.assign(state, { request: document.getElementById("query").innerText, begun: true });
  };
  const report = () => {
    const geom = { sx: screenX, sy: screenY, ow: outerWidth, oh: outerHeight, iw: innerWidth, ih: innerHeight }, now = JSON.stringify({ state, geom });
    if (now === last) return;
    last = now;
    fetch("/state?sid=dev", { method: "POST", body: `{"t":${Date.now() / 1000},${now.slice(1)}` }).catch(() => {});
  };
  if (covered) {
    const style = document.createElement("style");
    style.textContent = `#query { position: relative; } #query, #query *, #query::selection, #query *::selection { color: transparent !important; }
      #query::after { content: ""; position: absolute; inset: 0; background: inherit; z-index: 1; pointer-events: none; }`;
    document.head.append(style);
  }
  while (true) {
    const { vt } = await (await fetch("/vt?sid=dev")).json();
    if (!state.begun && window.WOB_TASK_READY && window.core?.cover_div && (before === null || vt >= -1000 * before)) begin();
    if (state.begun && !state.done && WOB_DONE_GLOBAL) Object.assign(state, { done: true, raw: WOB_RAW_REWARD_GLOBAL, reason: WOB_REWARD_REASON ?? null });
    report();
    await new Promise((done) => setTimeout(done, 25));
  }
})();
