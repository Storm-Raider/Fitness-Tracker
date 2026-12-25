// Browser checks for offline-safe logging (Chromium via Playwright).
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/offline.test.mjs
// Needs Node and Playwright; set PLAYWRIGHT_DIR to the node_modules that holds
// it (default: gstack's copy). The last section stops the server on purpose.
import { createRequire } from 'module';
const require = createRequire((process.env.PLAYWRIGHT_DIR ||
  `${process.env.HOME}/.claude/skills/gstack/node_modules`) + '/');
const { chromium } = require('playwright');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8765';
const results = [];
function check(name, ok, detail = '') {
  results.push({ name, ok });
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

const browser = await chromium.launch();
const ctx = await browser.newContext({ hasTouch: true, viewport: { width: 390, height: 844 } });
const page = await ctx.newPage();
page.on('dialog', d => d.dismiss());

// ── 0. First visit: installing the worker doesn't reload the page ───────
// It used to: activate reloaded every open window, so a moment after the
// login page first opened it reloaded, wiping what was typed or cancelling a
// sign-in already sent. Only a new version replacing an old one reloads.
let loads = 0;
page.on('framenavigated', f => { if (f === page.mainFrame()) loads++; });
await page.goto(BASE + '/login');
await page.fill('input[name=username]', 'e2eadmin');
await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 15000 }).catch(() => {});
await page.waitForTimeout(1500);
const typed = await page.inputValue('input[name=username]');
check('First visit: installing the service worker does not reload the page',
      loads === 1 && typed === 'e2eadmin', `${loads} load(s), username field "${typed}"`);

// A new version replacing an old one still reloads open windows once (a phone
// stuck on a stale page heals itself). Simulated: an old version's cache is
// left behind and the worker installs afresh.
await page.evaluate(async () => {
  await caches.open('fittrack-v0.0.1');
  // A different script URL makes the browser install it as an update.
  await navigator.serviceWorker.register('/sw.js?upgrade=1');
}).catch(() => {});   // the reload may tear down this evaluate
await page.waitForTimeout(3000);
await page.waitForLoadState('load');
const oldGone = await page.evaluate(async () => !(await caches.keys()).includes('fittrack-v0.0.1'));
check('A new version replacing an old one reloads the page once', loads === 2 && oldGone, `${loads} load(s), old cache removed: ${oldGone}`);

// Login (the worker is now installed)
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);

async function api(method, path, body) {
  return page.evaluate(async ([m, p, b]) => {
    const r = await fetch(p, { method: m, headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
                               body: b ? JSON.stringify(b) : undefined });
    return r.json();
  }, [method, path, body]);
}
const exercises = (await api('GET', '/api/exercises')).exercises;
const bench = exercises.find(e => e.name === 'Bench Press') || exercises.find(e => e.category !== 'Cardio');

async function openWorkout() {
  const w = await api('POST', '/workouts', { notes: null });
  await page.goto(`${BASE}/workouts/${w.id}`, { waitUntil: 'networkidle' });
  return w.id;
}
async function chooseBench() {
  await page.evaluate(id => selectExercise(id, 'Bench Press'), bench.id);
  // A first-ever exercise starts blank (no made-up numbers): type the set.
  await page.fill('#weight-input', '60');
  await page.fill('#reps-input', '5');
}
// Notes and cardio sit in collapsed panels under the exercise card.
const openPanel = id => page.evaluate(i => { document.getElementById(i).open = true; }, id);
const busy = () => page.evaluate(() => !!document.querySelector('.log-btn').dataset.busy);
const text = sel => page.evaluate(s => { const el = document.querySelector(s); return el && getComputedStyle(el).display !== 'none' ? el.textContent : ''; }, sel);

// ── 1. Log Set while offline ─────────────────────────────────────────────
await openWorkout();
await chooseBench();
const rows = () => page.locator('.cur-row').count();
const unsent = () => page.locator('.cur-row.is-unsent').count();
const serverSets = async id => (await page.evaluate(async i => {
  const html = await (await fetch('/workouts/' + i, { headers: { Accept: 'text/html' } })).text();
  return html.match(/const SESSION_SETS = (.*);/)[1];
}, id).then(JSON.parse));
const w1 = Number(new URL(page.url()).pathname.split('/').pop());
await ctx.setOffline(true);
await page.click('.log-btn');
await page.waitForSelector('.cur-row.is-unsent', { timeout: 3000 }).catch(() => {});
check('A set logged offline shows at once, marked as on this phone',
      (await rows()) === 1 && /On phone/.test(await text('.cur-row')) && (await text('#log-error')) === '');
