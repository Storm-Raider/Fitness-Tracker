// Browser checks for the "Machine taken?" swap on the session screen.
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/swap.test.mjs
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
const [BENCH, ROW, LEGEXT, DBENCH] = ['Bench Press', 'Barbell Row', 'Leg Extension', 'Dumbbell Bench Press'];
const start = async (query = '') => {
  const id = (await api('POST', '/workouts', { notes: null })).id;
  await page.goto(`${BASE}/workouts/${id}${query}`, { waitUntil: 'networkidle' });
  return id;
};
const select = name => page.evaluate(([id, n]) => selectExercise(id, n), [idOf(name), name]);
const current = () => page.textContent('#hero-name');
const log = async (kg, reps) => {
  if (kg != null) { await page.fill('#weight-input', String(kg)); await page.fill('#reps-input', String(reps)); }
  await page.click('.log-btn');
  await page.waitForTimeout(450);
};
const strip = async () => (await page.locator('.strip-chip:not(.is-add)').evaluateAll(c => c.map(x =>
  x.querySelector('.sc-name').textContent + ' ' + (x.querySelector('.sc-n')?.textContent || '')).map(x => x.trim()))).join();
const open = async () => { await page.click('#swap-btn'); await page.waitForTimeout(400); };
const choices = () => page.locator('#routine-chips .pick-item').evaluateAll(b => b.map(x => x.dataset.name));
const choose = async name => { await page.locator(`#routine-chips .pick-item[data-name="${name}"]`).click(); await page.waitForTimeout(400); };
const undo = async () => { await page.click('#swap-toast .undo-toast-btn'); await page.waitForTimeout(100); };

// ── What is offered ─────────────────────────────────────────────────────
await start();
check('No swap before an exercise is picked', !(await page.isVisible('#swap-btn')));
const offered = {};
for (const name of [BENCH, 'Lat Pulldown', LEGEXT, 'Leg Curl', 'Leg Press', 'Calf Raise', 'Lateral Raise', 'Cable Curl',
                    'Tricep Pushdown', 'Cable Crunch', 'Pec Deck', 'Adductor Machine', 'Cable Row', 'Plank', 'Overhead Press', 'Wrist Curl']) {
  offered[name] = await page.evaluate(id => swapChoices(id).map(e => ({ name: e.name, eq: e.equipment, mv: e.movement, time: e.is_time })), idOf(name));
  if (process.env.VERBOSE) console.log(`${name}: ${offered[name].map(o => `${o.name} [${o.eq}]`).join(', ')}`);
}
check("Every one of them has alternatives, at most eight and never itself", Object.entries(offered).every(([n, o]) => o.length >= 1 && o.length <= 8 && !o.some(x => x.name === n)),
      Object.entries(offered).map(([n, o]) => `${n} ${o.length}`).join(', '));
check('Bench Press: other presses, and not on a barbell first', offered[BENCH].every(o => o.mv === 'chest:press') && offered[BENCH][0].eq !== 'Barbell', offered[BENCH][0].name);
check('Leg Extension: quads, not a leg curl or a calf raise', offered[LEGEXT].slice(0, 5).every(o => o.mv.startsWith('quads:')), offered[LEGEXT].map(o => o.name).join());
check('A hold is swapped for a hold', offered.Plank.every(o => o.time));

// ── In a routine, mid-exercise ──────────────────────────────────────────
const routine = (await api('POST', '/routines', { name: 'Swaps', exercise_ids: [BENCH, ROW, LEGEXT].map(idOf) })).id;
const plan = async () => {
  await page.evaluate(() => {
    _sessionRoutine.exercises.forEach((e, i) => { e.target = { sets: 3 + (i === 1), reps: '8', rest_sec: 90, load_kg: 60, note: 'Elbows in' }; });
    renderStrip();
  });
};
await start(`?routine=${routine}`);
await plan();
await open();
const first = await choices();
check('One tap lists them, without filters', first.length >= 4 && !(await page.isVisible('.filter-row')), first.join());
check('Nothing from this session is offered', !first.includes(BENCH) && !first.includes(ROW));
await shot('swap-list');
await page.fill('#exercise-input', 'curl');
check('Any other exercise can be searched for', await page.locator('#exercise-dropdown .pick-item').count() > 3);
await page.fill('#exercise-input', '');
await choose(DBENCH);
check('Not started: the other one takes its place', (await strip()) === `${DBENCH} 0/3,${ROW} 0/4,${LEGEXT} 0/3` && (await current()) === DBENCH, await strip());
check('with the plan\'s sets and rest, not its weight or cues', /^3 × 8 · 90 s rest$/.test((await page.textContent('#target-text')).trim())
      && !(await page.isVisible('#target-cue')), await page.textContent('#target-text'));
