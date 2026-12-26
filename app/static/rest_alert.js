// Rest alerts: a notification when a rest ends while the phone is locked.
//
// iOS pauses the page when the screen locks, so the server sends the alert
// (app/routes/rest_alert.py). The page tells it when a rest starts, changes or is
// skipped. In the last seconds a page that is on screen withdraws the alert,
// because it beeps itself. Being subscribed to push on this device is the setting:
// there is nothing else to keep in step.
window.RestAlert = (function () {
  const QUIET_S = 3;            // on screen this close to the end: the beep does it
  const RETRY_MS = 5000;
  let sub = null;               // this device's push subscription, once known
  let want = null;              // {endsAt, title, body, path}: the rest that is running
  let held = false;             // the server has, or may have, an alert waiting
  let confirmed = false;        // it said so
  let retry = null;
  let seq = 0;

  const supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const standalone = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
  const isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

  const ready = (async () => {
    if (!supported || Notification.permission !== 'granted') return;
    try {
      const reg = await navigator.serviceWorker.getRegistration();
      sub = reg ? await reg.pushManager.getSubscription() : null;
    } catch (e) {}
  })();

  function nextSeq() { return (seq = Math.max(seq + 1, Date.now())); }
  function b64(buf) {
    return btoa(String.fromCharCode(...new Uint8Array(buf)))
      .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function bytes(text) {
    return Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  }

  // keepalive: the request still goes out if the phone locks right after the tap.
  async function post(path, body) {
    const r = await fetch(path, {
      method: 'POST', keepalive: true,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    if (r.redirected) throw new Error('signed out');
    return r;
  }

  async function schedule(alert) {
    const r = await post('/api/rest-alert', {
      endpoint: sub.endpoint, seq: nextSeq(),
      p256dh: b64(sub.getKey('p256dh')), auth: b64(sub.getKey('auth')),
      key: b64(sub.options.applicationServerKey),
      seconds: Math.max(0, (alert.endsAt - Date.now()) / 1000),
      title: alert.title, body: alert.body, path: alert.path,
    });
    if (r.status === 410) await off();   // the subscription is dead: Settings offers it again
    return r;
  }

  async function sendWanted() {
    clearTimeout(retry);
    const mine = want;
    if (!sub || !mine || mine.endsAt <= Date.now()) return;
    held = true;                         // even a failed request may have arrived
    confirmed = false;
    let ok = false;
    try {
      const r = await schedule(mine);
      ok = r.ok || r.status < 500;       // a refusal won't change by asking again
    } catch (e) {}
    if (want !== mine) return;
    confirmed = ok && held;
    // No signal: keep trying while this rest runs.
    if (!ok) retry = setTimeout(sendWanted, RETRY_MS);
  }

  function withdraw() {
    clearTimeout(retry);
    if (!sub || !held) return;
    held = confirmed = false;
    post('/api/rest-alert/cancel', {endpoint: sub.endpoint, seq: nextSeq()}).catch(() => {});
  }

  // A rest started or changed.
  function start(alert) {
    want = alert;
    ready.then(() => { if (want === alert) sendWanted(); });
  }
  // Skipped, or the session is finished.
  function stop() { want = null; withdraw(); }
  // Every tick of the countdown.
  function tick(secondsLeft) {
    if (want && held && secondsLeft <= QUIET_S && !document.hidden) withdraw();
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (want && !confirmed) sendWanted();   // withdrawn in the last seconds, or never got through
    } else clearShown();
  });

  // Back in the app: the notification has done its job.
  async function clearShown() {
    if (!sub) return;
    try {
      const reg = await navigator.serviceWorker.getRegistration();
      (await reg.getNotifications({tag: 'rest'})).forEach(n => n.close());
    } catch (e) {}
  }

  // 'on' | 'off' | 'blocked' | 'install' (iPhone, not on the Home Screen) | 'unsupported'
  async function status() {
    if (!supported) return isIOS && !standalone && window.isSecureContext ? 'install' : 'unsupported';
    await ready;
    if (Notification.permission === 'denied') return 'blocked';
    return sub ? 'on' : 'off';
  }

  // Must be called from a tap: iOS only asks for permission then.
  async function on() {
    if (await Notification.requestPermission() !== 'granted') return status();
    const r = await fetch('/api/rest-alert/key');
    if (!r.ok || r.redirected) throw new Error('no key');
    const {key} = await r.json();
    const reg = await navigator.serviceWorker.ready;
    const old = await reg.pushManager.getSubscription();
    if (old && b64(old.options.applicationServerKey) !== key) await old.unsubscribe();
    sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: bytes(key)});
    return 'on';
  }

  async function off() {
    withdraw();
    const old = sub;
    sub = null;
    if (old) await old.unsubscribe().catch(() => {});
    return 'off';
  }

  async function test(seconds) {
    const r = await schedule({
      endsAt: Date.now() + seconds * 1000, title: 'Rest over',
      body: 'This is a test. Rest alerts work on this device.', path: '/settings',
    });
    return r.ok;
  }

  return {start, stop, tick, status, on, off, test};
})();
