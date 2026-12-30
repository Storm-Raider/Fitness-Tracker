// Browser checks for strength goals: the exercise page and the session screen.
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/goals.test.mjs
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
page.setDefaultTimeout(10000);
const errors = [];
page.on('pageerror', e => errors.push(String(e)));
const shot = async name => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }); };
const text = async sel => (await page.locator(sel).innerText()).replace(/\s+/g, ' ').trim();

await page.goto(BASE + '/login');
await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 15000 }).catch(() => {});
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);

const api = (method, path, body) => page.evaluate(async ([m, p, b]) => (await fetch(p, {
  method: m, headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
  body: b ? JSON.stringify(b) : undefined })).json().catch(() => null), [method, path, body]);
const bench = (await api('GET', '/api/exercises')).exercises.find(e => e.name === 'Bench Press').id;
const first = (await api('POST', '/workouts', { notes: null })).id;
for (let i = 0; i < 3; i++) await api('POST', `/workouts/${first}/sets`, { exercise_id: bench, reps: 5, weight_kg: 80 });
await api('POST', `/workouts/${first}/finish`);

// ── Setting it ──────────────────────────────────────────────────────────
const by = new Date(Date.now() + 120 * 864e5).toISOString().slice(0, 10);
await page.goto(`${BASE}/exercises/${bench}`, { waitUntil: 'networkidle' });
await page.click('#goal-set-trigger');
check('The form opens in place of its button', await page.isVisible('#goal-form') && !(await page.isVisible('#goal-set-trigger')));
await page.click('#goal-form .btn-primary');
check('An empty weight says what is missing', /Enter the weight/.test(await text('#goal-error')));
await page.fill('#goal-input', '100');
await page.fill('#goal-date', by);
await shot('goal-form');
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.click('#goal-form .btn-primary')]);
check('The goal and its date show', /^100 kg by \d+ \w{3}/.test(await text('.goal-what')), await text('.goal-what'));
check('with the next set to aim for', (await text('#goal-aim')) === '82.5 kg × 4', await text('#goal-aim'));
await shot('goal-page');
await page.evaluate(() => toggleUnit());
await page.waitForTimeout(300);
check('In lbs the step is 5 lbs, not a converted 2.5 kg', (await text('#goal-aim')) === '181.4 lbs × 5', await text('#goal-aim'));
check('and the form too', (await page.inputValue('#goal-input')) === '220.5');
await page.evaluate(() => toggleUnit());
await page.waitForTimeout(300);

// ── In the session ──────────────────────────────────────────────────────
const w = (await api('POST', '/workouts', { notes: null })).id;
await page.goto(`${BASE}/workouts/${w}`, { waitUntil: 'networkidle' });
await page.evaluate(id => selectExercise(id, 'Bench Press'), bench);
check('The session shows the goal and offers today’s set', /^Goal 100 kg by \d+ \w{3}( \d{4})?$/.test(await text('#goal-hint')) && (await text('.goal-chip')) === 'Aim for 82.5 kg × 4', await text('#goal-hint'));
await shot('goal-session');
await page.click('.goal-chip');
check('One tap fills it in', (await page.inputValue('#weight-input')) === '82.5' && (await page.inputValue('#reps-input')) === '4');
await page.click('.log-btn');
await page.waitForTimeout(600);
check('Once a set is logged the line names it instead of the chip', !(await page.isVisible('.goal-chip')) && /· today 82\.5 kg × 4$/.test(await text('#goal-hint')), await text('#goal-hint'));
await page.fill('#weight-input', '100');
await page.fill('#reps-input', '1');
await page.click('.log-btn');
await page.waitForTimeout(600);
check('Lifting the goal says so', /Reached$/.test(await text('#goal-hint')), await text('#goal-hint'));
await shot('goal-reached-session');
await page.evaluate(() => { const s = SESSION_SETS[SESSION_SETS.length - 1]; s.weight_kg = 90; renderCurrentSets(); });
check('Correcting the set takes it back', !/Reached/.test(await text('#goal-hint')));
const other = (await api('GET', '/api/exercises')).exercises.find(e => e.name === 'Pull-up').id;
await page.evaluate(id => selectExercise(id, 'Pull-up'), other);
check('Another exercise shows no goal', !(await page.isVisible('#goal-hint')));
await page.goto(`${BASE}/exercises/${other}`, { waitUntil: 'networkidle' });
check('A bodyweight exercise offers none', !(await page.locator('.goal').count()));

// ── Reached, and removing it ────────────────────────────────────────────
await page.goto(`${BASE}/exercises/${bench}`, { waitUntil: 'networkidle' });
check('The page says it is reached', /Goal reached/.test(await text('#goal-card')));
await page.click('#goal-edit-btn');
await page.getByRole('button', { name: 'Remove', exact: true }).click();
await Promise.all([page.waitForNavigation({ waitUntil: 'networkidle' }), page.locator('#confirm-sheet button').last().click()]);
check('Remove takes it away', await page.isVisible('#goal-set-trigger'));

check('No script errors', !errors.length, errors.join('; '));
await browser.close();
console.log(`${results.filter(Boolean).length}/${results.length} passed`);
process.exit(results.every(Boolean) ? 0 : 1);