await shot('swapped');
await undo();
check('Undo puts it back', (await strip()) === `${BENCH} 0/3,${ROW} 0/4,${LEGEXT} 0/3` && (await current()) === BENCH, await strip());

await log(60, 8);
await page.evaluate(() => { RestAlert.start = a => { window.__alert = a.body; }; });
await ctx.setOffline(true);
await open();
await choose(DBENCH);
check('After one set, without signal: it takes over the sets left', (await strip()) === `${BENCH} 1/1,${DBENCH} 0/2,${ROW} 0/4,${LEGEXT} 0/3`, await strip());
check('The rest goes on and names the new exercise', await page.isVisible('#rest-timer') && (await page.evaluate(() => window.__alert)) === `Next set: ${DBENCH}`);
await log(24, 10);
await ctx.setOffline(false);
await page.evaluate(() => SetQueue.sync());
await page.reload({ waitUntil: 'networkidle' });
await plan();
check('The swap survives a reload', (await strip()) === `${BENCH} 1/1,${DBENCH} 1/2,${ROW} 0/4,${LEGEXT} 0/3`, await strip());
check('Next is the plan\'s next exercise', (await page.textContent('#next-ex-label')) === `Next: ${ROW}`);
await open();
check('The planned one is offered first, to go back to', (await choices())[0] === BENCH && /^Your plan/.test(await page.textContent('#routine-chips .pi-note')), await page.textContent('#routine-chips .pi-note'));
await choose(BENCH);
check('and going back gives it its sets back', (await strip()) === `${BENCH} 1/3,${ROW} 0/4,${LEGEXT} 0/3,${DBENCH} 1` && (await current()) === BENCH, await strip());

// ── In a superset ───────────────────────────────────────────────────────
await start(`?routine=${routine}`);
await plan();
await page.evaluate(([id, n]) => { selectExercise(id, n); }, [idOf(BENCH), BENCH]);
await page.evaluate(([id, n]) => _pairWith(id, n), [idOf(ROW), ROW]);
await log(60, 8);
await log(80, 8);
await open();
await choose(DBENCH);
const hint = () => page.textContent('#warm-hint');
check('The partner stays, in the same round', /^No rest .* Barbell Row/.test(await hint()), await hint());
await log(24, 10);
check('and the pair goes on', (await current()) === ROW && /^Rest after this set, then Dumbbell Bench Press/.test(await hint()), await hint());
await page.evaluate(() => SetQueue.sync());
await start(`?routine=${routine}`);
check('Next time the routine is as it was, superset included', (await strip()) === `${BENCH},${ROW},${LEGEXT}`
      && await page.evaluate(() => _pairs[0].names.join()) === `${BENCH},${ROW}`, await strip());
const saved = (await api('GET', '/routines')).find(r => r.id === routine).exercises.map(e => e.name).join();
check('and the saved routine never changed', saved === `${BENCH},${ROW},${LEGEXT}`, saved);

// ── Without a plan ──────────────────────────────────────────────────────
await start();
await select(BENCH);
await open();
check('What you did before shows its last weight', /last time 24 kg × 10/.test(await page.textContent(`#routine-chips [data-name="${DBENCH}"] .pi-note`)));
await choose(DBENCH);
check('It fills in', (await strip()) === DBENCH && (await page.inputValue('#weight-input')) === '24', await strip());
await page.click('.ex-hero-btns [aria-label="Change exercise"]');
await page.waitForTimeout(400);
check('The normal picker has its filters again', await page.isVisible('.filter-row') && (await page.textContent('#picker-title')) === 'Choose exercise');
await page.click('#ex-picker .picker-close');
await page.waitForTimeout(400);

await page.setViewportSize({ width: 320, height: 700 });
check('Fits a small phone', await page.evaluate(() => document.documentElement.scrollWidth <= 320));

check('No script errors', !errors.length, errors.join('; '));
await browser.close();
console.log(`${results.filter(Boolean).length}/${results.length} passed`);
process.exit(results.every(Boolean) ? 0 : 1);
