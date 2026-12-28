// The session you are in: pick an exercise, log sets, rest, finish.
import { html, nothing } from 'lit-html';
import { live } from 'lit-html/directives/live.js';
import {
  counted, dayText, duration, exercisesOf, fromUnit, isBodyweight, isRecord, lastTime, localDay, newId, parseNumber,
  setText, suggest, toUnit, volume, type LoggedSet, type Session,
} from '../lib/model';
import * as rest from '../lib/rest';
import { app, ask, closeSheet, draw, exercise, go, openSession, openSheet, say, save, screen, sessions, unit } from './app';
import { picker } from './exercises';

const REST = 120, REST_WARMUP = 60;

let current = '';                 // the exercise on screen
let warmup = false;
let typed: { weight: string; amount: string } | null = null;     // null: show the suggestion

const store = (s: Session) => save(app.records.put('session', s.id, s));

export function start(name: string, plan: string[]): void {
  const now = Date.now();
  const s: Session = { id: newId(), name, day: localDay(now), startedAt: now, endedAt: null, plan: [...plan], sets: [] };
  current = plan[0] ?? ''; warmup = false; typed = null;
  store(s);
  go('session');
}

function pick(name: string): void { current = name; typed = null; warmup = false; draw(); }

function addExercise(s: Session): void {
  openSheet('Add an exercise', () => picker(name => {
    if (!exercisesOf(s).includes(name)) { s.plan.push(name); store(s); }
    closeSheet();
    pick(name);
  }));
}

function fields(s: Session): { weight: string; amount: string } {
  if (typed) return typed;
  const ex = exercise(current), last = suggest(sessions(), s, current);
  if (!last) return { weight: '', amount: '' };
  return { weight: last.kg ? String(toUnit(last.kg, unit())) : '', amount: String(ex.timed ? last.secs : last.reps) };
}

function log(s: Session, e: Event): void {
  e.preventDefault();
  const ex = exercise(current), f = fields(s);
  const optional = ex.timed || isBodyweight(ex);
  const weight = f.weight.trim() === '' && optional ? 0 : parseNumber(f.weight);
  const amount = parseNumber(f.amount);
  if (weight === null) return say('Enter the weight as a number.');
  if (!amount || !Number.isInteger(amount)) return say(ex.timed ? 'Enter how many seconds.' : 'Enter how many reps.');
  const set: LoggedSet = {
    id: newId(), exercise: current, kg: fromUnit(weight, unit()), reps: ex.timed ? 0 : amount,
    secs: ex.timed ? amount : 0, warmup, at: Date.now(),
  };
  s.sets.push(set);
  if (!s.plan.includes(current)) s.plan.push(current);
  typed = null;
  rest.start(warmup ? REST_WARMUP : REST, `Next: ${current}`);
  store(s);
  if (isRecord(ex, sessions(), set)) say(`New record: ${setText(ex, set, unit())}`);
}

export function editSet(s: Session, set: LoggedSet): void {
  const ex = exercise(set.exercise);
  let weight = set.kg ? String(toUnit(set.kg, unit())) : '', amount = String(ex.timed ? set.secs : set.reps), warm = set.warmup;
  openSheet('Change set', () => html`<h2>${ex.name}</h2>
    <form @submit=${(e: Event) => {
      e.preventDefault();
      const kg = weight.trim() === '' && (ex.timed || isBodyweight(ex)) ? 0 : parseNumber(weight), n = parseNumber(amount);
      if (kg === null || !n || !Number.isInteger(n)) return say('Enter the numbers first.');
      Object.assign(set, { kg: fromUnit(kg, unit()), [ex.timed ? 'secs' : 'reps']: n, warmup: warm });
      closeSheet(); store(s);
    }}>
      <div class="pair">
        ${field(isBodyweight(ex) ? `Added ${unit()}` : unit(), weight, 'decimal', v => { weight = v; })}
        ${field(ex.timed ? 'Seconds' : 'Reps', amount, 'numeric', v => { amount = v; })}
      </div>
      <button type="button" class="toggle" aria-pressed=${warm} @click=${() => { warm = !warm; draw(); }}>Warm-up</button>
      <div class="pair"><button type="button" class="danger" @click=${() => {
        s.sets = s.sets.filter(x => x.id !== set.id); closeSheet(); store(s);
      }}>Delete set</button><button class="primary">Save</button></div>
    </form>`);
}

const field = (label: string, value: string, mode: 'decimal' | 'numeric', on: (v: string) => void) => html`
  <label>${label}<input .value=${live(value)} inputmode=${mode} autocomplete="off"
    @focus=${(e: Event) => (e.target as HTMLInputElement).select()}
    @input=${(e: Event) => on((e.target as HTMLInputElement).value)}></label>`;

