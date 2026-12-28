// What every screen shares: the records, the exercise library, drawing, and going places.
import { html, nothing, render, type TemplateResult } from 'lit-html';
import type { Exercise, Routine, Session, Unit } from '../lib/model';
import type { Records } from '../lib/records';
import type { Sync } from '../lib/server';

export type View = TemplateResult | typeof nothing;
type Screen = (arg: string) => View;

export const app = {
  records: null as unknown as Records,
  sync: null as unknown as Sync,
  library: [] as Exercise[],
  routines: [] as Routine[],
};

export const sessions = () => app.records.all<Session>('session').sort((a, b) => b.startedAt - a.startedAt);
export const openSession = () => sessions().find(s => s.endedAt === null) ?? null;
export const unit = () => app.records.get<Unit>('setting', 'unit') ?? 'kg';
export const exercises = () => [...app.library, ...app.records.all<Exercise>('exercise')];

let index = new Map<string, Exercise>();
export function exercise(name: string): Exercise {
  if (!index.has(name)) index = new Map(exercises().map(e => [e.name, e]));
  // A session can name an exercise that was since deleted; its sets still show.
  return index.get(name) ?? { name, category: '', equipment: '', muscles: [], also: [], cue: '', timed: false,
                              common: false, level: '', steps: [], photos: [] };
}

// ── Drawing ──────────────────────────────────────────────────────────
const screens: Record<string, Screen> = {};
export const screen = (name: string, draw: Screen) => { screens[name] = draw; };

const TABS = [['home', 'Home'], ['sessions', 'Sessions'], ['exercises', 'Exercises'], ['settings', 'Settings']] as const;
const OWNER: Record<string, string> = { session: 'home', past: 'sessions', exercise: 'exercises', server: 'settings' };

const where = () => {
  const [name = '', ...rest] = location.hash.slice(2).split('/');
  return { name: screens[name] ? name : 'home', arg: decodeURIComponent(rest.join('/')) };
};

export function draw(): void {
  const chosen = !!app.records.get('setting', 'storage');
  const { name, arg } = where();
  const tab = OWNER[name] ?? name;
  render(html`
    <main>${chosen || name === 'server' ? screens[name]!(arg) : screens.welcome!('')}</main>
    ${chosen ? html`<nav aria-label="Main">${TABS.map(([id, label]) => html`
      <a href="#/${id}" aria-current=${tab === id ? 'page' : nothing}>${label}</a>`)}</nav>` : nothing}
    ${sheet ? html`<div class="shade" @click=${closeSheet}></div>
      <section class="sheet" role="dialog" aria-modal="true" aria-label=${sheet.label} tabindex="-1">${sheet.body()}</section>` : nothing}
    <div class="toast" role="status" ?hidden=${!message}>${message}</div>`, document.getElementById('app')!);
}

export function go(path: string): void {
  if (location.hash === `#/${path}`) draw(); else location.hash = `/${path}`;
}
window.addEventListener('hashchange', () => { sheet = null; draw(); window.scrollTo(0, 0); });

// ── Sheets, questions and messages ───────────────────────────────────
let sheet: { label: string; body: () => View } | null = null;
let from: HTMLElement | null = null;
export function openSheet(label: string, body: () => View): void {
  from ??= document.activeElement as HTMLElement | null;
  sheet = { label, body };
  draw();
  document.querySelector<HTMLElement>('.sheet')?.focus();
}
export function closeSheet(): void {
  sheet = null;
  draw();
  from?.focus();
  from = null;
}
export const sheetOpen = () => sheet !== null;
document.addEventListener('keydown', e => {
  if (!sheet) return;
  if (e.key === 'Escape') closeSheet();
  if (e.key !== 'Tab') return;
  const inside = [...document.querySelectorAll<HTMLElement>('.sheet button, .sheet input, .sheet a')];
  const edge = e.shiftKey ? inside[0] : inside.at(-1);
  if (document.activeElement === edge || !document.activeElement?.closest('.sheet')) {
    e.preventDefault();
    (e.shiftKey ? inside.at(-1) : inside[0])?.focus();
  }
});

export function ask(question: string, yes: string, action: () => void, danger = true): void {
  openSheet(question, () => html`<h2>${question}</h2>
    <div class="pair"><button @click=${closeSheet}>Cancel</button>
    <button class=${danger ? 'danger' : 'primary'} @click=${() => { closeSheet(); action(); }}>${yes}</button></div>`);
}

let message = '';
let timer = 0;
export function say(text: string): void {
  message = text;
  draw();
  clearTimeout(timer);
  timer = window.setTimeout(() => { message = ''; draw(); }, 5000);
}

/** Save, and say so plainly if the phone couldn't. The screen already shows the change. */
export function save(done: Promise<unknown>): void {
  draw();
  done.catch(e => { console.error(e); say('Couldn’t save that to this phone. Check that it has free space, then try again.'); });
}
