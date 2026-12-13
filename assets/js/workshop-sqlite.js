// Named SQLite files in the pupil's workspace. Both workshops use the same bytes.
(() => {
  'use strict';
  const prefix = 'tec.sqlite.file.';
  function validName(name) {
    return typeof name === 'string' && name.length <= 160 && !!name.trim() &&
      !/[\\/:\x00-\x1f]/.test(name) && !['.', '..'].includes(name);
  }
  function key(name) {
    if (!validName(name)) throw new Error('Nom de base SQLite invalide.');
    return prefix + name;
  }
  function read(name) {
    return JSON.parse(localStorage.getItem(key(name)));
  }
  function names() {
    return Object.keys(localStorage).filter(k => k.startsWith(prefix)).map(k => k.slice(prefix.length)).sort();
  }
  function save(name, revision, data) {
    if ((read(name)?.revision ?? null) !== revision) {
      throw new Error('Cette base a été modifiée dans un autre atelier. Rouvrez-la avant de réessayer.');
    }
    const record = {revision: Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-'), data};
    localStorage.setItem(key(name), JSON.stringify(record));
    return record.revision;
  }
  let gate;
  function locked(name, action) {
    if (navigator.locks) return navigator.locks.request(key(name), action);
    // HTTP classrooms do not have Web Locks. IndexedDB serializes these short,
    // synchronous read/compare/write operations across same-origin tabs.
    gate ||= new Promise((resolve, reject) => {
      const open = indexedDB.open('tec-sqlite-lock', 1);
      open.onupgradeneeded = () => open.result.createObjectStore('files');
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => reject(open.error);
    });
    return gate.then(db => new Promise((resolve, reject) => {
      const tx = db.transaction('files', 'readwrite');
      let result;
      tx.objectStore('files').get(key(name)).onsuccess = () => {
        try { result = action(); } catch (error) { reject(error); tx.abort(); }
      };
      tx.oncomplete = () => resolve(result);
      tx.onabort = () => reject(tx.error || new Error('SQLite lock aborted'));
    }));
  }
  function encode(bytes) {
    let binary = '';
    for (let offset = 0; offset < bytes.length; offset += 0x4000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x4000));
    }
    return btoa(binary);
  }
  function decode(data) {
    return Uint8Array.from(atob(data), char => char.charCodeAt(0));
  }
  // export() closes its connection. Snapshot committed pages through a second
  // connection so open transactions, temporary tables and PRAGMAs survive.
  function snapshots(engine, database) {
    const pathOf = db => db.exec('PRAGMA database_list')[0].values.find(row => row[1] === 'main')[2];
    const observer = new engine.Database();
    observer.run('ATTACH DATABASE ? AS workshop', [pathOf(database)]);
    const version = () => observer.exec('PRAGMA workshop.data_version')[0].values[0][0];
    let cached, previous;
    return {
      version, close:() => observer.close(),
      read() {
        const current = version();
        if (cached && current === previous) return cached;
        const copy = new engine.Database();
        try {
          observer.run('VACUUM workshop INTO ?', [pathOf(copy)]);
          cached = copy.export();
          previous = current;
          return cached;
        } finally { copy.close(); }
      }
    };
  }
  self.WorkshopSQLite = {read, names, save, locked, encode, decode, snapshots};
})();
