import { App } from '@capacitor/app';
import { openBackend } from './lib/backends';
import { Records } from './lib/records';
import { Sync } from './lib/server';
import { app, closeSheet, draw, sheetOpen } from './ui/app';
import './ui/session';
import './ui/exercises';
import './ui/pages';
import './ui/server';
import './style.css';

async function boot(): Promise<void> {
  const [backend, library] = await Promise.all([openBackend(), fetch('library.json').then(r => r.json())]);
  app.records = await Records.open(backend);
  app.sync = new Sync(app.records, draw);
  app.library = library.exercises;
  app.routines = library.routines;
  draw();
  console.info(`Zenkai ready: ${app.records.everything().length} records`);     // the app builds check for this line
  app.sync.soon(0);
  void App.addListener('resume', () => app.sync.soon(0));
  window.addEventListener('online', () => app.sync.soon(0));
  // Android's back button: close what is open, go back, or leave from Home.
  void App.addListener('backButton', ({ canGoBack }) => {
    if (sheetOpen()) closeSheet();
    else if (canGoBack && location.hash !== '#/home') history.back();
    else void App.exitApp();
  });
}

boot().catch(e => {
  console.error(e);
  // Never start empty over data that couldn't be read: it would look deleted.
  document.getElementById('app')!.textContent = 'Zenkai couldn’t open your training. Nothing was deleted. Close the app and open it again.';
});
