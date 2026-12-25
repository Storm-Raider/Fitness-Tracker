// Sets logged on this phone and not yet confirmed by the server.
//
// Logging a set writes it here first (localStorage, so it survives the app being
// closed) and then sends it. With no signal it simply stays, and is sent again
// when the signal returns, from whichever page is open. Sets go one at a time in
// the order they were logged, because the server orders a session by arrival.
//
// Every set carries its own id (cid). A resend with the same cid updates the set
// instead of adding a second one, so "sent, but the answer got lost" is safe.
//
// Kept per user: the next person to sign in on this phone never sends, or sees,
// someone else's sets.
(function () {
  const me = document.currentScript;
  const KEY = 'zenkai_unsent_sets_' + me.dataset.user;
  const SEND_TIMEOUT = 12000;                       // a weak signal can hang for minutes
  const RETRY = [5000, 15000, 30000, 60000];

  let memory = [];          // used only while the phone refuses to store (storage full or blocked)
  let memoryOnly = false;
  let stalled = null;       // why sending stopped: null | 'offline' | 'signed-out'
  let running = null, retryTimer = null, retries = 0;
  const listeners = [];

  function all() {
    if (memoryOnly) return memory.slice();
    try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; }
  }
  function store(items) {
    memory = items;
    try {
      if (items.length) localStorage.setItem(KEY, JSON.stringify(items));
      else localStorage.removeItem(KEY);
      memoryOnly = false;
    } catch { memoryOnly = true; }
  }
  function emit(type, detail) {
    listeners.forEach(fn => { try { fn(type, detail || {}); } catch (e) { console.error(e); } });
  }

  const get = cid => all().find(x => x.cid === cid) || null;
  // Change one set; false when it is no longer here (the server has it).
  function change(cid, fn) {
    const items = all(), it = items.find(x => x.cid === cid);
    if (!it) return false;
    fn(it);
    store(items);
    return true;
  }
  function drop(test) {
    store(all().filter(x => !test(x)));
    if (!all().length) stalled = null;
    emit('change');
  }

  function newId() {     // randomUUID needs https; the Pi may be on plain http
    return 'q' + [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
  }

  // set: {workout_id, name, first_ever, body: {exercise_id, reps, weight_kg, …}}
  function add(set) {
    const item = { ...set, cid: newId(), rev: 0 };
    store([...all(), item]);
    return item;
  }
  // Fix a set that is still here. Bumping rev makes a send already under way go again.
  function edit(cid, fields) {
    return change(cid, it => { Object.assign(it.body, fields); it.rev++; delete it.rejected; });
  }
  // The server may already have it, so the removal is sent too.
  function remove(cid) {
    const ok = change(cid, it => { it.deleted = true; it.rev++; delete it.rejected; });
    if (ok) emit('change');
    return ok;
  }

  async function send(it) {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), SEND_TIMEOUT);
    try {
      const base = `/workouts/${it.workout_id}/sets`;
      const resp = it.deleted
        ? await fetch(`${base}/by-client/${it.cid}`, { method: 'DELETE', signal: stop.signal })
        : await fetch(base, {
            method: 'POST', signal: stop.signal,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ...it.body, client_id: it.cid }),
          });
      if (resp.redirected) return { stop: 'signed-out' };
      if (resp.ok) return { data: it.deleted ? null : await resp.json() };
      if (resp.status >= 500 || resp.status === 408 || resp.status === 429) return { stop: 'offline' };
      const why = await resp.json().then(d => d.detail).catch(() => null);
      return { rejected: typeof why === 'string' ? why : 'The server refused it' };
    } catch {
      return { stop: 'offline' };
    } finally {
      clearTimeout(timer);
    }
  }

  async function run() {
    clearTimeout(retryTimer);
    for (;;) {
      const it = all().find(x => !x.rejected);
      if (!it) break;
      const got = await send(it);
      if (got.stop) {
        stalled = got.stop;
        if (stalled === 'offline') {
          retryTimer = setTimeout(sync, RETRY[Math.min(retries++, RETRY.length - 1)]);
        }
        emit('stalled');
        return;
      }
      stalled = null; retries = 0;
      const now = get(it.cid);
      if (!now || now.rev !== it.rev) continue;     // changed while it was being sent: send that
      if (got.rejected && !it.deleted) {
        change(it.cid, x => { x.rejected = got.rejected; });
        emit('rejected', { item: it });
      } else {
        store(all().filter(x => x.cid !== it.cid));
        if (!it.deleted) emit('saved', { item: it, data: got.data });
      }
    }
    stalled = null;
    emit('idle');
  }
  // Send what is waiting. Resolves when everything is sent or sending has stopped.
  function sync() {
    if (!running) running = run().finally(() => { running = null; });
    return running;
  }

  window.SetQueue = {
    add, edit, remove, sync, get,
    forWorkout: id => all().filter(x => x.workout_id === id),
    dropWorkout: id => drop(x => x.workout_id === id),
    dropRejected: () => drop(x => x.rejected),
    waiting: () => all().filter(x => !x.rejected && !x.deleted),
    rejected: () => all().filter(x => x.rejected),
    stalled: () => stalled,
    on: fn => { listeners.push(fn); },
  };

  // "online" is only a hint (Wi-Fi without the Pi still counts as online), so
  // coming back to the app and the retry timer send too.
  window.addEventListener('online', () => { retries = 0; if (all().length) sync(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && all().length) sync(); });
  document.addEventListener('DOMContentLoaded', () => { if (all().length) sync(); });
})();
