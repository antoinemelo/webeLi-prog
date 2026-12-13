// Persist changes to this pupil's workspace, away from the editor input event.
(() => {
  document.documentElement.dataset.tecDesktop = 'true';
  // Keep bundled guides, exercises and account pages inside the application window.
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[href]');
    if (!link || link.hasAttribute('download')) return;
    const url = new URL(link.href, location.href);
    if (url.origin === location.origin && link.target === '_blank') link.target = '_self';
    else if ((url.protocol === 'https:' || url.protocol === 'http:') && url.origin !== location.origin) {
      link.target = '_blank';
      link.relList.add('noopener', 'noreferrer');
    }
  }, true);
  if (/Firefox\//.test(navigator.userAgent)) {
    document.addEventListener('DOMContentLoaded', () => {
      const footer = document.querySelector('footer nav') || document.querySelector('header nav');
      if (!footer) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '×';
      button.title = 'Quitter TECd';
      button.setAttribute('aria-label', button.title);
      button.addEventListener('click', () => window.close());
      footer.append(button);
    });
  }
  const marker = '_tecd_session';
  if (location.pathname === '/_tecd/start') {
    fetch('/_tecd/state', {cache:'no-store'}).then(async response => {
      if (!response.ok) throw Error('Dossier des travaux inaccessible');
      const session = response.headers.get('X-TEC-Session');
      if (localStorage.getItem(marker) !== session) {
        const values = await response.json();
        localStorage.clear();
        for (const [key, value] of Object.entries(values)) localStorage.setItem(key, value);
        localStorage.setItem(marker, session);
      }
      if ('serviceWorker' in navigator) {
        try { await navigator.serviceWorker.register('/tec-workspace-worker.js'); } catch {}
      }
      location.replace('/');
    }).catch(error => { document.body.textContent = error.message; });
    return;
  }
  // A connection opened while editing drains queued frames on normal tab closure.
  // This also handles scripts and databases larger than the browser's beacon quota.
  const presence = '/_tecd/page/' + crypto.randomUUID().replaceAll('-', '') + '/';
  let writer, fallbackTimer, closing = false;
  function ping() { fetch(presence + 'open', {method:'POST'}).catch(() => {}); }
  function connectWriter() {
    closing = false;
    if (writer && writer.readyState < WebSocket.CLOSING) return;
    writer = new WebSocket('ws://' + location.hostname + ':__WRITER_PORT__/travaux');
    writer.onopen = () => {
      document.documentElement.dataset.tecWriter = 'ready';
      if (fallbackTimer) {
        clearInterval(fallbackTimer);
        fallbackTimer = null;
        navigator.sendBeacon(presence + 'close', '');
      }
    };
    writer.onclose = () => {
      delete document.documentElement.dataset.tecWriter;
      if (!closing && !fallbackTimer) {
        ping();
        fallbackTimer = setInterval(() => { ping(); connectWriter(); }, 60000);
      }
    };
  }
  connectWriter();
  window.addEventListener('pageshow', connectWriter);
  window.addEventListener('pagehide', () => {
    closing = true;
    if (fallbackTimer) {
      clearInterval(fallbackTimer);
      fallbackTimer = null;
      navigator.sendBeacon(presence + 'close', '');
    }
  }, true);
  if (location.hostname === 'localhost') return;
  const changed = new Map();
  let stamp = 0, timer, busy = false;
  function record(key, value) {
    if (key === marker) return;
    stamp = Math.max(stamp + 1, Math.round((performance.timeOrigin + performance.now()) * 1000));
    changed.set(key, [stamp, value]);
    if (closing) {
      sendFinal(JSON.stringify({[key]: [stamp, value]}));
    } else if (!timer) {
      timer = setTimeout(flush, 250);
    }
  }
  for (const method of ['setItem','removeItem','clear']) {
    const original = Storage.prototype[method];
    Storage.prototype[method] = function(...args) {
      const ours = this === localStorage;
      const keys = ours && method === 'clear' ? Object.keys(this) : null;
      const previous = ours && method === 'setItem' ? this.getItem(args[0]) : null;
      const result = original.apply(this, args);
      if (!ours) return result;
      if (keys) keys.forEach(k => record(k, null));
      else if (method === 'removeItem') record(String(args[0]), null);
      else if (previous !== String(args[1])) record(String(args[0]), String(args[1]));
      return result;
    };
  }
  async function flush() {
    clearTimeout(timer); timer = 0;
    if (busy || !changed.size) return;
    busy = true;
    const sent = new Map(changed);
    let retry = 250;
    try {
      const response = await fetch('/_tecd/sync', {method:'POST', body:JSON.stringify(Object.fromEntries(sent))});
      if (!response.ok) throw Error('Enregistrement différé');
      for (const [key, item] of sent) if (changed.get(key) === item) changed.delete(key);
    } catch { retry = 2000; }
    finally {
      busy = false;
      if (changed.size && !timer) timer = setTimeout(flush, retry);
    }
  }
  function sendFinal(body) {
    if (writer?.readyState === WebSocket.OPEN) {
      writer.send(body);
      return;
    }
    if (navigator.sendBeacon('/_tecd/sync', body)) return;
    const worker = navigator.serviceWorker?.controller;
    if (worker) worker.postMessage(body);
    else flush();
  }
  function leaving() {
    window.TecEditor?.flush();
    if (changed.size) sendFinal(JSON.stringify(Object.fromEntries(changed)));
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) leaving(); });
  window.addEventListener('pagehide', leaving);
})();
