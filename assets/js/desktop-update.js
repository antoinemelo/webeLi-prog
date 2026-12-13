// Read progress on the same authenticated request that installs the selected release.
(() => {
  const form = document.getElementById('desktop-update');
  const box = document.getElementById('update-progress');
  const status = document.getElementById('update-status');
  const bar = box.querySelector('progress');
  const button = form.querySelector('button');
  const number = new Intl.NumberFormat('fr-CH', {maximumFractionDigits:1});

  form.addEventListener('submit', async event => {
    if (button.disabled) { event.preventDefault(); return; }
    button.disabled = true;
    box.hidden = false;
    box.classList.remove('error');
    bar.hidden = false;
    bar.removeAttribute('value');
    status.textContent = 'Préparation du téléchargement…';
    if (!window.ReadableStream || !window.TextDecoder) return;
    event.preventDefault();
    try {
      const response = await fetch(form.action, {method:'POST', headers:{Accept:'application/x-ndjson'},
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
            location.replace(new URL('./?versions=1&installed=1', form.action));
            return;
          }
          if (stage === 'download') {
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
      button.disabled = false;
    }
  });
})();
