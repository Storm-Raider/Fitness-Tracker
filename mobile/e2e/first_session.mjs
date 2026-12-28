// The built app in a phone-sized browser: choose storage, log a session, come back to it.
//   npm run build && npm run e2e      (SHOTS=dir also saves screenshots)
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { preview } from 'vite';

const { chromium, devices } = createRequire(import.meta.url)('playwright');
const server = await preview({ preview: { port: 4179, strictPort: true } });
const BASE = 'http://localhost:4179/';
const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['iPhone 13'], acceptDownloads: true });
const page = await ctx.newPage();
const errors = [];
page.on('pageerror', e => errors.push(e.message));
page.on('console', m => m.type() === 'error' && errors.push(m.text()));

let failed = 0;
const check = (name, ok, detail = '') => { if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : `  — ${detail}`}`); };
const shot = async name => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }); };
const text = () => page.innerText('main');
const button = name => page.getByRole('button', { name, exact: true });
const log = async (w, n) => { await page.getByLabel(/^(Added )?(kg|lbs)$/).fill(w); await page.getByLabel(/Reps|Seconds/).fill(n); await button('Log set').click(); };

try {
  await page.goto(BASE);
  await page.getByText('Where should your training be saved?').waitFor();
  await shot('welcome');
  check('Your own cloud is shown, and can’t be picked yet', await page.locator('.choice', { hasText: 'your own cloud' }).isDisabled());
  await page.locator('.choice').first().click();
  await shot('home');

  await page.locator('button.row', { hasText: 'Full Body' }).first().click();
  await page.getByRole('heading', { name: 'Back Squat' }).waitFor();
  await log('100', '5');
  check('A logged set shows', (await text()).includes('100 kg × 5'), await text());
  check('The next set is filled in', await page.getByLabel('kg', { exact: true }).inputValue() === '100');
  check('The rest starts', await page.locator('.rest').isVisible());
  await page.getByLabel('kg', { exact: true }).fill('1');
  await page.waitForTimeout(1300);
  check('The ticking clock leaves what you type alone', await page.getByLabel('kg', { exact: true }).inputValue() === '1');
  await log('102,5', '3');
  check('A heavier set is a record', await page.locator('mark').count() === 1);
  await button('Warm-up').click();
  await log('60', '5');
  await button('Warm-up').click();
  check('A warm-up isn’t counted', (await text()).includes('2 sets'), await text());
  await shot('session');

  await page.reload();
  check('A session survives closing the app', (await text()).includes('102.5 kg × 3'), await text());
  await page.locator('button.set').first().click();
  await page.locator('.sheet').getByLabel('Reps').fill('6');
  await button('Save').click();
  check('A set can be corrected', (await text()).includes('100 kg × 6'), await text());

  await page.getByRole('button', { name: '+ Add' }).click();
  await page.getByLabel('Search').fill('pull-up');
  await page.locator('.sheet button.row').first().click();
  check('An exercise can be added', (await page.locator('.chip').allInnerTexts()).some(t => /pull-up/i.test(t)));
  await log('', '8');
  check('Bodyweight needs no weight', (await text()).includes('BW × 8'), await text());
  await button('Finish').click();
  await page.locator('.sheet').getByRole('button', { name: 'Finish' }).click();
  await button('Repeat this session').waitFor();
  check('Finishing opens the summary', (await text()).includes('3 sets'), await text());
  await shot('summary');

  await page.goto(`${BASE}#/exercise/Back%20Squat`);
  await page.getByText('Estimated 1 rep max').waitFor();
  check('The record is on the exercise page', (await text()).includes('102.5 kg × 3'));
  check('Its photos load', await page.locator('.photos img').first().evaluate(async i => { await i.decode(); return i.naturalWidth > 0; }));
  await shot('exercise');

  await page.goto(`${BASE}#/settings`);
  await shot('settings');
  const download = page.waitForEvent('download');
  await button('Save a backup file').click();
  const file = await (await download).path();
  await button('Delete everything').click();
  await page.locator('.sheet').getByRole('button', { name: 'Delete everything' }).click();
  await page.getByText('Where should your training be saved?').waitFor();
  await page.reload();
  check('Deleting everything deletes it', await page.getByText('Where should').isVisible());
  await page.locator('.choice').first().click();
  await page.goto(`${BASE}#/settings`);
  await page.setInputFiles('input[type=file]', { name: 'b.json', mimeType: 'application/json', buffer: await readFile(file) });
  await page.getByText('Backup added').waitFor();
  await page.goto(`${BASE}#/sessions`);
  check('A backup brings the session back', (await text()).includes('Full Body'), await text());

  await page.setViewportSize({ width: 320, height: 640 });
  for (const p of ['home', 'sessions', 'exercises', 'settings', 'exercise/Back%20Squat']) {
    await page.goto(`${BASE}#/${p}`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth);
    check(`${p} fits a 320 px screen`, wide <= 320, `${wide} px`);
    const small = await page.evaluate(() => [...document.querySelectorAll('button, a, input:not([type=file])')]
      .filter(e => { const r = e.getBoundingClientRect(); return r.width && r.height < 43.5; }).map(e => e.innerText || e.tagName));
    check(`${p}: everything to tap is at least 44 px tall`, !small.length, small.join(', '));
  }
  check('No script errors', !errors.length, errors.join(' | '));
} catch (e) {
  failed++; console.error(e.message); await shot('failure');
}
await browser.close();
await server.close();
process.exit(failed ? 1 : 0);
