const state = {
  data: {
    notes: [['Milk', 'Shop'], ['Bread', 'Shop'], ['Paint', 'Shed'], ['Paint', 'Shed'], ['Candles', 'Attic'], ['Ladder', 'Shed'], ['Batteries', 'Shop'], ['Blankets', 'Attic'], ['Garden hose', 'Shed'], ['Tea', 'Shop']].map(([title, place], i) => ({ id: `note-${i + 1}`, title, place, done: false })),
    autosave: true,
  },
  ui: { chosen: null, menu: null, branches: ['Shop', 'Shed', 'Attic'], place: null, query: '' },
};
function view(s) {
  const rows = s.data.notes.filter(n => (!s.ui.place || n.place === s.ui.place) && n.title.toLowerCase().includes(s.ui.query.toLowerCase())), chosen = s.data.notes.find(n => n.id === s.ui.chosen);
  return `<div class="app"><div class="top"><b>Notes</b><input value="${esc(s.ui.query)}" placeholder="Search" oninput="search(value)"><button onclick="all()">All places</button><label><input type="checkbox" ${s.data.autosave ? 'checked' : ''} onclick="autosave()"> Save by itself</label></div>
  <div class="side">${['Shop', 'Shed', 'Attic'].map(p => `<div class="row"><span onclick="branch('${p}')">${s.ui.branches.includes(p) ? '▾' : '▸'}</span> <span onclick="go('${p}')">${p}</span></div>${s.ui.branches.includes(p) ? `<div class="under">${s.data.notes.filter(n => n.place === p).length} notes</div>` : ''}`).join('')}</div>
  <div class="list" data-scroll="list">${rows.map(n => `<div class="row ${n.id === s.ui.chosen ? 'chosen' : ''}" onclick="choose('${n.id}')" oncontextmenu="openMenu('${n.id}', x, y)">${esc(n.title)} <i>${n.place}${n.done ? ', done' : ''}</i></div>`).join('')}</div>
  <div class="details">${chosen ? `<h3>${esc(chosen.title)}</h3><p>Kept in: ${chosen.place}</p><button onclick="finish('${chosen.id}')">${chosen.done ? 'Not done yet' : 'Done'}</button>` : 'Choose a note to see more about it.'}</div>
  ${s.ui.menu ? `<div class="menu" data-popup style="left:${s.ui.menu.x}px;top:${s.ui.menu.y}px"><div onclick="copy('${s.ui.menu.id}')">Copy</div><div onclick="remove('${s.ui.menu.id}')">Remove</div></div>` : ''}</div>`;
}
const act = {
  search(s, text) { s.ui.query = text; },
  all(s) { s.ui.place = null; },
  autosave(s) { s.data.autosave = !s.data.autosave; },
  branch(s, place) { s.ui.branches = s.ui.branches.includes(place) ? s.ui.branches.filter(p => p !== place) : [...s.ui.branches, place]; },
  go(s, place) { s.ui.place = place; },
  choose(s, id) { s.ui.chosen = id; s.ui.menu = null; },
  finish(s, id) { const n = s.data.notes.find(n => n.id === id); n.done = !n.done; },
  openMenu(s, id, x, y) { s.ui.menu = { id, x, y }; },
  copy(s, id) { const n = s.data.notes.find(n => n.id === id); s.data.notes.push({ ...n, id: `note-${s.data.notes.length + 1}`, title: `${n.title} (copy)` }); s.ui.menu = null; },
  remove(s, id) { s.data.notes = s.data.notes.filter(n => n.id !== id); s.ui.menu = null; },
  dismiss(s) { if (s.ui.menu) s.ui.menu = null; },
};
const keys = {};
