const LETTERS = [
  ['Harbour fair', 'The stalls open at nine on Tuesday. Everybody who wants to sell something has to be there an hour before that, with a table and a cloth. The boat from the other side comes at ten and brings most of the guests, so the first hour is quiet. Please tell Ann how many tables you need.'],
  ['Harbour fare', 'The new prices start in March. A single trip costs four pounds, and children travel for half of that. Old tickets can be used until the end of the summer.'],
  ['Garden day', 'We meet at the shed at two on Saturday. Bring gloves and a hat. The hedge has to be cut, and the pond needs a new pump. If it rains, we do it a week later.'],
  ['Choir', 'The next concert is in the old mill. We sing eleven songs, and two of them are new. The notes lie in the blue box.'],
];
const state = {
  data: { letters: LETTERS.map(([title, text], i) => ({ id: `letter-${i + 1}`, title, text, flag: false, star: false, bin: false })) },
  ui: { open: null, text: '', dialog: null, name: '', from: '', kind: '', error: '' },
};
function view(s) {
  const open = s.data.letters.find(l => l.id === s.ui.open);
  return `<div class="app"><div class="list" data-scroll="list"><button onclick="add()">New letter</button>${s.data.letters.map(l => `<div class="row ${l.id === s.ui.open ? 'chosen' : ''}" onclick="read('${l.id}')">${esc(l.title)}${l.flag ? ', flagged' : ''}${l.star ? ', starred' : ''}${l.bin ? ', to be thrown away' : ''}</div>`).join('')}</div>
  <div class="page">${open ? `<div class="tools"><button title="Flag it" onclick="flag('${open.id}')">${icon('flag', 16)}</button><button title="Give it a star" onclick="star('${open.id}')">${icon('star', 16)}</button><button title="Throw it away" onclick="bin('${open.id}')">${icon('bin', 16)}</button></div><textarea oninput="write(value)">${esc(s.ui.text)}</textarea><button onclick="save()">Save</button>` : 'No letter is open.'}</div>
  ${s.ui.dialog ? `<div class="shade" data-modal><div class="dialog"><h3>New letter</h3><label>Title <input value="${esc(s.ui.name)}" oninput="setName(value)"></label><label>From <input value="${esc(s.ui.from)}" oninput="setFrom(value)"></label><label>Kind <select onchange="setKind(value)"><option value="">Choose</option><option value="private" ${s.ui.kind === 'private' ? 'selected' : ''}>Private</option><option value="club" ${s.ui.kind === 'club' ? 'selected' : ''}>Club</option></select></label><p>${s.ui.error}</p><button onclick="dismiss()">Cancel</button><button onclick="create()">Create</button></div></div>` : ''}</div>`;
}
const mark = (s, id, name) => { const l = s.data.letters.find(l => l.id === id); l[name] = !l[name]; };
const act = {
  read(s, id) { s.ui.open = id; s.ui.text = s.data.letters.find(l => l.id === id).text; },
  write(s, value) { s.ui.text = value; },
  save(s) { s.data.letters.find(l => l.id === s.ui.open).text = s.ui.text; },
  flag(s, id) { mark(s, id, 'flag'); },
  star(s, id) { mark(s, id, 'star'); },
  bin(s, id) { mark(s, id, 'bin'); },
  add(s) { s.ui.dialog = 'new'; s.ui.name = ''; s.ui.from = ''; s.ui.kind = ''; s.ui.error = ''; },
  setName(s, value) { s.ui.name = value; },
  setFrom(s, value) { s.ui.from = value; },
  setKind(s, value) { s.ui.kind = value; },
  create(s) {
    if (!s.ui.name.trim() || !s.ui.kind) { s.ui.error = 'A letter needs a title and a kind.'; return; }
    s.data.letters.push({ id: `letter-${s.data.letters.length + 1}`, title: s.ui.name.trim(), from: s.ui.from, text: '', flag: false, star: false, bin: false, kind: s.ui.kind });
    s.ui.dialog = null; s.ui.error = '';
  },
  dismiss(s) { s.ui.dialog = null; },
};
const keys = {};
