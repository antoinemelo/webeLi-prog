// Listen before the buttons are parsed, including on a slow first load.
(() => {
  const panel = document.getElementById('release-updates');
  const number = new Intl.NumberFormat('fr-CH', {maximumFractionDigits:1});
  let activeButton, originalLabel;

  function unlock() {
    activeButton.textContent = originalLabel;
    activeButton = null;
    for (const button of panel.querySelectorAll('button')) button.disabled = false;
  }

  window.addEventListener('pageshow', event => {
    if (event.persisted && activeButton) {
      unlock();
      document.getElementById('update-progress').hidden = true;
    }
  });

  panel.addEventListener('submit', async event => {
    if (activeButton) { event.preventDefault(); return; }
    const form = event.target;
    const checking = form.elements.namedItem('action').value === 'check_release';
    const box = document.getElementById('update-progress');
    const status = document.getElementById('update-status');
    const bar = box.querySelector('progress');
    activeButton = form.querySelector('button');
    originalLabel = activeButton.textContent;
    activeButton.textContent = checking ? 'Recherche en cours…' : 'Installation en cours…';
    for (const button of panel.querySelectorAll('button')) button.disabled = true;
    form.after(box);
    box.hidden = false;
    box.classList.remove('error');
    bar.hidden = false;
    bar.removeAttribute('value');
    status.textContent = checking ? 'Recherche de la version disponible sur GitHub…' : 'Préparation du téléchargement…';
    if (form.id !== 'desktop-update' || !window.ReadableStream || !window.TextDecoder) return;
    event.preventDefault();
    try {
      // The hidden field named "action" shadows HTMLFormElement.action.
      const url = new URL(form.getAttribute('action'), document.baseURI);
      const response = await fetch(url, {method:'POST', headers:{Accept:'application/x-ndjson'},
        body:new URLSearchParams(new FormData(form))});
      if (!response.ok || !response.headers.get('Content-Type')?.startsWith('application/x-ndjson')) {
        throw Error('La demande a échoué. Vérifiez votre session Admin.');
      }
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffered = '';
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffered += decoder.decode(chunk.value, {stream:true});
        const lines = buffered.split('\n');
        buffered = lines.pop();
        for (const line of lines) {
          const {stage, received, total, error} = JSON.parse(line);
          if (stage === 'error') throw Error(error);
          if (stage === 'done') {
            status.textContent = 'Mise à jour installée.';
            location.replace(new URL('./?versions=1&installed=1', url));
            return;
          }
          if (stage === 'download') {
            if (received === 0) {
              status.textContent = 'Connexion au serveur de téléchargement…';
              continue;
            }
            bar.max = total;
            bar.value = received;
            const percent = Math.floor(received / total * 100);
            status.textContent = `Téléchargement : ${percent} % (${number.format(received / 1048576)} sur ${number.format(total / 1048576)} Mio)`;
          } else if (stage === 'verify' || stage === 'install') {
            bar.removeAttribute('value');
            status.textContent = stage === 'verify' ? 'Vérification de l’archive…' : 'Installation de la version…';
          }
        }
      }
      throw Error('Suivi du téléchargement interrompu. Vérifiez la version installée dans Admin.');
    } catch (error) {
      box.classList.add('error');
      bar.hidden = true;
      status.textContent = error.message;
      unlock();
    }
  });
})();
