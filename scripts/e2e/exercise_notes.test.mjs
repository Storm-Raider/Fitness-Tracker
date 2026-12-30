// Browser checks for notes that stay with an exercise: the exercise page, the
// session screen, and without signal.
//   scripts/e2e/serve.sh &            # throwaway server on :8765
//   node scripts/e2e/exercise_notes.test.mjs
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
const noteText = async () => (await page.locator('.xnote-text').count()) ? page.locator('.xnote-text').innerText() : '';
const waiting = () => page.evaluate(() => Object.keys(localStorage).some(k => k.startsWith('zenkai_unsent_notes_')));
const sent = () => page.waitForFunction(() => !Object.keys(localStorage).some(k => k.startsWith('zenkai_unsent_notes_')));

await page.goto(BASE + '/login');
await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 15000 }).catch(() => {});
await page.fill('input[name=username]', 'e2eadmin');
await page.fill('input[name=password]', 'e2e-admin-password-123');
await Promise.all([page.waitForNavigation(), page.click('button[type=submit]')]);

const api = (method, path, body) => page.evaluate(async ([m, p, b]) => (await fetch(p, {
  method: m, headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
  body: b ? JSON.stringify(b) : undefined })).json().catch(() => null), [method, path, body]);
const lib = await api('GET', '/api/exercises');
const idOf = name => lib.exercises.find(e => e.name === name).id;
const bench = idOf('Bench Press'), pull = idOf('Pull-up');
const serverNote = async id => (await api('GET', '/api/exercises')).notes[String(id)];
const pick = (id, name) => page.evaluate(([i, n]) => selectExercise(i, n), [id, name]);

// ── In a session ────────────────────────────────────────────────────────
const w1 = (await api('POST', '/workouts', { notes: null })).id;
await page.goto(`${BASE}/workouts/${w1}`, { waitUntil: 'networkidle' });
check('No exercise, no note', !(await page.isVisible('#ex-note')));
await pick(bench, 'Bench Press');
await shot('note-empty-session');
await page.click('.xnote-add');
check('The field takes the focus', await page.evaluate(() => document.activeElement.id === 'ex-note-field'));
await shot('note-editing-session');
await page.fill('#ex-note-field', 'Seat 4, narrow grip');
await page.click('.xnote-form .btn-primary');
await sent();
check('Saving shows it and sends it', (await noteText()) === 'Seat 4, narrow grip' && (await serverNote(bench)) === 'Seat 4, narrow grip');
await page.fill('#weight-input', '80'); await page.fill('#reps-input', '5');
await page.click('.log-btn');
await page.waitForTimeout(600);
check('It stays after a set', (await noteText()) === 'Seat 4, narrow grip');
await shot('note-session');
await page.getByRole('button', { name: 'Edit your note' }).click();
await page.fill('#ex-note-field', 'nonsense');
await page.click('.xnote-form .btn-ghost');
check('Cancel puts it back', (await noteText()) === 'Seat 4, narrow grip');
await page.getByRole('button', { name: 'Edit your note' }).click();
await page.fill('#ex-note-field', 'Seat 5, narrow grip');
await pick(pull, 'Pull-up');
await sent();
check('Another exercise has its own note, and the open edit is kept', !(await noteText()) && (await serverNote(bench)) === 'Seat 5, narrow grip' && !(await serverNote(pull)));
await api('POST', `/workouts/${w1}/finish`);

// ── The next time, and the exercise page ────────────────────────────────
const w2 = (await api('POST', '/workouts', { notes: null })).id;
await page.goto(`${BASE}/workouts/${w2}`, { waitUntil: 'networkidle' });
await pick(bench, 'Bench Press');
check('It is there in the next session', (await noteText()) === 'Seat 5, narrow grip');
await page.goto(`${BASE}/exercises/${bench}`, { waitUntil: 'networkidle' });
check('and on the exercise page', (await noteText()) === 'Seat 5, narrow grip');
await shot('note-page');
await page.getByRole('button', { name: 'Edit your note' }).click();
await page.fill('#ex-note-field', '<b>Seat 6</b>\nelbows in');
await page.goto(`${BASE}/workouts/${w2}`, { waitUntil: 'networkidle' });
await pick(bench, 'Bench Press');
await sent();
check('Leaving the page mid-edit keeps the text, shown as typed', (await noteText()) === '<b>Seat 6</b>\nelbows in' && (await serverNote(bench)) === '<b>Seat 6</b>\nelbows in', JSON.stringify([await noteText(), await serverNote(bench)]));

// ── Without signal ──────────────────────────────────────────────────────
await page.waitForTimeout(1500);              // the offline copies of this page
await ctx.setOffline(true);
await page.getByRole('button', { name: 'Edit your note' }).click();
await page.fill('#ex-note-field', 'Seat 7');
await page.click('.xnote-form .btn-primary');
await page.waitForFunction(() => /Kept on this phone/.test(document.getElementById('ex-note').innerText));
check('Offline it is kept on the phone and says so', (await noteText()) === 'Seat 7' && await waiting());
await shot('note-offline');
await page.reload();
await page.waitForFunction(() => exercises.length > 0);
await pick(bench, 'Bench Press');
check('Reopened offline it is still there', (await noteText()) === 'Seat 7');
await ctx.setOffline(false);
await page.evaluate(() => window.dispatchEvent(new Event('online')));
await sent();
await page.waitForTimeout(500);
check('With signal it uploads and the line goes', (await serverNote(bench)) === 'Seat 7' && !/Kept on this phone/.test(await page.locator('#ex-note').innerText()));
await page.waitForTimeout(1000);
await ctx.setOffline(true);
await page.reload();
await page.waitForFunction(() => exercises.length > 0);
await pick(bench, 'Bench Press');
check('A note already uploaded shows offline too', (await noteText()) === 'Seat 7', await noteText());
await ctx.setOffline(false);

// ── Removing it ─────────────────────────────────────────────────────────
await page.goto(`${BASE}/exercises/${bench}`, { waitUntil: 'networkidle' });
await page.getByRole('button', { name: 'Edit your note' }).click();
await page.fill('#ex-note-field', '');
await page.click('.xnote-form .btn-primary');
await sent();
check('Emptying it removes it', await page.isVisible('.xnote-add') && !(await serverNote(bench)));
await shot('note-page-empty');

check('No script errors', !errors.length, errors.join('; '));
await browser.close();
console.log(`${results.filter(Boolean).length}/${results.length} passed`);
process.exit(results.every(Boolean) ? 0 : 1);
