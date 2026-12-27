// Opens a made application in the state that /spec/made has, and reports every later one.
(async () => {
  const { size, state } = await (await fetch("/spec/made")).json();
  while (innerWidth !== size[0] || innerHeight !== size[1]) await new Promise((done) => setTimeout(done, 20));
  RT.set(state);
  let last = "";
  const report = () => {
    const { data, ui, sys: { pointer, ...sys } } = RT.get(), now = JSON.stringify({ data, ui, sys, errors: RT.errors });
    if (now === last) return;
    last = now;
    fetch("/state?sid=dev", { method: "POST", body: `{"t":${Date.now() / 1000},"state":${now},"geom":{"iw":${innerWidth},"ih":${innerHeight}}}` }).catch(() => {});
  };
  report();
  setInterval(report, 50);
})();
