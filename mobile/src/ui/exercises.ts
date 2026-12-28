import { html, nothing } from 'lit-html';
import { best, dayText, epley, isBodyweight, setText, toUnit, workSets, type Exercise } from '../lib/model';
import { app, closeSheet, draw, exercise, exercises, go, openSheet, say, save, screen, sessions, unit } from './app';

let search = '';
const LIMIT = 40;

function found(): Exercise[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const used = new Map<string, number>();
  for (const s of sessions()) for (const x of s.sets) used.set(x.exercise, (used.get(x.exercise) ?? 0) + 1);
  const typed = search.trim().toLowerCase();
  const starts = (e: Exercise) => Number(!!typed && e.name.toLowerCase().startsWith(typed));
  return exercises()
    .filter(e => {
      const text = `${e.name} ${e.muscles.join(' ')} ${e.equipment}`.toLowerCase();
      return words.length ? words.every(w => text.includes(w)) : e.common || used.has(e.name);
    })
    .sort((a, b) => starts(b) - starts(a) || (used.get(b.name) ?? 0) - (used.get(a.name) ?? 0) || Number(b.common) - Number(a.common) || a.name.localeCompare(b.name));
}

function list(onPick: (name: string) => void) {
  const all = found();
  return html`<label>Search<input type="search" .value=${search} placeholder="Name, muscle or equipment" autocomplete="off"
      @input=${(e: Event) => { search = (e.target as HTMLInputElement).value; draw(); }}></label>
    <div class="box list">${all.slice(0, LIMIT).map(e => html`<button class="row" @click=${() => onPick(e.name)}>
      <span>${e.name}<small>${[e.muscles.join(', '), e.equipment].filter(Boolean).join(' · ')}</small></span></button>`)}
      ${all.length ? nothing : html`<p class="row">Nothing matches “${search}”.</p>`}</div>
    ${all.length > LIMIT ? html`<p class="meta">${all.length - LIMIT} more. Search to find them.</p>` : nothing}
    <button class="wide" @click=${() => create(onPick)}>Add your own exercise</button>`;
}

export function picker(onPick: (name: string) => void) {
  return html`<div class="top"><h2>Add an exercise</h2><button @click=${closeSheet}>Close</button></div>
    ${list(name => { search = ''; onPick(name); })}`;
}

function create(onPick: (name: string) => void): void {
  let name = search.trim(), muscle = '', equipment = 'Barbell', timed = false;
  const EQUIPMENT = ['Barbell', 'Dumbbell', 'Machine', 'Cable', 'Kettlebell', 'Bodyweight', 'Other'];
  openSheet('Your own exercise', () => html`<h2>Your own exercise</h2>
    <form @submit=${(e: Event) => {
      e.preventDefault();
      name = name.trim();
      if (!name) return say('Give it a name.');
      if (exercises().some(x => x.name.toLowerCase() === name.toLowerCase())) return say('There is already one with that name.');
      const ex: Exercise = { name, category: '', equipment, muscles: muscle.trim() ? [muscle.trim()] : [], also: [], cue: '',
                             timed, common: true, level: '', steps: [], photos: [] };
      save(app.records.put('exercise', name, ex));
      search = '';
      closeSheet();
      onPick(name);
    }}>
      <label>Name<input .value=${name} maxlength="80" autocomplete="off" @input=${(e: Event) => { name = (e.target as HTMLInputElement).value; }}></label>
      <label>Muscle (optional)<input .value=${muscle} maxlength="40" autocomplete="off" @input=${(e: Event) => { muscle = (e.target as HTMLInputElement).value; }}></label>
      <div class="strip wrap" role="group" aria-label="Equipment">${EQUIPMENT.map(q => html`<button type="button" class="chip"
        aria-pressed=${q === equipment} @click=${() => { equipment = q; draw(); }}>${q}</button>`)}</div>
      <button type="button" class="toggle" aria-pressed=${timed} @click=${() => { timed = !timed; draw(); }}>Timed hold</button>
      <div class="pair"><button type="button" @click=${closeSheet}>Cancel</button><button class="primary">Add</button></div>
    </form>`);
}

screen('exercises', () => html`<h1>Exercises</h1>${list(name => go(`exercise/${encodeURIComponent(name)}`))}`);

screen('exercise', name => {
  const ex = exercise(name), sets = workSets(sessions(), name), top = best(ex, sets), u = unit();
  const strongest = !ex.timed && !isBodyweight(ex) && sets.length ? Math.max(...sets.map(s => epley(s.kg, s.reps))) : 0;
  const past = sessions().filter(s => s.sets.some(x => x.exercise === name && !x.warmup)).slice(0, 10);
  return html`<p><a href="#/exercises">‹ Exercises</a></p><h1>${ex.name}</h1>
    <p class="meta">${[ex.muscles.join(', '), ex.equipment, ex.level].filter(Boolean).join(' · ')}</p>
    ${top ? html`<section class="box facts"><div><small>Record</small><b class="num">${setText(ex, top, u)}</b></div>
      ${strongest ? html`<div><small>Estimated 1 rep max</small><b class="num">${Math.round(toUnit(strongest, u))} ${u}</b></div>` : nothing}</section>` : nothing}
    ${past.length ? html`<h2>History</h2><div class="box list">${past.map(s => html`<a class="row" href="#/past/${s.id}">
      <span>${dayText(s.day)}<small class="num">${s.sets.filter(x => x.exercise === name && !x.warmup).map(x => setText(ex, x, u)).join(', ')}</small></span></a>`)}</div>` : nothing}
    ${ex.steps.length || ex.cue ? html`<h2>How to do it</h2>
      ${ex.photos.length ? html`<div class="pair photos">${ex.photos.slice(0, 2).map((p, i) => html`<figure><img src=${p} alt="" loading="lazy">
        <figcaption>${i ? 'Finish' : 'Start'}</figcaption></figure>`)}</div>` : nothing}
      ${ex.cue ? html`<p>${ex.cue}</p>` : nothing}
      <ol>${ex.steps.map(t => html`<li>${t}</li>`)}</ol>
      ${ex.photos.some(p => p.includes('/repdb/')) ? html`<p class="meta">Exercise data by RepDB (repdb.co)</p>` : nothing}` : nothing}`;
});
