// How things are stored: as records with a time stamp, not as tables of rows.
//
// The point is where the data goes next. Zenkai's server and the person's own cloud both
// have to combine two phones' changes, so every record says when it last changed, and
// a deletion is a record too (else the other side would bring the thing back). merge()
// is the one rule for all of it, and the server (server.ts) and backup files use it already.

export type Kind = 'session' | 'exercise' | 'setting';
export interface Rec { kind: Kind; id: string; updatedAt: number; deleted: boolean; data: unknown }

export interface Backend {
  load(): Promise<Rec[]>;
  put(recs: Rec[]): Promise<void>;      // all of them or none
  clear(): Promise<void>;
}

export const keyOf = (r: Pick<Rec, 'kind' | 'id'>) => `${r.kind}:${r.id}`;

/** The incoming records that should replace what is here: unknown ones, and newer ones.
 *  At the same instant a deletion wins, so both sides settle on the same answer. */
export function merge(mine: Map<string, Rec>, incoming: Rec[]): Rec[] {
  const take = new Map<string, Rec>();
  for (const r of incoming) {
    const have = take.get(keyOf(r)) ?? mine.get(keyOf(r));
    if (!have || r.updatedAt > have.updatedAt || (r.updatedAt === have.updatedAt && r.deleted && !have.deleted)) {
      take.set(keyOf(r), r);
    }
  }
  return [...take.values()];
}

/** Everything in memory, written through to the backend. A few years of training is a
 *  few megabytes, so reading it all at start keeps every screen instant. */
export class Records {
  private byKey = new Map<string, Rec>();
  private queue: Promise<void> = Promise.resolve();
  private last = 0;
  /** Called after a change made on this phone (not one that arrived through mergeIn). */
  onChange: () => void = () => {};

  private constructor(private backend: Backend) {}

  static async open(backend: Backend): Promise<Records> {
    const r = new Records(backend);
    for (const rec of await backend.load()) {
      r.byKey.set(keyOf(rec), rec);
      r.last = Math.max(r.last, rec.updatedAt);
    }
    return r;
  }

  get<T>(kind: Kind, id: string): T | null {
    const r = this.byKey.get(`${kind}:${id}`);
    return r && !r.deleted ? (r.data as T) : null;
  }
  all<T>(kind: Kind): T[] {
    return [...this.byKey.values()].filter(r => r.kind === kind && !r.deleted).map(r => r.data as T);
  }
  everything(): Rec[] { return [...this.byKey.values()]; }

  // Always later than the last change, even if the phone's clock was set back.
  private stamp(): number { return (this.last = Math.max(Date.now(), this.last + 1)); }

  put(kind: Kind, id: string, data: unknown): Promise<void> {
    return this.change({ kind, id, updatedAt: this.stamp(), deleted: false, data: structuredClone(data) });
  }
  remove(kind: Kind, id: string): Promise<void> {
    return this.change({ kind, id, updatedAt: this.stamp(), deleted: true, data: null });
  }
  private change(rec: Rec): Promise<void> {
    const done = this.write([rec]);
    if (rec.kind !== 'setting') this.onChange();
    return done;
  }
  async mergeIn(incoming: Rec[]): Promise<number> {
    const take = merge(this.byKey, incoming);
    for (const r of take) this.last = Math.max(this.last, r.updatedAt);
    if (take.length) await this.write(take);
    return take.length;
  }
  /** Bring in a backup: adds what is missing, keeps the newer version of what is here, and
   *  brings back what was deleted since, which is often why someone opens a backup. */
  restore(incoming: Rec[]): Promise<number> {
    return this.mergeIn(incoming.filter(r => !r.deleted).map(r =>
      this.byKey.get(keyOf(r))?.deleted ? { ...r, updatedAt: this.stamp() } : r));
  }
  async wipe(): Promise<void> {
    await this.queue.catch(() => {});
    await this.backend.clear();
    this.byKey.clear();
  }

  // On screen at once, and written in order. A failed write is the caller's to report;
  // the change stays in memory and the next save of that record tries again.
  private write(recs: Rec[]): Promise<void> {
    for (const r of recs) this.byKey.set(keyOf(r), r);
    const done = this.queue.catch(() => {}).then(() => this.backend.put(recs));
    this.queue = done;
    return done;
  }
}

// ── Backup files ─────────────────────────────────────────────────────

export const FORMAT = 'zenkai-backup';

export function toBackup(recs: Rec[]): string {
  // Not the server's key: whoever is handed the file could sign in with it.
  const records = recs.filter(r => !(r.kind === 'setting' && r.id === 'server'));
  return JSON.stringify({ format: FORMAT, version: 1, savedAt: new Date().toISOString(), records });
}

const KINDS: Kind[] = ['session', 'exercise', 'setting'];
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const isNumber = (v: unknown) => typeof v === 'number' && Number.isFinite(v);

function goodData(kind: Kind, id: string, d: unknown): boolean {
  if (kind === 'setting') return true;
  if (!isObject(d)) return false;
  if (kind === 'exercise') return d.name === id && Array.isArray(d.muscles) && Array.isArray(d.steps) && Array.isArray(d.photos);
  return d.id === id && typeof d.name === 'string' && typeof d.day === 'string' && isNumber(d.startedAt)
    && (d.endedAt === null || isNumber(d.endedAt)) && Array.isArray(d.plan) && d.plan.every(p => typeof p === 'string')
    && Array.isArray(d.sets) && d.sets.every(s => isObject(s) && typeof s.id === 'string' && typeof s.exercise === 'string'
      && isNumber(s.kg) && isNumber(s.reps) && isNumber(s.secs) && isNumber(s.at) && typeof s.warmup === 'boolean');
}

/** Reads a backup file, or throws a sentence to show. Nothing is taken from a file with
 *  any bad record: half a history would look like a whole one. */
export function fromBackup(text: string): Rec[] {
  let file: unknown;
  try { file = JSON.parse(text); } catch { throw new Error('That file isn’t a Zenkai backup.'); }
  if (!isObject(file) || file.format !== FORMAT || !Array.isArray(file.records)) throw new Error('That file isn’t a Zenkai backup.');
  if (file.version !== 1) throw new Error('That backup is from a newer Zenkai. Update the app first.');
  for (const r of file.records) {
    if (!isObject(r) || !KINDS.includes(r.kind as Kind) || typeof r.id !== 'string' || !isNumber(r.updatedAt)
      || typeof r.deleted !== 'boolean' || (!r.deleted && !goodData(r.kind as Kind, r.id, r.data))) {
      throw new Error('That backup is damaged, so nothing was changed.');
    }
  }
  // Settings stay as they are on this phone (its unit, where its data lives).
  return (file.records as Rec[]).filter(r => r.kind !== 'setting');
}
