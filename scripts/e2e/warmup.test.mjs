// Browser checks for warm-up sets on the session screen.
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/warmup.test.mjs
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
const w = (await api('POST', '/workouts', { notes: null })).id;
await page.goto(`${BASE}/workouts/${w}`, { waitUntil: 'networkidle' });

const fields = async () => `${await page.inputValue('#weight-input')}x${await page.inputValue('#reps-input')}`;
const on = async () => (await page.getAttribute('#warm-btn', 'aria-pressed')) === 'true';
const nums = async () => (await page.locator('.cur-n').allTextContents()).join();
const log = async () => { await page.click('.log-btn'); await page.waitForTimeout(450); };
const header = async () => `${await page.textContent('#meta-sets')} sets, ${await page.textContent('#session-volume')}`;

// ── Steps ───────────────────────────────────────────────────────────────
const steps = await page.evaluate(() => [
  warmupSteps(100, 'kg', true), warmupSteps(40, 'kg', true), warmupSteps(20, 'kg', true),
  warmupSteps(225, 'lbs', true), warmupSteps(12.5, 'kg', false), warmupSteps(2.5, 'kg', false)].map(x => x.map(s => s.join('x')).join()));
check('Steps suit the weight, never under an empty bar',
      steps.join(' | ') === '40x8,60x5,80x3 | 20x8,30x4 |  | 90x8,135x5,180x3 | 7.5x8 | ', steps.join(' | '));

// ── The guided warm-up, partly without signal ───────────────────────────
await page.evaluate(id => selectExercise(id, 'Bench Press'), idOf('Bench Press'));
await page.fill('#weight-input', '100');
await page.fill('#reps-input', '5');
await page.click('#warm-btn');
check('Warm-up fills in the first step', (await fields()) === '40x8' && await on(), await fields());
await page.click('#warm-btn');
check('Tapping it again puts the working set back', (await fields()) === '100x5' && !(await on()), await fields());
await page.click('#warm-btn');
await log();
await shot('live');
check('The next step follows', (await fields()) === '60x5' && await on(), await fields());
check('Rest after a warm-up is a minute at most', /^(1:00|0:5\d)$/.test(await page.textContent('#timer-display')));
await ctx.setOffline(true);
await log();
await ctx.setOffline(false);
await page.waitForFunction(() => !document.querySelector('.cur-row.is-unsent'), null, { timeout: 8000 }).catch(() => {});
await page.reload({ waitUntil: 'networkidle' });
await page.fill('#weight-input', '100');
await page.fill('#reps-input', '5');
await page.click('#warm-btn');
check('After a reload it carries on where it was', (await fields()) === '80x3', await fields());
await log();
check('After the last step the working set is back and the button is off', (await fields()) === '100x5' && !(await on()), await fields());
check('Warm-ups are not counted', (await nums()) === 'W,W,W' && (await header()) === '0 sets, 0 kg', `${await nums()}; ${await header()}`);
await log();
check('The working set is set 1', (await nums()) === 'W,W,W,1' && (await header()) === '1 sets, 500 kg', `${await nums()}; ${await header()}`);
await shot('done');

// ── Changing the mark ───────────────────────────────────────────────────
await page.locator('.cur-main').nth(2).click();
await shot('edit');
await page.click('.cur-edit .warm-btn');
await page.click('.cur-edit .btn-primary');
await page.waitForTimeout(400);
check('A warm-up can become a working set', (await nums()) === 'W,W,1,2' && (await header()) === '2 sets, 740 kg', `${await nums()}; ${await header()}`);

await page.evaluate(id => selectExercise(id, 'Pull-up'), idOf('Pull-up'));
await page.fill('#reps-input', '5');
await page.click('#warm-btn');
check('A bodyweight exercise is only marked, with no steps', (await fields()) === '0x5' && await on(), await fields());
await log();
check('Without steps it covers one set', !(await on()) && (await nums()) === 'W');
await page.locator('.cur-main').first().click();
await page.click('.cur-edit .warm-btn');
await page.click('.cur-edit .btn-primary');
await page.waitForTimeout(400);
check('A bodyweight set can be switched too, keeping its numbers', (await nums()) === '1' && /BW × 5/.test(await page.textContent('.cur-val')));

// ── Finished session ────────────────────────────────────────────────────
await page.evaluate(() => SetQueue.sync());
await api('POST', `/workouts/${w}/finish`);
await page.goto(`${BASE}/workouts/${w}`, { waitUntil: 'networkidle' });
await shot('finished');
const badge = () => page.locator('.ex-group-badge').first().textContent();
check('The finished session counts them apart', (await badge()) === '2 sets + 2 warm-up' && (await page.textContent('#finish-sets')) === '3', await badge());
await page.locator('.set-main').nth(2).click();
await page.locator('.set-edit-row .warm-btn:visible').click();
await page.getByRole('button', { name: 'Save', exact: true }).click();
await page.waitForTimeout(400);
check('and they can be switched there', (await badge()) === '1 set + 3 warm-up' && (await page.getAttribute('#finish-volume', 'data-kg')) === '500', await badge());
await page.reload({ waitUntil: 'networkidle' });
check('The server agrees after a reload', (await badge()) === '1 set + 3 warm-up' && Number(await page.getAttribute('#finish-volume', 'data-kg')) === 500, await badge());

check('No script errors', !errors.length, errors.join('; '));
await browser.close();
console.log(`${results.filter(Boolean).length}/${results.length} passed`);
process.exit(results.every(Boolean) ? 0 : 1);
