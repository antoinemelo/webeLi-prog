// Native dialogs are provided only to top-level editors of the desktop application.
(() => {
  if (window.top !== window || location.hostname !== '127.0.0.1') return;
  let controller = new AbortController();
  window.addEventListener('pagehide', () => controller.abort());
  window.addEventListener('pageshow', () => {
    if (controller.signal.aborted) controller = new AbortController();
  });
  async function request(action, body, headers = {}) {
    const response = await fetch('/_tecd/files/' + action, {method:'POST', body, headers, signal:controller.signal});
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.error || 'Le fichier est inaccessible.');
    }
    return response;
  }
  function handle({id, fileKey, name, revision}) {
    // Finder may send a decomposed name. Keep the exact path behind the opaque ID.
    name = name.normalize('NFC');
    let modified;
    return {id, name, fileKey, kind:'file', get lastModified() { return modified; },
      async inspect() { return (await request('info/' + id)).json(); },
      async getFile() {
        const response = await request('read/' + id);
        revision = response.headers.get('X-TEC-Revision');
        modified = Number(response.headers.get('X-TEC-Modified'));
        return new File([await response.blob()], name, {lastModified:modified, type:response.headers.get('Content-Type')});
      },
      async createWritable() {
        const parts = [];
        return {
          async write(data) { parts.push(data); },
          async close() {
            const response = await request('write/' + id, new Blob(parts), {'If-Match':revision});
            const saved = await response.json();
            revision = saved.revision;
            modified = saved.modified;
          }
        };
      }
    };
  }
  async function pick(save, options = {}) {
    const extensions = (options.types || []).flatMap(type => Object.values(type.accept).flat());
    const response = await request('pick', JSON.stringify({save, extensions,
      multiple:options.multiple === true, name:options.suggestedName || ''}));
    const chosen = await response.json();
    if (!chosen.length) throw new DOMException('Choix annulé.', 'AbortError');
    return chosen.map(handle);
  }
  window.showOpenFilePicker = options => pick(false, options);
  window.showSaveFilePicker = async options => (await pick(true, options))[0];
  window.tecDesktopFiles = {async document(id) {
    return handle(await (await request('info/' + id)).json());
  }};
  if (/Mac/.test(navigator.platform)) {
    let downloading = false;
    window.tecDesktopFiles.download = async (name, blob) => {
      if (downloading) throw new DOMException('Téléchargement en cours.', 'AbortError');
      downloading = true;
      try {
        const response = await request('download', blob, {'X-TEC-Filename':encodeURIComponent(name)});
        if (!await response.json()) throw new DOMException('Choix annulé.', 'AbortError');
      } finally { downloading = false; }
    };
  }
})();