check('The page says a set is waiting', /1 set saved on this phone/.test(await text('#unsent-sets')), await text('#unsent-sets'));
await page.waitForTimeout(400);
check('Log Set offline re-enables the button', !(await busy()));
await page.fill('#reps-input', '6');
await page.click('.log-btn');
await page.waitForTimeout(450);
// Fix the first set and remove a third, still offline.
await page.fill('#reps-input', '7');
await page.click('.log-btn');
await page.waitForTimeout(450);
await page.locator('.cur-row').first().locator('.cur-main').click();
await page.fill('.cur-edit-r', '4');
await page.click('.cur-edit .btn-primary');
await page.locator('.cur-row').nth(2).locator('.cur-main').click();
await page.click('.cur-del-btn');
await page.click('.confirm-sheet-confirm');
await page.waitForTimeout(300);
check('Sets waiting on the phone can be fixed and removed', (await unsent()) === 2, `${await unsent()} waiting`);
await ctx.setOffline(false);
await page.waitForFunction(() => !document.querySelector('.cur-row.is-unsent'), null, { timeout: 8000 }).catch(() => {});
const sent = await serverSets(w1);
check('Back online they upload by themselves, in order, once each',
      sent.map(s => s.reps).join() === '4,6' && (await unsent()) === 0 && (await text('#unsent-sets')) === '', sent.map(s => s.reps).join());

// The answer gets lost after the server saved the set: the resend must not double it.
let lost = 0;
await page.route(`**/workouts/${w1}/sets`, async route => {
  if (lost++) return route.continue();
  await route.fetch();
  await route.abort();
});
await page.fill('#reps-input', '8');
await page.click('.log-btn');
await page.waitForSelector('.cur-row.is-unsent', { timeout: 3000 }).catch(() => {});
await page.reload({ waitUntil: 'networkidle' });
const afterLost = await serverSets(w1);
check('A set whose answer was lost is saved once', lost >= 2 && afterLost.map(s => s.reps).join() === '4,6,8' && (await rows()) === 3,
      `${lost} sends, ${afterLost.map(s => s.reps).join()}, ${await rows()} rows`);
await page.unroute(`**/workouts/${w1}/sets`);

// ── 2. Session notes save while offline ──────────────────────────────────
await openPanel('notes-panel');
await page.fill('#session-notes-input', 'felt strong');
await ctx.setOffline(true);
await page.evaluate(() => saveNotes().catch(() => {}));
await page.waitForTimeout(200);
const ind = await text('#notes-save-indicator');
check('Notes offline do not claim "Saved"', ind.trim() !== 'Saved' && /not saved/i.test(ind), JSON.stringify(ind));

// ── 3. Finish while offline ──────────────────────────────────────────────
await page.evaluate(() => finishWorkout().catch(() => {}));
await page.waitForTimeout(400);
const err3 = await text('#log-error');
const modal = await page.evaluate(() => getComputedStyle(document.getElementById('finish-modal')).display);
check('Finish offline shows a connection error', /connection/i.test(err3) && modal === 'none', JSON.stringify(err3));
await ctx.setOffline(false);

// ── 4. Log Cardio while offline ──────────────────────────────────────────
await openPanel('cardio-panel');
const cardioOk = await page.evaluate(() => {
  const sel = document.getElementById('cardio-exercise-select');
  const opt = [...sel.options].find(o => o.value);
  if (opt) sel.value = opt.value;
  return !!opt;
});
check('Cardio select has options', cardioOk);
await ctx.setOffline(true);
await page.evaluate(() => logCardio().catch(() => {}));
await page.waitForTimeout(300);
const err4 = await text('#cardio-error');
check('Log Cardio offline shows a connection error', /connection/i.test(err4), JSON.stringify(err4));
await ctx.setOffline(false);

