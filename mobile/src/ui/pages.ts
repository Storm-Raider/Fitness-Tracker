// Everything that isn't the session or the exercise library.
import { html, nothing } from 'lit-html';
import { counted, dayText, duration, exercisesOf, localDay, toUnit, volume, type Session, type Unit } from '../lib/model';
import { fromBackup, toBackup } from '../lib/records';
import { saveFile } from '../lib/files';
import * as rest from '../lib/rest';
import { app, ask, draw, go, openSession, say, save, screen, sessions, unit } from './app';
import { serverSettings } from './server';
import { setRows, start } from './session';

screen('welcome', () => html`<h1>Zenkai</h1>
  <p>Where should your training be saved?</p>
  <button class="choice" @click=${() => { location.hash = '/home'; save(app.records.put('setting', 'storage', 'phone')); }}>
    <b>On this phone</b>
    <span>No account, and it works without signal. If you lose the phone, you lose your training unless you saved a backup.</span></button>
  <button class="choice" @click=${() => go('server')}><b>On Zenkai’s server</b>
    <span>Also saved on this phone, so it works without signal. A new phone gets it back. You need an invite, and to agree to it being kept there.</span></button>
  <button class="choice" disabled><b>In your own cloud</b>
    <span>iCloud or Google Drive. Not in this version yet. You can switch to it later and keep your training.</span></button>`);

const line = (s: Session) => html`<a class="row" href="#/past/${s.id}"><span>${s.name}
  <small class="num">${dayText(s.day)} · ${counted(s)} ${counted(s) === 1 ? 'set' : 'sets'} · ${exercisesOf(s).join(', ')}</small></span></a>`;

screen('home', () => {
  const now = openSession(), done = sessions().filter(s => s.endedAt !== null);
  const monday = new Date(); monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  const days = [...Array(7).keys()].map(i => { const d = new Date(monday); d.setDate(d.getDate() + i); return localDay(d.getTime()); });
  const trained = new Set(done.map(s => s.day)), today = localDay(Date.now());
  return html`<p class="meta">${new Date().toLocaleDateString('en', { weekday: 'long', day: 'numeric', month: 'long' })}</p>
    <h1>${now ? 'You’re in a session' : done.length ? 'Ready to train' : 'Log your first session'}</h1>
    ${app.sync.link?.signedOut ? html`<p>You’re signed out of the server, so new sessions stay on this phone. <a href="#/server">Sign in again</a></p>` : nothing}
    ${now ? html`<a class="button primary wide" href="#/session">Resume session</a>`
      : html`<button class="primary wide" @click=${() => start('Session', [])}>Start session</button>`}
    <h2>This week</h2>
    <div class="week">${days.map((d, i) => html`<div class=${`${trained.has(d) ? 'done' : ''} ${d === today ? 'today' : ''}`}>
      <span aria-hidden="true">${'MTWTFSS'[i]}</span><i role="img" aria-label=${`${dayText(d)}${trained.has(d) ? ', trained' : ''}`}></i></div>`)}</div>
    ${now ? nothing : html`<h2>Start from a routine</h2><div class="box list">${app.routines.map(r => html`
      <button class="row" @click=${() => start(r.name, r.exercises)}><span>${r.name}<small>${r.exercises.join(', ')}</small></span></button>`)}</div>`}
    ${done.length ? html`<h2>Last sessions</h2><div class="box list">${done.slice(0, 3).map(line)}</div>` : nothing}`;
});

screen('sessions', () => {
  const done = sessions().filter(s => s.endedAt !== null);
  return html`<h1>Sessions</h1>${done.length ? html`<div class="box list">${done.map(line)}</div>`
    : html`<p>Finished sessions show up here.</p>`}`;
});

screen('past', id => {
  const s = app.records.get<Session>('session', id);
  if (!s) return html`<h1>Session not found</h1><p><a href="#/sessions">All sessions</a></p>`;
  return html`<p><a href="#/sessions">‹ Sessions</a></p><h1>${s.name}</h1>
    <p class="meta num">${dayText(s.day)}${s.endedAt ? ` · ${duration((s.endedAt - s.startedAt) / 1000)}` : ''}
      · ${counted(s)} ${counted(s) === 1 ? 'set' : 'sets'} · ${Math.round(toUnit(volume(s), unit())).toLocaleString('en')} ${unit()}</p>
    ${exercisesOf(s).map(n => html`<h2>${n}</h2><div class="box list">${setRows(s, n)}</div>`)}
    <div class="pair end">${openSession() ? nothing : html`<button @click=${() => start(s.name, exercisesOf(s))}>Repeat this session</button>`}
      <button class="danger" @click=${() => ask('Delete this session? It can’t be undone.', 'Delete', () => {
        save(app.records.remove('session', s.id)); go('sessions');
      })}>Delete session</button></div>`;
});

async function backup(): Promise<void> {
  try {
    await saveFile(`zenkai-${localDay(Date.now())}.json`, toBackup(app.records.everything()));
  } catch (e) {
    // Closing the share sheet arrives here too, and isn't a failure.
    if (!/cancel/i.test(String(e))) { console.error(e); say('Couldn’t save the backup. Try again.'); }
  }
}

async function restore(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement, file = input.files?.[0];
  input.value = '';
  if (!file) return;
  let recs;
  try { recs = fromBackup(await file.text()); } catch (err) { return say((err as Error).message); }
  // An open session here and another in the file would leave two open.
  if (openSession() && recs.some(r => r.kind === 'session' && !r.deleted && (r.data as Session).endedAt === null)) {
    return say('Finish your open session first, then bring in the backup.');
  }
  try {
    const n = await app.records.restore(recs);
    await app.sync.resend();
    app.sync.soon(0);
    say(n ? 'Backup added. What was already here stays, and the newer version of each session is kept.' : 'Everything in that backup is already here.');
  } catch (err) { console.error(err); say('Couldn’t save that to this phone. Check that it has free space, then try again.'); }
}

screen('settings', () => {
  const u = unit(), link = app.sync.link;
  return html`<h1>Settings</h1>
    <h2>Weight</h2>
    <div class="seg" role="group" aria-label="Weight unit">${(['kg', 'lbs'] as Unit[]).map(x => html`
      <button aria-pressed=${x === u} @click=${() => save(app.records.put('setting', 'unit', x))}>${x}</button>`)}</div>
    <h2>Your training</h2>
    ${link ? serverSettings(link) : html`<p>Saved on this phone. Zenkai doesn’t send it anywhere. Your phone’s own backup may include it, if you have that on.</p>`}
    <div class="stack">${link ? nothing : html`<a class="button" href="#/server">Keep it on Zenkai’s server too</a>`}
      <button @click=${backup}>Save a backup file</button>
      <label class="button">Bring in a backup file<input type="file" class="hidden-file" accept=".json,application/json" @change=${restore}></label>
      <button class="danger" @click=${() => ask(link
        ? 'Delete all your training from this phone and sign out? What is on the server stays there.'
        : 'Delete all your training from this phone? Without a backup file, it’s gone for good.', 'Delete everything', () => {
        rest.stop();
        app.sync.stop().then(() => app.records.wipe()).then(() => { location.hash = '/home'; draw(); }, err => { console.error(err); say('Couldn’t delete it. Try again.'); });
      })}>Delete everything</button></div>
    <p class="meta end">Exercise photos and steps: free-exercise-db (public domain). Some illustrations by RepDB (repdb.co).</p>`;
});