export function setRows(s: Session, name: string) {
  const ex = exercise(name), all = sessions();
  let n = 0;
  return s.sets.filter(x => x.exercise === name).map(x => html`
    <button class="row set" @click=${() => editSet(s, x)}>
      <span class="n">${x.warmup ? 'W' : ++n}</span>
      <span class="num">${setText(ex, x, unit())}</span>
      ${isRecord(ex, all, x) ? html`<mark>Record</mark>` : nothing}
      <span class="hint">Change</span>
    </button>`);
}

function finish(s: Session): void {
  if (!s.sets.length) {
    ask('Nothing is logged yet. Discard this session?', 'Discard', () => {
      rest.stop(); save(app.records.remove('session', s.id)); go('home');
    });
    return;
  }
  ask(`Finish with ${s.sets.length} ${s.sets.length === 1 ? 'set' : 'sets'}?`, 'Finish', () => {
    rest.stop();
    s.endedAt = Date.now();
    s.plan = s.plan.filter(p => s.sets.some(x => x.exercise === p));
    store(s);
    go(`past/${s.id}`);
  }, false);
}

screen('session', () => {
  const s = openSession();
  if (!s) return html`<h1>No open session</h1><p><a class="button primary" href="#/home">Go to Home</a></p>`;
  const names = exercisesOf(s);
  if (!names.includes(current)) current = names[0] ?? '';
  const f = current ? fields(s) : { weight: '', amount: '' };
  const change = (part: Partial<typeof f>) => { typed = { ...f, ...typed, ...part }; };
  const ex = current ? exercise(current) : null;
  const last = ex && lastTime(sessions(), ex.name, s.id);
  return html`
    <header class="top"><div><h1 class="small">${s.name}</h1>
      <p class="meta num"><i class="dot"></i> <span id="elapsed">${duration((Date.now() - s.startedAt) / 1000)}</span>
        · ${counted(s)} ${counted(s) === 1 ? 'set' : 'sets'} · ${Math.round(toUnit(volume(s), unit())).toLocaleString('en')} ${unit()}</p></div>
      <button @click=${() => finish(s)}>Finish</button></header>
    <div class="strip">${names.map(n => html`<button class="chip" aria-pressed=${n === current} @click=${() => pick(n)}>
      ${s.sets.some(x => x.exercise === n && !x.warmup) ? '✓ ' : ''}${n}</button>`)}
      <button class="chip dashed" @click=${() => addExercise(s)}>+ Add</button></div>
    ${ex ? html`<section class="box">
      <h2 class="big">${ex.name}</h2>
      <p class="meta">${ex.muscles.join(', ')}</p>
      <p class="last">${last ? html`Last time, ${dayText(last.day)}: <span class="num">${last.sets.map(x => setText(ex, x, unit())).join(', ')}</span>`
        : 'First time logging this one.'}</p>
      ${setRows(s, ex.name)}
      <form class="now" @submit=${(e: Event) => log(s, e)}>
        ${field(isBodyweight(ex) ? `Added ${unit()}` : unit(), f.weight, 'decimal', v => change({ weight: v }))}
        ${field(ex.timed ? 'Seconds' : 'Reps', f.amount, 'numeric', v => change({ amount: v }))}
        <button class="primary" aria-label="Log set">Log</button>
      </form>
      <button class="toggle" aria-pressed=${warmup} @click=${() => { warmup = !warmup; draw(); }}>Warm-up</button>
    </section>` : html`<p>Add your first exercise to start logging.</p>
      <button class="primary wide" @click=${() => addExercise(s)}>Add an exercise</button>`}
    ${restBar()}`;
});

function restBar() {
  const r = rest.current();
  if (!r) return nothing;
  const left = Math.ceil((r.endsAt - Date.now()) / 1000), next = `Next: ${current}`;
  return html`<aside class="rest" aria-label="Rest">
    <b class="num">${duration(left)}</b>
    <button @click=${() => { rest.adjust(-30, next); draw(); }}>−30</button>
    <button @click=${() => { rest.adjust(30, next); draw(); }}>+30</button>
    <button @click=${() => { rest.stop(); draw(); }}>Skip</button>
    <i style="width:${Math.min(100, (left / r.total) * 100)}%"></i></aside>`;
}

// Once a second while a session is on screen. Typing is safe: fields hold their own text.
setInterval(() => { if (location.hash === '#/session' && !document.hidden) draw(); }, 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden && location.hash === '#/session') draw(); });
