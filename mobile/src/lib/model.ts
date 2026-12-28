// What a session is, and the numbers drawn from it. No storage and no screen here.
// The rules match the server's (app/utils/pr_utils.py), so history that moves between
// a phone and a server reads the same on both.

export interface Exercise {
  name: string; category: string; equipment: string; muscles: string[]; also: string[];
  cue: string; timed: boolean; common: boolean; level: string; steps: string[]; photos: string[];
}
export interface Routine { name: string; exercises: string[] }

// kg: the weight lifted; for a bodyweight exercise, only what was added to it (0 = none).
export interface LoggedSet {
  id: string; exercise: string; kg: number; reps: number; secs: number; warmup: boolean; at: number;
}
export interface Session {
  id: string; name: string;
  day: string;                 // the local date it was started on; stays put when you travel
  startedAt: number; endedAt: number | null;
  plan: string[];              // exercises to do, in order
  sets: LoggedSet[];
}

export type Unit = 'kg' | 'lbs';
const LB = 2.20462;

export const newId = () => crypto.randomUUID();

export function localDay(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

const round = (n: number, places: number) => Math.round(n * 10 ** places) / 10 ** places;
export const toUnit = (kg: number, unit: Unit) => round(unit === 'lbs' ? kg * LB : kg, unit === 'lbs' ? 1 : 2);
// Kept to a gram's fraction, so 185 lbs comes back as 185, not 184.9.
export const fromUnit = (n: number, unit: Unit) => round(unit === 'lbs' ? n / LB : n, 4);

export const isBodyweight = (ex: Exercise) => ex.equipment === 'Bodyweight';
export const epley = (kg: number, reps: number) => kg * (1 + reps / 30);

/** Compares two sets of one exercise as records: above 0 when a beats b. */
export function compareSets(ex: Exercise, a: LoggedSet, b: LoggedSet): number {
  if (ex.timed) return a.kg - b.kg || a.secs - b.secs;
  if (isBodyweight(ex)) return a.kg - b.kg || a.reps - b.reps;
  return a.kg - b.kg;
}

/** Every counted set of an exercise, oldest first (warm-ups aren't training). */
export function workSets(sessions: Session[], name: string): LoggedSet[] {
  return sessions.flatMap(s => s.sets.filter(x => x.exercise === name && !x.warmup)).sort((a, b) => a.at - b.at);
}

export function best(ex: Exercise, sets: LoggedSet[]): LoggedSet | null {
  // On a tie the newest one is shown, as on the server.
  return sets.reduce<LoggedSet | null>((top, s) => (!top || compareSets(ex, s, top) >= 0 ? s : top), null);
}

/** Whether a set beat everything before it. The first set ever is a start, not a record. */
export function isRecord(ex: Exercise, sessions: Session[], set: LoggedSet): boolean {
  if (set.warmup) return false;
  const before = best(ex, workSets(sessions, ex.name).filter(s => s.id !== set.id && s.at < set.at));
  return !!before && compareSets(ex, set, before) > 0;
}

export const volume = (s: Session) =>
  s.sets.reduce((sum, x) => sum + (x.warmup ? 0 : x.kg * x.reps), 0);

export const counted = (s: Session) => s.sets.filter(x => !x.warmup).length;

/** The exercises of a session in the order to show them: the plan, then anything else logged. */
export const exercisesOf = (s: Session) => [...new Set([...s.plan, ...s.sets.map(x => x.exercise)])];

/** The last finished session's sets of an exercise, for "Last time". */
export function lastTime(sessions: Session[], name: string, except: string): { day: string; sets: LoggedSet[] } | null {
  const done = sessions
    .filter(s => s.id !== except && s.endedAt !== null && s.sets.some(x => x.exercise === name && !x.warmup))
    .sort((a, b) => b.startedAt - a.startedAt)[0];
  return done ? { day: done.day, sets: done.sets.filter(x => x.exercise === name && !x.warmup) } : null;
}

/** What to fill in for the next set: this session's last one, else last time's set in the same place. */
export function suggest(sessions: Session[], session: Session, name: string): Pick<LoggedSet, 'kg' | 'reps' | 'secs'> | null {
  const now = session.sets.filter(x => x.exercise === name && !x.warmup);
  if (now.length) return now[now.length - 1]!;
  return lastTime(sessions, name, session.id)?.sets[0] ?? null;
}

export function duration(secs: number): string {
  const m = Math.floor(secs / 60), s = Math.floor(secs % 60);
  const h = Math.floor(m / 60);
  return h ? `${h}:${String(m % 60).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}

export function setText(ex: Exercise, s: Pick<LoggedSet, 'kg' | 'reps' | 'secs'>, unit: Unit): string {
  const amount = ex.timed ? duration(s.secs) : String(s.reps);
  if (isBodyweight(ex)) return `BW${s.kg ? ` +${toUnit(s.kg, unit)} ${unit}` : ''} × ${amount}`;
  if (ex.timed && !s.kg) return amount;
  return `${toUnit(s.kg, unit)} ${unit} × ${amount}`;
}

/** "Today", "Yesterday", or "Sat 31 Oct" (with the year once it isn't this one). */
export function dayText(day: string, now = Date.now()): string {
  if (day === localDay(now)) return 'Today';
  const y = new Date(now); y.setDate(y.getDate() - 1);
  if (day === localDay(y.getTime())) return 'Yesterday';
  const d = new Date(`${day}T12:00:00`);
  const text = `${d.toLocaleDateString('en', { weekday: 'short' })} ${d.getDate()} ${d.toLocaleDateString('en', { month: 'short' })}`;
  return d.getFullYear() === new Date(now).getFullYear() ? text : `${text} ${d.getFullYear()}`;
}

export function parseNumber(text: string): number | null {
  const t = text.trim().replace(',', '.');          // a European keypad types 77,5
  if (t === '') return null;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : null;
}
