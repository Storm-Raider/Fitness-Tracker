import { DatabaseSync } from 'node:sqlite';
import { describe, expect, it } from 'vitest';
import { sqlBackend, type Sql } from '../src/lib/backends';
import { fromBackup, keyOf, merge, Records, toBackup, type Backend, type Rec } from '../src/lib/records';

// The app's SQL against a real SQLite.
function sqlite(db = new DatabaseSync(':memory:')): Sql {
  return {
    exec: async s => { db.exec(s); },
    query: async s => db.prepare(s).all() as Record<string, unknown>[],
    runAll: async all => {
      db.exec('BEGIN');
      try { for (const x of all) db.prepare(x.statement).run(...(x.values as string[])); db.exec('COMMIT'); }
      catch (e) { db.exec('ROLLBACK'); throw e; }
    },
  };
}
const session = (id: string, over = {}) => ({ id, name: 'Push', day: '2026-12-01', startedAt: 1, endedAt: 2, plan: ['Bench Press'],
  sets: [{ id: 'a', exercise: 'Bench Press', kg: 80, reps: 5, secs: 0, warmup: false, at: 1 }], ...over });
const rec = (id: string, updatedAt: number, over: Partial<Rec> = {}): Rec =>
  ({ kind: 'session', id, updatedAt, deleted: false, data: session(id), ...over });
const mapOf = (...r: Rec[]) => new Map(r.map(x => [keyOf(x), x]));

describe('storage', () => {
  it('is all there after the app is closed and opened', async () => {
    const sql = sqlite();
    const a = await Records.open(await sqlBackend(sql));
    await a.put('session', '1', session('1', { name: 'It’s "leg" day 🦵' }));
    await a.put('session', '2', session('2'));
    await a.put('setting', 'unit', 'lbs');
    await a.remove('session', '2');
    const b = await Records.open(await sqlBackend(sql));
    expect(b.all('session')).toEqual([session('1', { name: 'It’s "leg" day 🦵' })]);
    expect(b.get('setting', 'unit')).toBe('lbs');
    expect(b.everything().find(r => r.id === '2')?.deleted).toBe(true);      // remembered, for the other phone
  });
  it('saves a copy, so later changes on screen don’t leak in', async () => {
    const r = await Records.open(await sqlBackend(sqlite())), s = session('1');
    await r.put('session', '1', s);
    s.name = 'changed';
    expect(r.get<typeof s>('session', '1')!.name).toBe('Push');
  });
  it('reports a failed save and still saves the next one', async () => {
    const saved: string[] = [];
    let full = true;
    const backend: Backend = { load: async () => [], clear: async () => {}, put: async recs => { if (full) throw new Error('disk full'); saved.push(...recs.map(r => r.id)); } };
    const r = await Records.open(backend);
    await expect(r.put('session', '1', session('1'))).rejects.toThrow('disk full');
    full = false;
    await r.put('session', '1', session('1'));
    expect(saved).toEqual(['1']);
  });
  it('stamps a change later than the last one, even if the clock went back', async () => {
    const r = await Records.open(await sqlBackend(sqlite()));
    await r.mergeIn([rec('1', Date.now() + 1e9)]);
    await r.put('session', '1', session('1', { name: 'new' }));
    expect(r.everything()[0]!.updatedAt).toBeGreaterThan(Date.now() + 1e9 - 1);
  });
});

describe('merging', () => {
  it('takes what is new or newer', () => {
    expect(merge(mapOf(rec('1', 5), rec('2', 5)), [rec('1', 4), rec('2', 6), rec('3', 1)]).map(r => r.id)).toEqual(['2', '3']);
  });
  it('ends the same whichever side goes first', () => {
    const live = rec('1', 5), gone = rec('1', 5, { deleted: true, data: null });
    expect(merge(mapOf(live), [gone])).toEqual([gone]);
    expect(merge(mapOf(gone), [live])).toEqual([]);
  });
});

describe('backup files', () => {
  it('bring everything back on another phone, but not its settings', async () => {
    const a = await Records.open(await sqlBackend(sqlite())), b = await Records.open(await sqlBackend(sqlite()));
    await a.put('session', '1', session('1'));
    await a.put('setting', 'unit', 'lbs');
    expect(await b.restore(fromBackup(toBackup(a.everything())))).toBe(1);
    expect(b.all('session')).toEqual([session('1')]);
    expect(b.get('setting', 'unit')).toBeNull();
    expect(await b.restore(fromBackup(toBackup(a.everything())))).toBe(0);
  });
  it('bring back a session deleted since', async () => {
    const r = await Records.open(await sqlBackend(sqlite()));
    await r.put('session', '1', session('1'));
    const file = toBackup(r.everything());
    await r.remove('session', '1');
    expect(await r.restore(fromBackup(file))).toBe(1);
    expect(r.all('session').length).toBe(1);
  });
  it('are refused whole when anything in them is wrong', () => {
    const file = (records: unknown[], over = {}) => JSON.stringify({ format: 'zenkai-backup', version: 1, records, ...over });
    for (const bad of ['', '{}', '[]', 'null', '{"format":"zenkai-backup"}']) expect(() => fromBackup(bad)).toThrow(/isn’t a Zenkai backup/);
    expect(() => fromBackup(file([], { version: 2 }))).toThrow(/newer/);
    for (const bad of [rec('1', 1, { data: null }), rec('1', 1, { data: session('2') }), { ...rec('1', 1), kind: 'x' },
      rec('1', 1, { data: session('1', { sets: [{ id: 'a', exercise: 'x', kg: '80' }] }) })]) {
      expect(() => fromBackup(file([rec('0', 1), bad]))).toThrow(/damaged/);
    }
  });
});
