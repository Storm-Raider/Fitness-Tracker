# Zenkai for iPhone and Android

The store app. Its screens are inside the app and training is saved on the phone, so it needs no server and no account unless someone asks for one. It is separate from the website in `app/`: changing one doesn't change the other. They share the exercise library, the routines and the photos, copied from `app/` by `scripts/prepare_data.py`.

**Where training is saved** is asked on first launch:

- **On this phone.** Nothing leaves it.
- **On Zenkai's server.** For people with an account on the website (accounts are by invite) who agree to it being kept there. The phone still saves first; `src/lib/server.ts` and `app/utils/phone_sync.py` keep both sides the same, so a session logged in the app is a workout on the website and the other way round. Sessions still going, cardio and the weight unit aren't synced.
- **In your own cloud** (iCloud or Google Drive) is shown but not built yet.

The server's address is built in with `VITE_ZENKAI_SERVER=https://… npm run sync` (on GitHub: the repository variable `ZENKAI_SERVER`). Without it, the app asks for the address. Phones must be able to reach it over https from anywhere: a Tailscale-only address works just for people on that tailnet.

## Working on it

Needs Node 24 and Python 3.

```bash
npm ci
npm run dev            # in a browser, saved in the browser's own storage
npm test               # rules, storage (against real SQLite), backup files
npm run build && npm run e2e    # a whole session in a phone-sized browser (needs playwright)
npm run build && npm run e2e:server   # the app against the real website (needs its Python packages)
npm run sync           # copy the build into ios/ and android/
```

Then `npx cap open android` (Android Studio) or `npx cap open ios` (Xcode on a Mac). Without either, the **Phone app** workflow on GitHub builds both on every pull request, starts them on a simulated phone, and keeps an Android test version (`zenkai-android-test`) to install.

## How it is put together

- `src/lib/model.ts`: sessions, sets, records, units. No storage, no screen.
- `src/lib/records.ts`: everything is a record with a time stamp, and a deletion is a record too. `merge()` decides which version wins, for the server and for backup files; the cloud will use it next.
- `src/lib/backends.ts`: SQLite in the app, IndexedDB in a browser.
- `src/ui/`: the screens (lit-html), in the style of `../DESIGN.md`.

## Before a store upload

- `appId` in `capacitor.config.ts` is permanent after the first upload.
- The icon is scaled up from the website's 512 px one; Apple wants a sharp 1024 px original.
- Check the rest alert on a real Android phone: Android may deliver it late while the phone sleeps.
