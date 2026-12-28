import { describe, expect, it, vi } from 'vitest';
import { merge, keyOf, Records, toBackup, type Backend, type Rec } from '../src/lib/records';
import { address, connect, Sync, type Link } from '../src/lib/server';

const memory = (): Backend => ({ load: async () => [], put: async () => {}, clear: async () => {} });
const link: Link = { url: 'https://z.example', key: 'k', username: 'sam', since: 0, sent: 0, syncedAt: null, refused: 0, signedOut: false };
const session = (id: string, over = {}) => ({ id, name: 'Push', day: '2026-12-01', startedAt: 1, endedAt: 2, plan: [],
  sets: [{ id: `${id}-1`, exercise: 'Bench Press', kg: 80, reps: 5, secs: 0, warmup: false, at: 1 }], ...over });

// Stands in for app/utils/phone_sync.py: the same numbering and the same rule for who wins.
class Server {
  recs = new Map<string, Rec & { seq: number }>();
  seq = 0; status = 200; sent: Rec[][] = []; during: () => void | Promise<void> = () => {};
  put(...incoming: Rec[]) { for (const r of merge(this.recs, incoming)) this.recs.set(keyOf(r), { ...r, seq: ++this.seq }); }
  send = async (url: string, _key: string, body: any) => {
    if (url.endsWith('/disconnect')) return { status: 204, data: '' };
    this.sent.push(body.records);
    await this.during();
    if (this.status !== 200) return { status: this.status, data: {} };
    const startOver = body.since > this.seq, since = startOver ? 0 : body.since;
    this.put(...body.records);
    const news = [...this.recs.values()].filter(r => r.seq > since).sort((a, b) => a.seq - b.seq), page = news.slice(0, 2);
    return { status: 200, data: { seq: page.at(-1)?.seq ?? since, more: news.length > 2, startOver, refused: [],
      records: page.map(({ seq: _, ...r }) => structuredClone(r)) } };
  };
}
async function phone(server: Server) {
  const records = await Records.open(memory());
  const sync = new Sync(records, () => {}, server.send);
  await sync.start({ ...link });
  return { records, sync };
}
const ids = (r: Records) => r.all<{ id: string }>('session').map(s => s.id).sort();

describe('keeping the training on the server', () => {
  it('brings two phones to the same history, in both directions', async () => {
    const server = new Server(), a = await phone(server), b = await phone(server);
    for (const id of ['1', '2', '3']) await a.records.put('session', id, session(id));
    await b.records.put('session', '4', session('4'));
    expect(await a.sync.now() && await b.sync.now() && await a.sync.now()).toBe(true);
    expect(ids(a.records)).toEqual(['1', '2', '3', '4']);
    expect(ids(b.records)).toEqual(['1', '2', '3', '4']);
    await b.records.remove('session', '2');
    await b.sync.now(); await a.sync.now();
    expect(ids(a.records)).toEqual(['1', '3', '4']);
  });
  it('leaves an open session and this phone’s settings at home', async () => {
    const server = new Server(), a = await phone(server);
    await a.records.put('session', 'open', session('open', { endedAt: null }));
    await a.records.put('setting', 'unit', 'lbs');
    await a.sync.now();
    expect(server.recs.size).toBe(0);
    await a.records.put('session', 'open', session('open'));
    await a.sync.now();
    expect([...server.recs.keys()]).toEqual(['session:open']);
  });
  it('sends a change once, and doesn’t send back what it just got', async () => {
    const server = new Server(), a = await phone(server);
    server.put({ kind: 'session', id: 'web', updatedAt: Date.now() + 1000, deleted: false, data: session('web') });
    await a.records.put('session', '1', session('1'));
    await a.sync.now(); await a.sync.now();
    expect(server.sent.flat().map(r => r.id)).toEqual(['1']);
  });
  it('catches up after having no signal', async () => {
    const server = new Server(), a = await phone(server);
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    server.during = () => { throw new Error('offline'); };
    await a.records.put('session', '1', session('1'));
    expect(await a.sync.now()).toBe(false);
    server.during = () => {};
    expect(await a.sync.now()).toBe(true);
    expect(server.recs.has('session:1')).toBe(true);
  });
  it('doesn’t miss what changes while it is syncing', async () => {
    const server = new Server(), a = await phone(server);
    let once = true;
    server.during = async () => { if (once) { once = false; await a.records.put('session', 'late', session('late')); } };
    await a.records.put('session', '1', session('1'));
    await a.sync.now(); await a.sync.now();
    expect([...server.recs.keys()].sort()).toEqual(['session:1', 'session:late']);
  });
  it('sends an old session brought back from a backup', async () => {
    const server = new Server(), a = await phone(server);
    await a.records.put('session', '1', session('1'));
    await a.sync.now();
    await a.records.restore([{ kind: 'session', id: 'old', updatedAt: 5, deleted: false, data: session('old') }]);
    await a.sync.resend();
    await a.sync.now();
    expect(server.recs.has('session:old')).toBe(true);
  });
  it('starts over with a server put back from a backup', async () => {
    const server = new Server(), a = await phone(server);
    for (const id of ['1', '2', '3']) await a.records.put('session', id, session(id));
    await a.sync.now();
    server.recs.clear(); server.seq = 0;
    expect(await a.sync.now()).toBe(true);
    expect(server.recs.size).toBe(3);
  });
  it('says so when it was signed out, and keeps everything here', async () => {
    const server = new Server(), a = await phone(server);
    server.status = 401;
    await a.records.put('session', '1', session('1'));
    expect(await a.sync.now()).toBe(false);
    expect(a.sync.link!.signedOut).toBe(true);
    expect(ids(a.records)).toEqual(['1']);
  });
  it('drops an answer that arrives after stopping', async () => {
    const server = new Server(), a = await phone(server);
    server.put({ kind: 'session', id: 'web', updatedAt: 5, deleted: false, data: session('web') });
    server.during = () => a.sync.stop();
    expect(await a.sync.now()).toBe(false);
    expect(ids(a.records)).toEqual([]);
    expect(a.sync.link).toBeNull();
  });
  it('never puts the key in a backup file', async () => {
    const a = await phone(new Server());
    expect(toBackup(a.records.everything())).not.toContain('"key"');
  });
});

describe('signing in', () => {
  it('takes an address or an invite link, and only over https', () => {
    expect(address(' z.example ')).toBe('https://z.example');
    expect(address('https://z.example:8443/invite/accept/abc')).toBe('https://z.example:8443');
    expect(address('http://z.example')).toBeNull();
    expect(address('nonsense')).toBeNull();
  });
  it('says what went wrong', async () => {
    const answer = (status: number) => async () => ({ status, data: {} });
    await expect(connect('u', 'a', 'b', answer(403))).rejects.toThrow('don’t match');
    await expect(connect('u', 'a', 'b', answer(502))).rejects.toThrow('Try again later');
    await expect(connect('u', 'a', 'b', async () => { throw new Error('x'); })).rejects.toThrow('signal');
  });
});
