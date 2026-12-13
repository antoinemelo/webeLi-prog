// Compare the file chosen by the pupil with the copy already in the workshop.
(() => {
  const stamp = value => Number.isFinite(value) && value >= 0 ? value : null;
  function source(file, handle, previous) {
    return {name:file.name.normalize('NFC'), modified:stamp(file.lastModified),
      key:handle?.fileKey || file.webkitRelativePath || previous?.key || ''};
  }
  async function find(documents, file, handle) {
    const incoming = source(file, handle);
    const candidates = [];
    for (const doc of documents) {
      if ((doc.source?.name || doc.name)?.normalize('NFC') !== incoming.name) continue;
      if (doc.source?.key && incoming.key) {
        if (doc.source.key === incoming.key) return doc;
        continue;
      }
      if (doc.handle && handle && typeof handle.isSameEntry === 'function') {
        if (await handle.isSameEntry(doc.handle)) return doc;
        continue;
      }
      candidates.push(doc);
    }
    return candidates.find(doc => doc.source?.modified === incoming.modified) ||
      (candidates.length === 1 ? candidates[0] : null);
  }
  const format = time => Number.isFinite(time) ? new Date(time).toLocaleString(document.documentElement.lang, {
    year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', second:'2-digit', fractionalSecondDigits:3
  }) : window.TecEditor.tr('date inconnue','Zeitpunkt unbekannt','time unknown');
  async function action(doc, file, handle, dirty) {
    const next = source(file, handle), previous = stamp(doc.source?.modified);
    if (previous !== null && previous === next.modified) return 'same';
    if (previous === null && doc.savedCode === await file.text()) return 'same';
    const {tr} = window.TecEditor;
    const local = (dirty && doc.editedAt) || previous;
    let info = tr('Les versions diffèrent.', 'Die Versionen unterscheiden sich.', 'The versions differ.');
    if (local !== null && next.modified !== null && local !== next.modified) {
      info = next.modified > local
        ? tr('Le fichier choisi est plus récent.', 'Die gewählte Datei ist neuer.', 'The selected file is newer.')
        : tr('La version dans l’atelier est plus récente.', 'Die Version im Atelier ist neuer.', 'The workshop version is newer.');
    }
    const prompt = tr('Charger le fichier choisi dans cet onglet ? Annuler conserve la version de l’atelier.',
      'Gewählte Datei in diesen Tab laden? Abbrechen behält die Version im Atelier.',
      'Load the selected file in this tab? Cancel keeps the workshop version.');
    const warning = dirty ? '\n' + tr('Charger remplacera vos modifications non enregistrées.',
      'Beim Laden werden ungespeicherte Änderungen ersetzt.', 'Loading will replace your unsaved edits.') : '';
    return await TecDialog.confirm(next.name + '\n' + info + '\n' + tr('Fichier', 'Datei', 'File') + ' · ' + format(next.modified) +
      '\n' + tr('Atelier', 'Atelier', 'Workshop') + ' · ' + format(local) + '\n\n' + prompt + warning) ? 'reload' : 'keep';
  }
  async function mayWrite(handle, doc) {
    if (!Number.isFinite(doc.source?.modified) || !handle.getFile) return true;
    const file = handle.inspect ? await handle.inspect() : await handle.getFile();
    if (file.lastModified === doc.source.modified) return true;
    const {tr} = window.TecEditor;
    const question = tr('Ce fichier a changé sur le disque. Le remplacer par la version de l’atelier ?',
      'Die Datei auf dem Datenträger wurde geändert. Durch die Version im Atelier ersetzen?',
      'This file changed on disk. Replace it with the workshop version?');
    if (!await TecDialog.confirm(file.name + '\n' + question + '\n' + format(file.lastModified))) return false;
    if (handle.inspect && (await handle.getFile()).lastModified !== file.lastModified) {
      throw new Error(tr('Le fichier a encore changé. Réessayez.', 'Die Datei wurde erneut geändert.', 'The file changed again. Try again.'));
    }
    return true;
  }
  async function afterWrite(handle) {
    if (Number.isFinite(handle.lastModified)) return source(handle, handle);
    try { if (handle.getFile) return source(await handle.getFile(), handle); } catch (_) { /* The write succeeded. */ }
    return {name:handle.name.normalize('NFC'), modified:null, key:handle.fileKey || ''};
  }
  window.workshopFileVersions = {source, find, action, mayWrite, afterWrite};
})();
