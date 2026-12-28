# Zenkai for iPhone and Android

The store app. Its screens are inside the app and training is saved on the phone, so it needs no server and no account. It is separate from the website in `app/`: changing one doesn't change the other. They share the exercise library, the routines and the photos, copied from `app/` by `scripts/prepare_data.py`.

**Where training is saved** is asked on first launch. "On this phone" works. "In your own cloud" (iCloud or Google Drive) is shown but not built yet.

## Working on it

Needs Node 24 and Python 3.

```bash
npm ci
npm run dev            # in a browser, saved in the browser's own storage
npm test               # rules, storage (against real SQLite), backup files
npm run build && npm run e2e    # a whole session in a phone-sized browser (needs playwright)
npm run sync           # copy the build into ios/ and android/
```

Then `npx cap open android` (Android Studio) or `npx cap open ios` (Xcode on a Mac). Without either, the **Phone app** workflow on GitHub builds both on every pull request, starts them on a simulated phone, and keeps an Android test version (`zenkai-android-test`) to install.

## How it is put together

- `src/lib/model.ts`: sessions, sets, records, units. No storage, no screen.
- `src/lib/records.ts`: everything is a record with a time stamp, and a deletion is a record too. `merge()` decides which version wins; backup files use it now and the cloud will use it next.
- `src/lib/backends.ts`: SQLite in the app, IndexedDB in a browser.
- `src/ui/`: the screens (lit-html), in the style of `../DESIGN.md`.

## Before a store upload

- `appId` in `capacitor.config.ts` is permanent after the first upload.
- The icon is scaled up from the website's 512 px one; Apple wants a sharp 1024 px original.
- Check the rest alert on a real Android phone: Android may deliver it late while the phone sleeps.
