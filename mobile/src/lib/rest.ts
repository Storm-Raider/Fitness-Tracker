// The rest countdown. It counts to a moment, not by ticks, so it is still right after
// the phone was locked. The phone itself shows the alert, so it needs no signal.
import { Capacitor } from '@capacitor/core';
import { LocalNotifications } from '@capacitor/local-notifications';

const ID = 1;
const KEY = 'rest';
export interface Rest { endsAt: number; total: number }

const native = () => Capacitor.isNativePlatform();

export function current(now = Date.now()): Rest | null {
  try {
    const r = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Rest | null;
    return r && r.endsAt > now ? r : null;
  } catch { return null; }
}

// One call at a time and in order: a Skip right after a set must win.
let queue: Promise<unknown> = Promise.resolve();
function alertAt(at: number | null, body: string): void {
  if (!native()) return;
  queue = queue.then(async () => {
    await LocalNotifications.cancel({ notifications: [{ id: ID }] });
    if (at === null || at <= Date.now()) return;
    let allowed = (await LocalNotifications.checkPermissions()).display;
    // Asked at the first rest, when it is clear what it is for.
    if (allowed === 'prompt' || allowed === 'prompt-with-rationale') allowed = (await LocalNotifications.requestPermissions()).display;
    if (allowed !== 'granted' || at <= Date.now()) return;
    await LocalNotifications.schedule({
      notifications: [{ id: ID, title: 'Rest over', body, schedule: { at: new Date(at), allowWhileIdle: true } }],
    });
  }).catch(e => console.error('rest alert', e));       // the countdown on screen still works
}

export function start(secs: number, next: string): void {
  const rest = { endsAt: Date.now() + secs * 1000, total: secs };
  localStorage.setItem(KEY, JSON.stringify(rest));
  alertAt(rest.endsAt, next);
}
export function adjust(secs: number, next: string): void {
  const r = current();
  if (!r) return;
  const left = (r.endsAt - Date.now()) / 1000 + secs;
  if (left <= 0) stop(); else start(left, next);
}
export function stop(): void {
  localStorage.removeItem(KEY);
  alertAt(null, '');
}
