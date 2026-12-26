// Browser checks for rest alerts (app/static/rest_alert.js, the push part of sw.js).
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/rest_alert.test.mjs
// Headless Chromium has no push service, so the subscription is a stand-in and the
// requests to the server are recorded; the notification itself is delivered to the
// real service worker through DevTools.
import { createRequire } from 'module';
const require = createRequire((process.env.PLAYWRIGHT_DIR ||
  `${process.env.HOME}/.claude/skills/gstack/node_modules`) + '/');
const { chromium } = require('playwright');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8765';
let failures = 0;
function check(name, ok, detail = '') {
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

const browser = await chromium.launch();
const ctx = await browser.newContext({ hasTouch: true, viewport: { width: 390, height: 844 } });
await ctx.grantPermissions(['notifications'], { origin: BASE });
await ctx.addInitScript(() => {
  // Headless Chromium reports "denied" whatever was granted to the page.
  Object.defineProperty(Notification, 'permission', { get: () => window.__perm || 'granted' });
  Notification.requestPermission = async () => Notification.permission;
  const raw = t => Uint8Array.from(atob(t.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0)).buffer;
  const make = key => ({
    endpoint: 'https://web.push.apple.com/e2e',
    options: { applicationServerKey: key },
    getKey: n => raw(n === 'auth' ? 'BTBZMqHH6r4Tts7J_aSIgg'
      : 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4'),
    unsubscribe: async () => { localStorage.removeItem('e2e-sub'); return true; },
  });
  PushManager.prototype.subscribe = async function (o) {
    const key = new Uint8Array(o.applicationServerKey);
    localStorage.setItem('e2e-sub', JSON.stringify([...key]));
    return make(key.buffer);
  };
  PushManager.prototype.getSubscription = async function () {
    const k = JSON.parse(localStorage.getItem('e2e-sub') || 'null');
    return k && make(new Uint8Array(k).buffer);
  };
  window.__hide = hidden => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
    document.dispatchEvent(new Event('visibilitychange'));
  };
});
const page = await ctx.newPage();
const sent = [];
page.on('request', r => {
  if (r.method() === 'POST' && r.url().includes('/api/rest-alert')) {
    sent.push({ cancel: r.url().endsWith('/cancel'), ...r.postDataJSON() });
  }
});
const answers = [];
page.on('response', r => { if (r.request().method() === 'POST' && r.url().includes('/api/rest-alert')) answers.push(r.status()); });
const until = async (test, ms = 5000) => {
  for (const end = Date.now() + ms; Date.now() < end;) { if (await test()) return true; await page.waitForTimeout(50); }
  return false;
};
const last = () => sent[sent.length - 1] || {};

await page.goto(BASE + '/login');
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);
await page.evaluate(() => navigator.serviceWorker.ready.then(() => true));

