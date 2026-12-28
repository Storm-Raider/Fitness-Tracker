// Keeping the training on Zenkai's server too, for someone who agreed to that.
//
// The phone stays the first place everything is saved. When there is signal, what changed
// here goes to the server and what changed there (the website, another phone) comes back;
// merge() in records.ts settles which version wins. The other side is
// app/utils/phone_sync.py.
import { CapacitorHttp } from '@capacitor/core';
import { keyOf, type Rec, type Records } from './records';
import type { Session } from './model';

/** The address the store app is built with. Without one, the app asks for it. */
export const SERVER: string = import.meta.env.VITE_ZENKAI_SERVER ?? '';
const PAGE = 200;                 // records per request, as on the server

export interface Link {
  url: string; key: string; username: string;
  since: number;                  // the server's number for the last thing it told us
  sent: number;                   // everything here changed up to this moment has been sent
  syncedAt: number | null;
  refused: number;                // sessions the server couldn't take
  signedOut: boolean;
}
type Send = (url: string, key: string, body: unknown) => Promise<{ status: number; data: any }>;

const post: Send = async (url, key, body) => {
  const r = await CapacitorHttp.post({
    url, data: body, connectTimeout: 15_000, readTimeout: 60_000,
    headers: { 'Content-Type': 'application/json', ...(key ? { Authorization: `Bearer ${key}` } : {}) },
  });
  return { status: r.status, data: r.data };
};

/** The server's address from what someone typed or pasted (an invite link works), or null. */
export function address(text: string): string | null {
  try {
    const u = new URL(/^https?:\/\//i.test(text.trim()) ? text.trim() : `https://${text.trim()}`);
    if (u.protocol === 'http:' && u.hostname !== 'localhost') return null;    // the password must not travel in the open
    return u.hostname === 'localhost' || u.hostname.includes('.') ? u.origin : null;
  } catch { return null; }
}

/** Signs in, or throws a sentence to show. */
export async function connect(url: string, username: string, password: string, send: Send = post): Promise<Link> {
  let r;
  try { r = await send(`${url}/api/phone/connect`, '', { username, password, agreed: true }); }
  catch { throw new Error('Couldn’t reach the server. Check your signal and try again.'); }
  if (r.status === 200 && typeof r.data?.key === 'string') {
    return { url, key: r.data.key, username: r.data.username, since: 0, sent: 0, syncedAt: null, refused: 0, signedOut: false };
  }
  if (r.status === 403) throw new Error('That username and password don’t match.');
  if (r.status === 429) throw new Error('Too many tries. Wait 15 minutes, then try again.');
  throw new Error('The server didn’t answer as expected. Try again later.');
}

const goes = (r: Rec) => r.kind === 'exercise'
  || (r.kind === 'session' && (r.deleted || ((r.data as Session).endedAt !== null && (r.data as Session).sets.length > 0)));

export class Sync {
  private running: Promise<boolean> | null = null;
  private again = false;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private theirs = new Map<string, number>();      // versions that came from the server, not worth sending back

  constructor(private records: Records, private changed: () => void, private send: Send = post) {
    records.onChange = () => this.soon();
  }

  get link(): Link | null { return this.records.get<Link>('setting', 'server'); }
  get busy(): boolean { return this.running !== null; }

  async start(link: Link): Promise<void> {
    await this.records.put('setting', 'server', link);
    await this.records.put('setting', 'storage', 'server');
  }
  /** Stop, and tell the server if it can be reached. Both sides keep what they have. */
  async stop(): Promise<void> {
    const link = this.link;
    clearTimeout(this.timer);
    this.theirs.clear();
    await this.records.remove('setting', 'server');
    await this.records.put('setting', 'storage', 'phone');
    if (link && !link.signedOut) await this.send(`${link.url}/api/phone/disconnect`, link.key, {}).catch(() => {});
  }
  /** A restored backup brings old versions back, so send everything again. */
  async resend(): Promise<void> {
    if (this.link) await this.records.put('setting', 'server', { ...this.link, sent: 0 });
  }

  soon(ms = 2000): void {
    if (!this.link) return;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { void this.now(); }, ms);
  }

  /** True when both sides now have the same. Never throws: no signal is normal in a gym. */
  now(): Promise<boolean> {
    if (this.running) { this.again = true; return this.running; }
    this.running = (async () => {
      let ok = false;
      try {
        do { this.again = false; ok = await this.round(); } while (ok && this.again);
      } catch (e) { console.warn('Sync:', e); ok = false; }
      return ok;
    })().finally(() => { this.running = null; this.changed(); });
    this.changed();
    return this.running;
  }

  private async round(startedOver = false): Promise<boolean> {
    let link = this.link;
    if (!link || link.signedOut) return false;
    const { key, sent } = link;
    const all = this.records.everything();
    const upTo = Math.max(sent, ...all.map(r => r.updatedAt));
    const out = all.filter(r => r.updatedAt > sent && goes(r) && this.theirs.get(keyOf(r)) !== r.updatedAt)
      .sort((a, b) => Number(a.kind !== 'exercise') - Number(b.kind !== 'exercise') || a.updatedAt - b.updatedAt);
    let more = true, refused = 0;
    while (out.length || more) {
      const r = await this.send(`${link.url}/api/phone/sync`, key, { since: link.since, records: out.splice(0, PAGE) });
      // Stopped, signed out or wiped while waiting: the answer isn't for this phone any more.
      link = this.link;
      if (link?.key !== key) return false;
      if (r.status === 401) {
        await this.records.put('setting', 'server', { ...link, signedOut: true });
        return false;
      }
      if (r.status !== 200 || !Array.isArray(r.data?.records)) throw new Error(`the server answered ${r.status}`);
      if (r.data.startOver && !startedOver) {
        await this.records.put('setting', 'server', { ...link, since: 0, sent: 0 });
        this.theirs.clear();
        return this.round(true);
      }
      for (const rec of r.data.records as Rec[]) this.theirs.set(keyOf(rec), rec.updatedAt);
      await this.records.mergeIn(r.data.records);
      refused += r.data.refused.length;
      more = r.data.more;
      link = { ...link, since: r.data.seq };
      await this.records.put('setting', 'server', link);
    }
    // sent is read again: a backup brought in meanwhile set it back to 0.
    const sentNow = this.link!.sent;
    await this.records.put('setting', 'server',
      { ...link, sent: sentNow < sent ? sentNow : upTo, syncedAt: Date.now(), refused: refused || (sent ? link.refused : 0) });
    return true;
  }
}
