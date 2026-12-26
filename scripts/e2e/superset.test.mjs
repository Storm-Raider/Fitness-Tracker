// Browser checks for supersets on the session screen.
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/superset.test.mjs
import { createRequire } from 'module';
const require = createRequire((process.env.PLAYWRIGHT_DIR ||
  `${process.env.HOME}/.claude/skills/gstack/node_modules`) + '/');
const { chromium } = require('playwright');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8765';
const results = [];
function check(name, ok, detail = '') {
  results.push(ok);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

const browser = await chromium.launch();
const ctx = await browser.newContext({ hasTouch: true, viewport: { width: 390, height: 844 },
                                       deviceScaleFactor: process.env.SHOTS ? 2 : 1 });
const page = await ctx.newPage();
const errors = [];
page.on('pageerror', e => errors.push(String(e)));
const shot = async name => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }); };

await page.goto(BASE + '/login');
await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 15000 }).catch(() => {});
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);

const api = (method, path, body) => page.evaluate(async ([m, p, b]) => (await fetch(p, {
  method: m, headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
  body: b ? JSON.stringify(b) : undefined })).json(), [method, path, body]);
const list = (await api('GET', '/api/exercises')).exercises;
const idOf = name => list.find(e => e.name === name).id;
const [BENCH, ROW, PULL] = ['Bench Press', 'Barbell Row', 'Pull-up'];
const start = async (query = '') => {
  const id = (await api('POST', '/workouts', { notes: null })).id;
  await page.goto(`${BASE}/workouts/${id}${query}`, { waitUntil: 'networkidle' });
  return id;
};
const select = name => page.evaluate(([id, n]) => selectExercise(id, n), [idOf(name), name]);
const current = () => page.textContent('#hero-name');
const resting = () => page.isVisible('#rest-timer');
const hint = () => page.textContent('#warm-hint');
const paired = async () => (await page.getAttribute('#super-btn', 'aria-pressed')) === 'true';
const log = async (kg, reps) => {
  if (kg != null) { await page.fill('#weight-input', String(kg)); await page.fill('#reps-input', String(reps)); }
  await page.click('.log-btn');
  await page.waitForTimeout(450);
};
const pair = async name => {
  await page.click('#super-btn');
  await page.waitForTimeout(400);
  await page.fill('#exercise-input', name);
  await page.locator(`#exercise-dropdown .pick-item[data-name="${name}"]`).click();
  await page.waitForTimeout(400);
};
const at = async () => `${await current()}, ${await resting() ? 'rest' : 'no rest'}`;

// ── Pairing ─────────────────────────────────────────────────────────────
const w = await start();
await select(BENCH);
await page.click('#super-btn');
await page.waitForTimeout(400);
await page.fill('#exercise-input', BENCH);
check('An exercise is not offered as its own partner',
      (await page.textContent('#picker-title')) === 'Superset with…' && !(await page.locator(`#exercise-dropdown [data-name="${BENCH}"]`).count()));
await page.fill('#exercise-input', 'zzz nothing');
check('No new exercise can be made from here', !(await page.isVisible('#new-ex-picker')) && await page.isVisible('#exercise-dropdown .pick-empty'));
await page.click('#ex-picker .picker-close');
await page.waitForTimeout(400);
check('Closing the picker pairs nothing', !(await paired()));
await pair(ROW);
check('Paired, still on the first exercise', await paired() && (await current()) === BENCH && /No rest .* Barbell Row/.test(await hint()), await hint());
check('The two chips are joined', (await page.locator('.strip-chip.is-linked .sc-name').allTextContents()).join() === BENCH
      && (await page.locator('.strip-chip .sc-name').allTextContents()).join() === `${BENCH},${ROW}`);
await shot('paired');