const wid = await page.evaluate(async () => (await (await fetch('/workouts', {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"notes":null}' })).json()).id);
const session = () => page.goto(`${BASE}/workouts/${wid}`, { waitUntil: 'networkidle' });

// ── Off: nothing is sent ─────────────────────────────────────────────────
await session();
await page.evaluate(() => startTimer(60));
await page.waitForTimeout(400);
check('Off: a rest sends nothing', sent.length === 0, `${sent.length} request(s)`);

// ── Settings ─────────────────────────────────────────────────────────────
await page.goto(BASE + '/settings', { waitUntil: 'networkidle' });
if (process.env.SHOTS) await page.locator('#rest-alerts').screenshot({ path: `${process.env.SHOTS}/off.png` });
const buttons = async () => (await page.locator('#rest-alerts button:visible').allTextContents()).join(', ');
check('Settings: off offers only Turn on', await buttons() === 'Turn on', await buttons());
await page.click('#rest-alert-on');
await page.waitForSelector('#rest-alert-test:visible');
check('Settings: Turn on', (await page.textContent('#rest-alert-msg')) === 'On for this device.'
      && await buttons() === 'Send a test, Turn off', await buttons());
await page.click('#rest-alert-test');
await until(async () => (await page.textContent('#rest-alert-msg')).startsWith('Lock your phone'));
check('Settings: the test is accepted for 10 s from now', answers[0] === 202 && last().seconds > 9 && last().seconds <= 10,
      `${answers[0]}, ${last().seconds}`);
if (process.env.SHOTS) await page.locator('#rest-alerts').screenshot({ path: `${process.env.SHOTS}/on.png` });

// ── A rest ───────────────────────────────────────────────────────────────
await session();
sent.length = 0; answers.length = 0;
await page.evaluate(() => startTimer(60));
await until(() => answers.length === 1);
check('A rest sets the alert', answers[0] === 202 && last().seconds > 58 && last().path === `/workouts/${wid}`, JSON.stringify(last()).slice(0, 80));
await page.click('.rest-btn[aria-label="30 seconds more"]');
await until(() => sent.length === 2);
check('+30 moves it', !last().cancel && last().seconds > 87, String(last().seconds));
await page.getByRole('button', { name: 'Skip' }).click();
await until(() => sent.length === 3);
check('Skip withdraws it', last().cancel === true);

// On screen near the end the page beeps itself; locked, it leaves the alert alone.
sent.length = 0;
await page.evaluate(() => _runTimer(Date.now() + 4500, 5));
await until(() => sent.length === 2);
check('On screen in the last seconds: withdrawn', last().cancel === true);
await page.evaluate(() => __hide(true));
await until(() => sent.length === 3);
check('Locked right after that: set again', last().cancel === false && last().seconds < 3.5, String(last().seconds));
await page.evaluate(() => { stopTimer(); });
await page.waitForTimeout(300);
sent.length = 0;
await page.evaluate(() => _runTimer(Date.now() + 2500, 5));
await page.waitForTimeout(2300);
check('Locked: the alert stays', sent.length === 1 && !sent[0].cancel, `${sent.length} request(s)`);
await page.evaluate(() => { __hide(false); stopTimer(); });

// ── No signal when the rest starts ───────────────────────────────────────
await page.waitForTimeout(300);
sent.length = 0; answers.length = 0;
await ctx.setOffline(true);
await page.evaluate(() => startTimer(60));
await until(() => sent.length === 1);
await ctx.setOffline(false);
await until(() => answers.length === 1, 8000);
check('No signal at the start: sent once it is back', answers[0] === 202 && last().seconds < 56, String(last().seconds));
await page.evaluate(() => stopTimer());

// ── The session menu ─────────────────────────────────────────────────────
await page.click('#session-menu-btn');
await page.waitForTimeout(500);
check('Session menu says On', (await page.textContent('#rest-alert-session')) === 'On');
if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/menu.png` });

// ── The notification ─────────────────────────────────────────────────────
const cdp = await browser.newBrowserCDPSession();
const { targetInfos } = await cdp.send('Target.getTargets');
const worker = targetInfos.find(t => t.type === 'service_worker');
check('The service worker is running', !!worker);
const pc = await ctx.newCDPSession(page);
let registrationId;
pc.on('ServiceWorker.workerRegistrationUpdated', e => { if (e.registrations[0]) registrationId = e.registrations[0].registrationId; });
await pc.send('ServiceWorker.enable');
await until(() => registrationId);
const [sw] = ctx.serviceWorkers();
await sw.evaluate(() => {
  self.__shown = [];
  self.registration.showNotification = async (title, o) => { self.__shown.push({ title, ...o }); };
});
const push = data => pc.send('ServiceWorker.deliverPushMessage', { origin: BASE, registrationId, data });
await push(JSON.stringify({ title: 'Rest over', body: 'Next set: Bench Press', path: `/workouts/${wid}` }));
await push('not json');
await until(async () => (await sw.evaluate(() => self.__shown.length)) === 2);
const shown = await sw.evaluate(() => self.__shown);
check('A push shows the notification', shown[0]?.title === 'Rest over' && shown[0].body === 'Next set: Bench Press'
      && shown[0].data.path === `/workouts/${wid}`, JSON.stringify(shown[0]));
check('A push that cannot be read still shows one', shown[1]?.title === 'Rest over');

// ── Blocked, and off again ───────────────────────────────────────────────
await page.goto(BASE + '/settings', { waitUntil: 'networkidle' });
await page.click('#rest-alert-off');
await page.waitForSelector('#rest-alert-on:visible');
check('Settings: Turn off', !(await page.evaluate(() => localStorage.getItem('e2e-sub'))));
await page.evaluate(() => { window.__perm = 'denied'; });
await page.click('#rest-alert-on');
await until(async () => (await page.textContent('#rest-alert-msg')).includes('blocked'));
check('Settings: blocked is explained', (await page.textContent('#rest-alert-msg')).startsWith('Notifications are blocked'));

await browser.close();
console.log(failures ? `\n${failures} check(s) failed` : '\nAll rest alert checks passed');
process.exit(failures ? 1 : 0);
