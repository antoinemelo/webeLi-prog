// TEC messages use the same accessible dialog in the browser and on the desktop.
(() => {
  const labels = {
    fr: ['TEC nous dit :', 'Annuler', 'Réponse'],
    de: ['TEC sagt uns:', 'Abbrechen', 'Antwort'],
    en: ['TEC tells us:', 'Cancel', 'Answer']
  };
  let pending = Promise.resolve();
  let current = null;

  function show(kind, message, value, signal) {
    const cancelled = kind === 'prompt' ? null : false;
    if (signal?.aborted) return cancelled;
    const [title, cancel, answer] = labels[document.documentElement.lang.split('-')[0]] || labels.fr;
    const dialog = document.createElement('dialog');
    dialog.className = 'tec-dialog';
    dialog.dataset.kind = kind;
    dialog.setAttribute('aria-labelledby', 'tec-dialog-title');
    dialog.setAttribute('aria-describedby', 'tec-dialog-message');
    if (kind !== 'prompt') dialog.setAttribute('role', 'alertdialog');
    dialog.innerHTML = '<form method="dialog"><h2 id="tec-dialog-title"></h2><p id="tec-dialog-message"></p>' +
      '<input type="text" autocomplete="off"><div class="tec-dialog-actions">' +
      '<button type="button" class="tec-dialog-cancel"></button><button type="submit" value="ok">OK</button></div></form>';
    const input = dialog.querySelector('input');
    const cancelButton = dialog.querySelector('.tec-dialog-cancel');
    dialog.querySelector('h2').textContent = title;
    dialog.querySelector('p').textContent = String(message ?? '');
    input.setAttribute('aria-label', message ? String(message) : answer);
    input.hidden = kind !== 'prompt';
    input.value = value ?? '';
    cancelButton.hidden = kind === 'alert';
    cancelButton.textContent = cancel;
    const first = kind === 'prompt' ? input : kind === 'alert' ? dialog.querySelector('[type=submit]') : cancelButton;
    first.autofocus = true;
    const dismiss = () => dialog.close('cancel');
    cancelButton.onclick = dismiss;
    return new Promise(resolve => {
      dialog.addEventListener('close', () => {
        current = null;
        signal?.removeEventListener('abort', dismiss);
        dialog.remove();
        resolve(dialog.returnValue === 'ok' ? (kind === 'prompt' ? input.value : true) : cancelled);
      }, {once:true});
      document.body.append(dialog);
      current = dialog;
      dialog.showModal();
      if (kind === 'prompt') input.select();
      signal?.addEventListener('abort', dismiss, {once:true});
    });
  }

  function ask(kind, message, value, signal) {
    const result = pending.then(() => show(kind, message, value, signal));
    pending = result.catch(() => {});
    return result;
  }

  // While typing a response, workshop shortcuts must not start or interrupt a program.
  for (const type of ['keydown', 'keyup', 'keypress']) {
    window.addEventListener(type, event => {
      if (!current?.open) return;
      event.stopImmediatePropagation();
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's' || ['F9','F12'].includes(event.key)) {
        event.preventDefault();
      }
    }, true);
  }
  window.TecDialog = {
    alert: message => ask('alert', message),
    confirm: message => ask('confirm', message),
    prompt: (message, value = '', signal) => ask('prompt', message, value, signal)
  };
})();
