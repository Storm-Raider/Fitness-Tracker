import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  // Permanent once the app is first uploaded to a store; free to change until then.
  appId: 'io.github.stormraider.zenkai',
  appName: 'Zenkai',
  webDir: 'dist',
  backgroundColor: '#eef1ec',
  // No server.url on purpose: the screens ship inside the app.
  plugins: { CapacitorSQLite: { iosDatabaseLocation: 'Library/CapacitorDatabase' } },
};
export default config;
