// Persist changes to this pupil's workspace, away from the editor input event.
(() => {
  document.documentElement.dataset.tecDesktop = 'true';
  document.addEventListener('DOMContentLoaded', () => {
    const links = Array.from(document.querySelectorAll('a[href$="contact.html"]')).filter(link => {
      const url = new URL(link.getAttribute('href'), document.baseURI);
      return url.origin === location.origin && url.pathname === '/contact.html';
    });
    function updateContactLinks() {
      for (const link of links) {
        link.href = navigator.onLine ? 'https://webe.li/tec/contact.html' : '/contact.html';
        link.target = navigator.onLine ? '_blank' : '_self';
        link.relList.add('noopener', 'noreferrer');
      }
    }
    updateContactLinks();
    window.addEventListener('online', updateContactLinks);
    window.addEventListener('offline', updateContactLinks);
  });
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
  if (globalThis.tecInitialStorage) {
    const [session, values] = globalThis.tecInitialStorage;
    delete globalThis.tecInitialStorage;
    if (localStorage.getItem(marker) !== session) {
      localStorage.clear();
      for (const [key, value] of values) localStorage.setItem(key, value);
      localStorage.setItem(marker, session);
    }
    const start = new URL(location.href);
    start.searchParams.delete('ouvrir');
    history.replaceState(history.state, '', start);
    // The fallback writer can start in the background once the tiles are visible.
    window.addEventListener('load', () => {
      navigator.serviceWorker?.register('/tec-workspace-worker.js').catch(() => {});
    }, {once:true});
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
    writer.onmessage = ({data}) => {
      const {openPython} = JSON.parse(data);
      if (!openPython) return;
      window.focus();
      if (location.pathname === '/labs/python/') window.dispatchEvent(new CustomEvent('tec-open-python', {detail:openPython}));
      else location.assign('/labs/python/?document=' + encodeURIComponent(openPython));
    };
    writer.onopen = () => {
      document.documentElement.dataset.tecWriter = 'ready';
      if (window === window.top && location.hostname === '127.0.0.1') {
        if (location.pathname === '/') writer.send(JSON.stringify(['editor', 'home']));
        if (location.pathname === '/labs/python/' && window.pythonScripts?.current()) writer.send(JSON.stringify(['editor', 'python']));
      }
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
  window.addEventListener('tec-python-ready', () => {
    if (window === window.top && writer?.readyState === WebSocket.OPEN) writer.send(JSON.stringify(['editor', 'python']));
  });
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
      await saveChanges(sent);
    } catch { retry = 2000; }
    finally {
      busy = false;
      if (changed.size && !timer) timer = setTimeout(flush, retry);
    }
  }
  async function saveChanges(sent) {
    const response = await fetch('/_tecd/sync', {method:'POST', body:JSON.stringify(Object.fromEntries(sent))});
    if (!response.ok) throw Error((await response.json()).error || 'Enregistrement impossible.');
    for (const [key, item] of sent) if (changed.get(key) === item) changed.delete(key);
  }
  window.tecSaveBeforeClose = async () => {
    try {
      window.TecEditor?.flush();
      window.pythonScripts?.save();
      while (changed.size) await saveChanges(new Map(changed));
    } catch (error) { return error.message; }
  };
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
