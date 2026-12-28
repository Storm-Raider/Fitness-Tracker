// Agreeing to Zenkai's server, signing in to it, and how it is going.
import { html, nothing } from 'lit-html';
import { dayText, localDay } from '../lib/model';
import { address, connect, SERVER, type Link } from '../lib/server';
import { app, ask, draw, go, say, screen } from './app';

const form = { url: '', username: '', password: '', agreed: false, busy: false, problem: '' };
const typed = (key: 'url' | 'username' | 'password') => (e: Event) => { form[key] = (e.target as HTMLInputElement).value; };

async function signIn(e: Event): Promise<void> {
  e.preventDefault();
  if (form.busy) return;
  const url = SERVER || app.sync.link?.url || address(form.url);
  form.problem = !url ? 'Enter the server’s address. It starts with https://'
    : !form.username.trim() || !form.password ? 'Enter your username and password.'
    : !form.agreed ? 'Tick the box to agree first.' : '';
  if (form.problem || !url) return draw();
  form.busy = true;
  draw();
  try {
    const link = await connect(url, form.username.trim(), form.password);
    await app.sync.start(link);
    Object.assign(form, { password: '', agreed: false });
    go('home');
    say(await app.sync.now() ? 'Your training is on the server too.' : 'Signed in. Your training goes to the server when there is signal.');
  } catch (err) {
    form.problem = (err as Error).message;
  } finally {
    form.busy = false;
    draw();
  }
}

screen('server', () => html`<p><a href=${app.records.get('setting', 'storage') ? '#/settings' : '#/welcome'}>‹ Back</a></p>
  <h1>On Zenkai’s server</h1>
  <p>Everything is saved on this phone first, then copied to the server when there is signal. A new phone gets it back, and you can see it on the Zenkai website.</p>
  <h2>Before you agree</h2>
  <ul>
    <li>The server is a small computer run by the person who makes Zenkai, not by a company.</li>
    <li>It keeps your sessions (exercises, weights, reps and times), exercises you add, your username and your email address.</li>
    <li>The person who runs it is able to read what is on it. Other members can’t see your sessions, but they can see the names of exercises you add.</li>
    <li>You can stop whenever you like, and delete your account with everything in it from Settings. Copies in the server’s backups go when those are overwritten.</li>
  </ul>
  <form @submit=${signIn} novalidate>
    <label class="tick"><input type="checkbox" .checked=${form.agreed}
      @change=${(e: Event) => { form.agreed = (e.target as HTMLInputElement).checked; form.problem = ''; draw(); }}>
      <span>I agree to my training being kept on this server</span></label>
    ${SERVER || app.sync.link ? nothing : html`<label>Server address<input type="url" inputmode="url" autocapitalize="none" autocomplete="off"
      placeholder="https://" .value=${form.url} @input=${typed('url')}></label>`}
    <label>Username<input autocapitalize="none" autocorrect="off" autocomplete="username" .value=${form.username} @input=${typed('username')}></label>
    <label>Password<input type="password" autocomplete="current-password" .value=${form.password} @input=${typed('password')}></label>
    ${form.problem ? html`<p role="alert"><b>${form.problem}</b></p>` : nothing}
    <button class="primary wide" ?disabled=${form.busy}>${form.busy ? 'Signing in…' : 'Agree and sign in'}</button>
  </form>
  <p class="meta end">Accounts are by invite. If you have an invite link, open it in your browser to make your account, then sign in here.</p>`);

const when = (ms: number) =>
  `${dayText(localDay(ms))}, ${new Date(ms).toLocaleTimeString('en', { hour: 'numeric', minute: '2-digit' })}`;

export function serverSettings(link: Link) {
  return html`<p>Saved on this phone, and on Zenkai’s server as <b>${link.username}</b>.</p>
    <p class="meta">${app.sync.busy ? 'Syncing…'
      : link.signedOut ? 'You’re signed out, so new sessions stay on this phone.'
      : link.syncedAt ? `Last synced: ${when(link.syncedAt)}` : 'Not synced yet. It happens when there is signal.'}</p>
    ${link.refused ? html`<p>${link.refused === 1 ? 'One entry' : `${link.refused} entries`} couldn’t be kept on the server, probably because of an unusual number. ${link.refused === 1 ? 'It is' : 'They are'} still on this phone.</p>` : nothing}
    <div class="stack gap">
      ${link.signedOut ? html`<a class="button primary" href="#/server">Sign in again</a>`
        : html`<button ?disabled=${app.sync.busy} @click=${async () => {
            if (!await app.sync.now() && !app.sync.link?.signedOut) say('Couldn’t reach the server. It tries again by itself.');
          }}>Sync now</button>`}
      <button @click=${() => ask('Stop using the server? Your training stays on this phone, and a copy stays on the server until you delete your account there.', 'Stop', () => {
        app.sync.stop().then(draw, e => { console.error(e); say('Couldn’t save that to this phone. Try again.'); });
      }, false)}>Stop using the server</button>
      <a class="button danger" target="_blank" rel="noopener"
        href=${`${link.url}/delete-account?username=${encodeURIComponent(link.username)}`}>Delete my account on the server</a>
    </div>`;
}
