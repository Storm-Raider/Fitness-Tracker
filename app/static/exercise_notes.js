// The user's own note on an exercise ("Seat 4, narrow grip"): the box that shows
// and edits it, on the exercise page and in a session, and saving it.
//
// Like a set (static/set_queue.js), a note is kept on the phone first and sent from
// whichever page is open when there is signal. Only the newest text per exercise is
// kept, per user, so sending it twice does no harm.
//
// Notes are typed text: build the page with textContent, never HTML strings
// (tests/test_chat_js_safety.py).
(function () {
  const KEY = 'zenkai_unsent_notes_' + document.currentScript.dataset.user;
  const SEND_TIMEOUT = 12000;
  const RETRY = 30000;
  const MAX = 300;                 // as NoteIn in app/routes/exercises.py

  let memory = {};                 // used only while the phone refuses to store
  let memoryOnly = false;
  let stalled = false, running = null, retryTimer = null;
  const listeners = [];
  const boxes = new Set();

  function all() {
    if (memoryOnly) return { ...memory };
    try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; }
  }
  function store(notes) {
    memory = notes;
    try {
      if (Object.keys(notes).length) localStorage.setItem(KEY, JSON.stringify(notes));
      else localStorage.removeItem(KEY);
      memoryOnly = false;
    } catch { memoryOnly = true; }
  }
  const pending = id => all()[id];           // undefined when nothing waits
  function keep(id, note) { store({ ...all(), [id]: note }); }
  function emit(type, id, note) {
    boxes.forEach(b => b.changed(type, id));
    listeners.forEach(fn => { try { fn(type, id, note); } catch (e) { console.error(e); } });
  }

  // 'saved', 'stop' (no signal, or signed out: try later) or 'refused'
  async function send(id, note) {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), SEND_TIMEOUT);
    try {
      const r = await fetch(`/exercises/${id}/note`, {
        method: 'PUT', signal: stop.signal,
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ note }),
      });
      if (r.ok && !r.redirected) return 'saved';
      return r.status === 404 || r.status === 422 ? 'refused' : 'stop';
    } catch {
      return 'stop';
    } finally {
      clearTimeout(timer);
    }
  }
  async function run() {
    clearTimeout(retryTimer);
    for (;;) {
      const next = Object.entries(all())[0];
      if (!next) break;
      const [id, note] = next;
      const got = await send(id, note);
      if (got === 'stop') {
        stalled = true;
        retryTimer = setTimeout(sync, RETRY);
        emit('stalled');
        return;
      }
      stalled = false;
      const left = all();
      if (left[id] !== note) continue;       // changed while it was being sent: send that
      delete left[id];
      store(left);
      emit(got, id, note);
    }
    stalled = false;
  }
  function sync() {
    if (!running) running = run().finally(() => { running = null; });
    return running;
  }
  const syncIfAny = () => { if (Object.keys(all()).length) sync(); };

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function button(text, cls, onClick) {
    const b = el('button', cls, text);
    b.type = 'button';
    b.addEventListener('click', onClick);
    return b;
  }

  // One box in the page. show(id, name, note) draws an exercise's note; note is what
  // the server last said, and one still waiting on this phone wins over it.
  function box(root) {
    let id = null, name = '', note = '', field = null, refused = false;

    // Text left in an open editor is kept, not lost: moving to another exercise
    // (a superset does it by itself) or leaving the page saves it. Cancel doesn't.
    function commit() {
      if (!field) return false;
      const text = field.value.trim();
      field = null;
      if (text === note) return false;
      note = text;
      refused = false;
      keep(id, text);
      return true;
    }
    function view(focus) {
      field = null;
      root.textContent = '';
      let btn;
      if (note) {
        const row = el('div', 'xnote-row');
        const body = el('div', 'xnote-body');
        body.append(el('span', 'xnote-lbl', 'Your note'), el('p', 'xnote-text', note));
        btn = button('Edit', 'btn btn-ghost', edit);
        btn.setAttribute('aria-label', 'Edit your note');
        row.append(body, btn);
        root.append(row);
      } else {
        btn = button('Add exercise note', 'btn btn-ghost xnote-add', edit);
        root.append(btn);
      }
      const status = el('p', 'xnote-lbl');
      status.setAttribute('role', 'status');
      root.append(status);
      if (refused) status.textContent = "The note wasn't saved. Edit it to try again.";
      else if (stalled && pending(id) !== undefined) status.textContent = 'Kept on this phone. It uploads when the signal is back.';
      if (focus) btn.focus({ preventScroll: true });
    }
    function edit() {
      root.textContent = '';
      const form = el('form', 'xnote-form');
      const label = el('label', 'xnote-lbl', `Shows every time you do ${name}`);
      field = el('textarea');
      field.id = root.id + '-field';
      label.htmlFor = field.id;
      field.rows = 2;
      field.maxLength = MAX;
      field.placeholder = 'e.g. seat 4, narrow grip';
      field.value = note;
      const save = el('button', 'btn btn-primary', 'Save note');
      save.type = 'submit';
      const btns = el('div', 'xnote-btns');
      btns.append(save, button('Cancel', 'btn btn-ghost', () => view(true)));
      form.append(label, field, btns);
      form.addEventListener('submit', e => {
        e.preventDefault();
        const changed = commit();
        view(true);
        if (!changed) return;
        if (window.announce) window.announce(note ? 'Note saved' : 'Note removed');
        sync();
      });
      root.append(form);
      field.focus();
      field.setSelectionRange(note.length, note.length);
    }

    const self = {
      show(exId, exName, saved) {
        if (field && exId === id) return;      // being typed: leave it alone
        if (commit()) sync();
        if (exId !== id) refused = false;
        id = exId; name = exName;
        const waiting = pending(id);
        note = waiting !== undefined ? waiting : (saved || '');
        root.hidden = !id;
        if (id) view();
      },
      changed(type, exId) {
        if (exId !== undefined && Number(exId) !== id) return;
        if (type === 'refused') refused = true;
        if (id && !field) view(root.contains(document.activeElement));
      },
      commit,
    };
    boxes.add(self);
    return self;
  }

  window.ExerciseNotes = { box, sync, pending, on: fn => { listeners.push(fn); } };

  window.addEventListener('pagehide', () => { boxes.forEach(b => b.commit()); });
  // Back to this page as it was left: an editor open then has been saved since.
  window.addEventListener('pageshow', e => {
    if (!e.persisted) return;
    boxes.forEach(b => b.changed());
    syncIfAny();
  });
  window.addEventListener('online', syncIfAny);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) syncIfAny(); });
  document.addEventListener('DOMContentLoaded', syncIfAny);
})();
