import { describe, expect, it } from 'vitest';
import {
  dayText, exercisesOf, fromUnit, isRecord, lastTime, localDay, parseNumber, setText, suggest, toUnit, volume,
  type Exercise, type LoggedSet, type Session,
} from '../src/lib/model';

const ex = (name: string, over: Partial<Exercise> = {}): Exercise => ({
  name, category: '', equipment: 'Barbell', muscles: [], also: [], cue: '', timed: false, common: true, level: '', steps: [], photos: [], ...over });
let clock = 0;
const set = (exercise: string, kg: number, reps: number, over: Partial<LoggedSet> = {}): LoggedSet =>
  ({ id: `s${++clock}`, exercise, kg, reps, secs: 0, warmup: false, at: clock, ...over });
const session = (id: string, sets: LoggedSet[], over: Partial<Session> = {}): Session =>
  ({ id, name: id, day: '2026-12-01', startedAt: sets[0]?.at ?? ++clock, endedAt: 1, plan: [], sets, ...over });

const bench = ex('Bench Press'), pullup = ex('Pull-up', { equipment: 'Bodyweight' }), plank = ex('Plank', { equipment: 'Bodyweight', timed: true });

describe('units', () => {
  it('gives back the pounds that were typed', () => {
    for (let lb = 2.5; lb <= 700; lb += 2.5) expect(toUnit(fromUnit(lb, 'lbs'), 'lbs')).toBe(lb);
  });
  it('reads a comma and refuses words and minus signs', () => {
    expect(parseNumber('77,5')).toBe(77.5);
    expect(['', 'abc', '-5', '1e999'].map(parseNumber)).toEqual([null, null, null, null]);
  });
});

describe('records', () => {
  it('needs something to beat, and a heavier weight', () => {
    const a = set('Bench Press', 80, 5), b = set('Bench Press', 80, 8), c = set('Bench Press', 82.5, 1);
    const all = [session('1', [a, b, c])];
    expect([a, b, c].map(s => isRecord(bench, all, s))).toEqual([false, false, true]);
  });
  it('ignores warm-ups on both sides', () => {
    const w = set('Bench Press', 200, 1, { warmup: true }), a = set('Bench Press', 80, 5), b = set('Bench Press', 85, 5);
    const all = [session('1', [w, a, b])];
    expect([w, a, b].map(s => isRecord(bench, all, s))).toEqual([false, false, true]);
  });
  it('ranks bodyweight sets by added weight, then reps or time', () => {
    const a = set('Pull-up', 0, 10), b = set('Pull-up', 0, 11), c = set('Pull-up', 5, 3);
    expect([b, c].map(s => isRecord(pullup, [session('1', [a, b, c])], s))).toEqual([true, true]);
    const p = set('Plank', 0, 0, { secs: 60 }), q = set('Plank', 0, 0, { secs: 61 });
    expect(isRecord(plank, [session('1', [p, q])], q)).toBe(true);
  });
});

describe('a session', () => {
  it('leaves warm-ups out of the volume', () => {
    expect(volume(session('1', [set('Bench Press', 60, 5, { warmup: true }), set('Bench Press', 80, 5)]))).toBe(400);
  });
  it('lists planned exercises first and each once', () => {
    expect(exercisesOf(session('1', [set('B', 1, 1), set('C', 1, 1)], { plan: ['A', 'B'] }))).toEqual(['A', 'B', 'C']);
  });
  it('suggests this session’s last set, then last time’s, never an open session’s', () => {
    const old = session('old', [set('Bench Press', 70, 5)]), last = session('last', [set('Bench Press', 80, 5), set('Bench Press', 80, 4)]);
    const now = session('now', [], { endedAt: null });
    expect(lastTime([now, old, last], 'Bench Press', 'now')?.sets.length).toBe(2);
    expect(suggest([now, old, last], now, 'Bench Press')).toMatchObject({ kg: 80, reps: 5 });
    now.sets.push(set('Bench Press', 82.5, 3));
    expect(suggest([now, old, last], now, 'Bench Press')).toMatchObject({ kg: 82.5, reps: 3 });
    expect(suggest([now], now, 'Squat')).toBeNull();
  });
});

describe('text', () => {
  it('reads like the website', () => {
    expect(setText(bench, set('Bench Press', 77.5, 5), 'kg')).toBe('77.5 kg × 5');
    expect(setText(pullup, set('Pull-up', 0, 12), 'kg')).toBe('BW × 12');
    expect(setText(pullup, set('Pull-up', 10, 5), 'kg')).toBe('BW +10 kg × 5');
    expect(setText(plank, set('Plank', 0, 0, { secs: 90 }), 'kg')).toBe('BW × 1:30');
  });
  it('names days', () => {
    const now = new Date(2026, 11, 28, 0, 30).getTime();
    expect(localDay(now)).toBe('2026-12-28');
    expect(['2026-12-28', '2026-12-27', '2026-10-31', '2025-12-28'].map(d => dayText(d, now)))
      .toEqual(['Today', 'Yesterday', 'Sat 31 Oct', 'Sun 28 Dec 2025']);
  });
});