// ── 5. Swipe-to-delete then Cancel keeps the set visible ─────────────────
const wS = await api('POST', '/workouts', { notes: null });
await api('POST', `/workouts/${wS.id}/sets`, { exercise_id: bench.id, reps: 5, weight_kg: 60 });
await page.goto(`${BASE}/workouts/${wS.id}`, { waitUntil: 'networkidle' });
await page.waitForSelector('.cur-row', { timeout: 3000 });
const row = page.locator('.cur-row').first();
const box = await row.boundingBox();
await page.evaluate(([x, y]) => {
  const el = document.querySelector('.cur-row');
  const t = (cx) => new Touch({ identifier: 1, target: el, clientX: cx, clientY: y });
  el.dispatchEvent(new TouchEvent('touchstart', { touches: [t(x)], bubbles: true, cancelable: true }));
  for (let i = 1; i <= 10; i++) el.dispatchEvent(new TouchEvent('touchmove', { touches: [t(x - i * 12)], bubbles: true, cancelable: true }));
  el.dispatchEvent(new TouchEvent('touchend', { touches: [], bubbles: true, cancelable: true }));
}, [box.x + box.width - 20, box.y + box.height / 2]);
await page.waitForSelector('.confirm-sheet-cancel', { timeout: 2000 });
await page.click('.confirm-sheet-cancel');
await page.waitForTimeout(500);
const rowStyle = await page.evaluate(() => {
  const el = document.querySelector('.cur-row');
  return { opacity: getComputedStyle(el).opacity, transform: el.querySelector('.cur-main').style.transform };
});
check('Cancelled swipe leaves the set visible', rowStyle.opacity === '1' && !rowStyle.transform.includes('-100%'), JSON.stringify(rowStyle));

// ── 6. Rest timer survives the page being frozen (phone locked) ──────────
const page2 = await ctx.newPage();
await page2.clock.install();
const w2 = (await api('POST', '/workouts', { notes: null })).id;
await page2.goto(`${BASE}/workouts/${w2}`, { waitUntil: 'networkidle' });
await page2.evaluate(() => localStorage.setItem('zenkai_rest_s', '120'));
await page2.evaluate(() => startTimer());
const t0 = await page2.clock.runFor(1000).then(() => page2.textContent('#timer-display'));
// Jump the wall clock 60 s without firing timers: what a locked iPhone does.
await page2.evaluate(() => {});
await page2.clock.setSystemTime(Date.now() + 0); // no-op guard for API presence
const before = await page2.evaluate(() => Date.now());
await page2.clock.setSystemTime(before + 60_000);
await page2.clock.runFor(1000);
const t1 = await page2.textContent('#timer-display');
check('Rest timer counts real time after a freeze', t1 === '0:58' || t1 === '0:59', `${t0} -> ${t1}`);
await page2.close();

// ── 7. Numeric keypads ───────────────────────────────────────────────────
const modes = await page.evaluate(() => ['weight-input', 'reps-input', 'cardio-duration', 'cardio-distance']
  .map(id => document.getElementById(id)?.getAttribute('inputmode')));
check('Numeric fields set inputmode', modes[0] === 'decimal' && modes[1] === 'numeric' && modes[2] === 'decimal' && modes[3] === 'decimal', JSON.stringify(modes));

// ── 8. Start session while offline ───────────────────────────────────────
await page.goto(BASE + '/workouts', { waitUntil: 'networkidle' });
await ctx.setOffline(true);
const startBtn = await page.evaluate(async () => {
  const b = document.createElement('button'); b.textContent = 'Start session'; document.body.appendChild(b);
  await _doStartSession(b).catch(() => {});
  return { disabled: b.disabled, text: b.textContent.trim() };
});
check('Start session offline recovers the button', !startBtn.disabled && startBtn.text === 'Start session', JSON.stringify(startBtn));
await ctx.setOffline(false);

// ── 9a. The login page clears saved pages (next person can't see them) ───
await page.goto(BASE + '/workouts', { waitUntil: 'networkidle' });
await page.evaluate(() => navigator.serviceWorker.ready);
await page.reload({ waitUntil: 'networkidle' });
const savedBefore = await page.evaluate(async () => (await (await caches.open('zenkai-pages-v1')).keys()).length);
await page.goto(BASE + '/login', { waitUntil: 'networkidle' });
const savedAfter = await page.evaluate(async () => (await caches.keys()).includes('zenkai-pages-v1')
  ? (await (await caches.open('zenkai-pages-v1')).keys()).length : 0);
check('Showing the login page clears saved pages', savedBefore > 0 && savedAfter === 0, `${savedBefore} -> ${savedAfter}`);
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);