// ── Rounds ──────────────────────────────────────────────────────────────
await page.click('#warm-btn');
await log(40, 8);
check('A warm-up stays on its exercise and rests', (await at()) === `${BENCH}, rest`, await at());
if ((await page.getAttribute('#warm-btn', 'aria-pressed')) === 'true') await page.click('#warm-btn');
await log(60, 8);
check('After the first exercise: the other one, no rest', (await at()) === `${ROW}, no rest`, await at());
check('and it says the rest comes next', /^Rest after this set, then Bench Press/.test(await hint()), await hint());
await shot('second');
await page.evaluate(() => { RestAlert.start = a => { window.__alert = a.body; }; });
await ctx.setOffline(true);
await log(100, 5);
check('The locked-phone alert names the exercise that is next', (await page.evaluate(() => window.__alert)) === `Next set: ${BENCH}`);
check('After the second, without signal: rest, back to the first', (await at()) === `${BENCH}, rest`, await at());
check('with the last weight filled in', (await page.inputValue('#weight-input')) === '60');
await shot('rest');
await ctx.setOffline(false);
await page.evaluate(() => SetQueue.sync());
await page.reload({ waitUntil: 'networkidle' });
check('The pair and the round survive a reload', await paired() && (await current()) === BENCH && /No rest/.test(await hint()), await hint());
await select(ROW);
await log(100, 5);
check('Starting a round with the other one works too', (await at()) === `${BENCH}, no rest`, await at());
await log(60, 8);
check('and rests once both are done', (await at()) === `${ROW}, rest`, await at());

// ── Ending it ───────────────────────────────────────────────────────────
await page.click('#super-btn');
await log(100, 5);
check('Ended: stays put and rests as usual', !(await paired()) && (await at()) === `${ROW}, rest` && !(await page.locator('.is-linked').count()), await at());
await pair(PULL);
await log(100, 5);
check('Paired after some sets, the first round still runs in full', (await at()) === `${PULL}, no rest`, await at());
await log(0, 5);
check('and ends with the rest', (await at()) === `${ROW}, rest`, await at());

// ── Finished, then repeated ─────────────────────────────────────────────
await page.evaluate(() => SetQueue.sync());
await api('POST', `/workouts/${w}/finish`);
await page.goto(`${BASE}/workouts/${w}`, { waitUntil: 'networkidle' });
const groups = await page.locator('.ex-group').evaluateAll(g => g.map(x => x.querySelector('.ex-group-name').textContent + ' ' + x.querySelector('.ex-group-badge').textContent));
check('A finished session lists each exercise once', groups.join() === `${BENCH} 2 sets + 1 warm-up,${ROW} 4 sets,${PULL} 1 set`, groups.join());
await shot('finished');
await start(`?repeat=${w}`);
await select(ROW);
check('Repeating the session keeps its superset', await paired() && /No rest .* Pull-up/.test(await hint()), await hint());

// ── A routine with targets ──────────────────────────────────────────────
const routine = (await api('POST', '/routines', { name: 'Pairs', exercise_ids: [BENCH, ROW, PULL].map(idOf) })).id;
await start(`?routine=${routine}`);
await page.evaluate(() => {
  const t = [{ sets: 2, reps: '5', rest_sec: 90 }, { sets: 1, reps: '5', rest_sec: 180 }];
  _sessionRoutine.exercises.slice(0, 2).forEach((e, i) => { e.target = t[i]; });
});
await pair(ROW);
await log(60, 5);
await log(100, 5);
check('The longer of the two rests counts', /^(3:00|2:5\d)$/.test(await page.textContent('#timer-display')), await page.textContent('#timer-display'));
check('An exercise with all its sets is not brought up again', /^Barbell Row is done/.test(await hint()), await hint());
await log(60, 5);
check('so the other one carries on alone', (await at()) === `${BENCH}, rest`, await at());
await start(`?routine=${routine}`);
check('The routine remembers its superset next time', await paired() && (await current()) === BENCH, await hint());
await page.click('#super-btn');
await start(`?routine=${routine}`);
check('and forgets it once ended', !(await paired()));

await page.setViewportSize({ width: 320, height: 700 });
check('Fits a small phone', await page.evaluate(() => document.documentElement.scrollWidth <= 320));

check('No script errors', !errors.length, errors.join('; '));
await browser.close();
console.log(`${results.filter(Boolean).length}/${results.length} passed`);
process.exit(results.every(Boolean) ? 0 : 1);
