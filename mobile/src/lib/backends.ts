// Where the records sit on the phone: SQLite in the app, IndexedDB in a browser
// (development and the browser checks). Not IndexedDB in the app: iOS may clear a web
// view's storage when space runs low, and this can be the only copy.
import { Capacitor } from '@capacitor/core';
import type { Backend, Rec } from './records';

export interface Sql {
  exec(sql: string): Promise<void>;
  query(sql: string): Promise<Record<string, unknown>[]>;
  runAll(statements: { statement: string; values: unknown[] }[]): Promise<void>;   // one transaction
}

export async function sqlBackend(db: Sql): Promise<Backend> {
  await db.exec(`CREATE TABLE IF NOT EXISTS records (
    kind TEXT NOT NULL, id TEXT NOT NULL, updated_at INTEGER NOT NULL, deleted INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (kind, id))`);
  return {
    async load() {
      return (await db.query('SELECT kind, id, updated_at, deleted, data FROM records')).map(r => ({
        kind: r.kind as Rec['kind'], id: r.id as string, updatedAt: Number(r.updated_at),
        deleted: Number(r.deleted) === 1, data: JSON.parse(r.data as string),
      }));
    },
    put: recs => db.runAll(recs.map(r => ({
      statement: 'INSERT OR REPLACE INTO records(kind, id, updated_at, deleted, data) VALUES (?, ?, ?, ?, ?)',
      values: [r.kind, r.id, r.updatedAt, r.deleted ? 1 : 0, JSON.stringify(r.data ?? null)],
    }))),
    clear: () => db.exec('DELETE FROM records'),
  };
}

async function phoneSql(): Promise<Sql> {
  const { CapacitorSQLite, SQLiteConnection } = await import('@capacitor-community/sqlite');
  const sqlite = new SQLiteConnection(CapacitorSQLite);
  // A reloaded page finds the connection its predecessor left open.
  await sqlite.checkConnectionsConsistency();
  const db = (await sqlite.isConnection('zenkai', false)).result
    ? await sqlite.retrieveConnection('zenkai', false)
    : await sqlite.createConnection('zenkai', false, 'no-encryption', 1, false);
  await db.open();
  return {
    exec: async sql => { await db.execute(sql); },
    query: async sql => (await db.query(sql)).values ?? [],
    runAll: async set => { await db.executeSet(set as { statement: string; values: unknown[] }[], true); },
  };
}

function browserBackend(): Promise<Backend> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('zenkai', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('records', { keyPath: ['kind', 'id'] });
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const run = <T>(mode: IDBTransactionMode, work: (s: IDBObjectStore) => IDBRequest<T> | void) =>
        new Promise<T>((ok, fail) => {
          const tx = open.result.transaction('records', mode);
          const req = work(tx.objectStore('records'));
          tx.oncomplete = () => ok(req ? req.result : (undefined as T));
          tx.onerror = tx.onabort = () => fail(tx.error);
        });
      resolve({
        load: () => run<Rec[]>('readonly', s => s.getAll()),
        put: recs => run<void>('readwrite', s => { recs.forEach(r => s.put(r)); }),
        clear: () => run<void>('readwrite', s => { s.clear(); }),
      });
    };
  });
}

export async function openBackend(): Promise<Backend> {
  return Capacitor.isNativePlatform() ? sqlBackend(await phoneSql()) : browserBackend();
}