// ── 8b. The app closed and reopened mid-session with the Pi unreachable ──
// Needs the server stopped, so the page is prepared here and checked in 9.
const wOff = (await api('POST', '/workouts', { notes: null })).id;
const routines = await api('GET', '/routines');
const routine = (routines.routines || routines)[0];
await page.goto(`${BASE}/workouts/${wOff}?routine=${routine.id}`, { waitUntil: 'networkidle' });
await page.reload({ waitUntil: 'networkidle' });
await chooseBench();
await page.click('.log-btn');                            // this one reaches the server
await page.waitForTimeout(2500);                         // and the saved copy of the page follows

// ── 9. Service worker: visited pages open offline, others get a fallback;
//       saved exercise pictures and steps work with the Pi unreachable ────
await page.goto(BASE + '/workouts', { waitUntil: 'networkidle' });
await page.evaluate(() => navigator.serviceWorker.ready);
await page.reload({ waitUntil: 'networkidle' });          // now controlled + cached
// Exercise pictures and How-to steps are saved ahead of time (base.html asks
// the worker once a day). Wait until today's save has completed.
const warmed = await page.waitForFunction(() => localStorage.getItem('zk-exercise-media-day'), null, { timeout: 90000 })
  .then(() => true).catch(() => false);
const mediaCount = await page.evaluate(async () => (await (await caches.open('zenkai-exercise-media-v1')).keys()).length);
check('Exercise pictures and steps are saved ahead of time', warmed && mediaCount > 300, `warmed=${warmed} saved=${mediaCount}`);
// Stop the server: Playwright's offline switch doesn't reliably reach the
// service worker's own fetches, and "Pi unreachable" is the real case anyway.
const { execSync } = require('child_process');
execSync(`fuser -k ${new URL(BASE).port}/tcp || true`);
await new Promise(r => setTimeout(r, 500));
let visited = '', fallback = '';
try { await page.reload(); visited = await page.title(); } catch (e) { visited = 'ERR ' + e.message.split('\n')[0]; }
check('Visited page opens offline', /Zenkai/i.test(visited), visited);
try { await page.goto(BASE + '/achievements'); fallback = await page.textContent('body'); } catch (e) { fallback = 'ERR ' + e.message.split('\n')[0]; }
check('Unvisited page offline shows the offline fallback', /offline/i.test(fallback) && !/ERR/.test(fallback), fallback.slice(0, 80));
await page.goto(`${BASE}/workouts/${wOff}`).catch(() => {});
await page.waitForSelector('.cur-row', { timeout: 4000 }).catch(() => {});
const reopened = await rows();
await page.fill('#reps-input', '9').catch(() => {});
await page.click('.log-btn', { timeout: 2000 }).catch(() => {});
await page.waitForSelector('.cur-row.is-unsent', { timeout: 4000 }).catch(() => {});
check('A session reopened with the Pi unreachable shows its sets and logs more',
      reopened === 1 && (await rows()) === 2, `${reopened} -> ${await rows()}`);
await page.goto(BASE + '/').catch(() => {});
await page.waitForSelector('#unsent-sets a', { timeout: 4000 }).catch(() => {});
check('Other pages say so and lead back to the session',
      (await page.getAttribute('#unsent-sets a', 'href').catch(() => '')) === `/workouts/${wOff}`, await text('#unsent-sets'));
// With the Pi unreachable, the saved How-to steps and picture still load (as the
// How-to sheet and the picker fetch them).
await page.goto(BASE + '/workouts').catch(() => {});
const offlineMedia = await page.evaluate(async ([howto, img]) => {
  const h = await fetch(howto).then(r => r.ok ? r.json() : null).catch(() => null);
  const i = await fetch(img).then(r => r.ok ? r.blob() : null).catch(() => null);
  return { steps: h ? h.instructions.length : 0, bytes: i ? i.size : 0, type: i ? i.type : '' };
}, [`/api/exercises/${bench.id}/howto`, bench.thumb]);
check('Offline: saved How-to steps and pictures still load',
      offlineMedia.steps >= 3 && offlineMedia.bytes > 1000 && offlineMedia.type.startsWith('image/'),
      JSON.stringify(offlineMedia));
await ctx.setOffline(false);

await browser.close();
const failed = results.filter(r => !r.ok).length;
console.log(`\n${results.length - failed}/${results.length} passed`);
process.exit(failed ? 1 : 0);
