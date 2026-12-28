// The built app against the real website: agree, sign in, train without signal, and find
// the same history on both sides.   npm run build && npm run e2e:server
// Needs the website's Python packages (PYTHON=path/to/python picks the interpreter).
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { mkdtemp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { preview } from 'vite';

const { chromium, devices } = createRequire(import.meta.url)('playwright');
const SITE = 'http://localhost:4181';
const site = spawn(process.env.PYTHON ?? 'python3', ['-m', 'uvicorn', 'app.main:app', '--port', '4181', '--log-level', 'warning'], {
  cwd: new URL('../..', import.meta.url).pathname, stdio: 'inherit',
  env: { ...process.env, DATABASE_PATH: join(await mkdtemp(join(tmpdir(), 'zenkai-')), 'fitness.db'),
         BACKUP_DIR: await mkdtemp(join(tmpdir(), 'zenkai-backups-')),
         APP_SECRET: 'e'.repeat(32), ADMIN_USERNAME: 'sam', ADMIN_PASSWORD: 'a-long-password' },
});
const app = await preview({ preview: { port: 4180, strictPort: true } });
// The app's own requests don't go through the web view, so its rules about other sites don't apply there.
const browser = await chromium.launch({ args: ['--disable-web-security'] });
let failed = 0;
const check = (name, ok, detail = '') => { if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : `  — ${detail}`}`); };
const errors = [];

async function phone() {
  const ctx = await browser.newContext({ ...devices['iPhone 13'] });
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('http://localhost:4180/');
  return { ctx, page, text: () => page.innerText('main'), press: name => page.getByRole('button', { name, exact: true }).click() };
}
const shot = async (page, name) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png`, fullPage: true }); };
async function signIn(p) {
  await p.page.locator('.choice', { hasText: 'On Zenkai’s server' }).click();
  await p.page.getByRole('heading', { name: 'Before you agree' }).waitFor();
  await p.page.getByLabel('Server address').fill(SITE);
  await p.page.getByLabel('Username').fill('sam');
  await p.page.getByLabel('Password').fill('a-long-password');
}
const synced = p => p.page.getByText('Your training is on the server too.').waitFor();

try {
  for (let i = 0; ; i++) {
    if (await fetch(`${SITE}/health`).then(r => r.ok, () => false)) break;
    if (i > 100) throw new Error('the website didn’t start');
    await new Promise(r => setTimeout(r, 200));
  }
  const a = await phone();
  await shot(a.page, 'welcome');
  await signIn(a);
  await a.press('Agree and sign in');
  check('Nothing happens without agreeing', (await a.text()).includes('Tick the box to agree first'));
  await a.page.getByLabel(/I agree/).check();
  await shot(a.page, 'agree');
  const small = await a.page.evaluate(() => [...document.querySelectorAll('button, .button, input:not([type=checkbox]), .tick, p > a')]
    .filter(e => e.getBoundingClientRect().height < 44).map(e => e.outerHTML.slice(0, 80)));
  check('Everything to press is big enough', !small.length, small.join());
  await a.page.getByLabel('Password').fill('wrong');
  await a.press('Agree and sign in');
  await a.page.getByText('don’t match').waitFor();
  await a.page.getByLabel('Password').fill('a-long-password');
  await a.press('Agree and sign in');
  await synced(a);

  await a.ctx.setOffline(true);
  await a.page.locator('button.row', { hasText: 'Full Body' }).first().click();
  await a.page.getByLabel('kg', { exact: true }).fill('100');
  await a.page.getByLabel('Reps').fill('5');
  await a.press('Log set');
  await a.press('Finish');
  await a.page.locator('.sheet').getByRole('button', { name: 'Finish', exact: true }).click();
  await a.page.waitForTimeout(2500);
  check('A session without signal is saved', (await a.text()).includes('100 kg × 5'), await a.text());
  await a.ctx.setOffline(false);
  await a.page.evaluate(() => window.dispatchEvent(new Event('online')));

  const web = await (await browser.newContext()).newPage();
  await web.goto(`${SITE}/login`);
  await web.fill('[name=username]', 'sam');
  await web.fill('[name=password]', 'a-long-password');
  await web.locator('form button[type=submit]').click();
  await web.waitForURL(u => !u.pathname.includes('login'));
  let href = null;
  for (let i = 0; i < 20 && !href; i++) {
    await web.goto(`${SITE}/workouts`);
    href = await web.evaluate(() => document.body.innerHTML.match(/\/workouts\/\d+/)?.[0] ?? null);
    if (!href) await web.waitForTimeout(300);
  }
  check('It reaches the website once there is signal', !!href && (await web.innerText('body')).includes('Back Squat'));

  const status = await web.evaluate(async url => {
    const page = await (await fetch(url)).text(), set = page.match(/id="set-(\d+)"/)?.[1];
    return (await fetch(`${url}/sets/${set}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reps: 6, weight_kg: 102.5 }) })).status;
  }, href);
  check('The website can correct it', status === 200, String(status));
  await a.page.goto('http://localhost:4180/#/settings');
  await a.press('Sync now');
  await a.page.getByText('Last synced').waitFor();
  await shot(a.page, 'settings-server');
  await a.page.goto('http://localhost:4180/#/sessions');
  await a.page.locator('a.row').first().click();
  await a.page.getByRole('heading', { name: 'Back Squat' }).waitFor();
  check('The correction reaches the phone', (await a.text()).includes('102.5 kg × 6'), await a.text());

  const b = await phone();
  await signIn(b);
  await b.page.getByLabel(/I agree/).check();
  await b.press('Agree and sign in');
  await synced(b);
  check('A new phone gets the history back', (await b.text()).includes('Full Body'), await b.text());

  await b.page.goto('http://localhost:4180/#/settings');
  await b.press('Stop using the server');
  await b.press('Stop');
  await b.page.getByText('Zenkai doesn’t send it anywhere').waitFor();
  await b.page.goto('http://localhost:4180/#/sessions');
  check('Stopping keeps the training on the phone', (await b.text()).includes('Full Body'));
  await b.page.goto('http://localhost:4180/#/settings');
  await b.press('Delete everything');
  await b.page.locator('.sheet').getByRole('button', { name: 'Delete everything' }).click();
  await b.page.getByText('Where should your training be saved?').waitFor();
  await a.page.goto('http://localhost:4180/#/settings');
  await a.press('Sync now');
  await a.page.waitForTimeout(500);
  await a.page.goto('http://localhost:4180/#/sessions');
  check('Clearing one phone leaves the other alone', (await a.text()).includes('Full Body'));
  check('No script errors', !errors.length, errors.join('; '));
} catch (e) { failed++; console.error(e); } finally {
  await browser.close(); await app.close(); site.kill();
}
console.log(failed ? `\n${failed} failed` : '\nAll passed');
process.exit(failed ? 1 : 0);
