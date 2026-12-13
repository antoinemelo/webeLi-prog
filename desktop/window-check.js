// Loaded only during the packaged application's explicit native window check.
(async () => {
  let result;
  const report = message => result ||= fetch('/_tecd/check', {
    method:'POST', keepalive:true, body:JSON.stringify(message)
  });
  async function wait(check, label) {
    for (let i = 0; i < 300; i++) {
      if (check()) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw Error(label);
  }
  // Surface unexpected native alerts as test failures instead of waiting for a click on CI.
  window.alert = message => {
    void report({ok:false, path:location.pathname, error:String(message).slice(0, 300)});
  };
  const failures = [];
  window.addEventListener('error', event => { if (event.message) failures.push(event.message); });
  try {
    const path = location.pathname;
    const scenario = new URL(document.currentScript.src).search.slice(1);
    if (window !== window.top) return;
    if (scenario === 'accueil') {
      await wait(() => path === '/' && document.querySelectorAll('a.tool').length === 6, 'six tuiles à la fermeture');
      // A missing page-close beacon must not hold the native application open.
      const presence = '/_tecd/page/' + crypto.randomUUID().replaceAll('-', '') + '/open';
      if (!(await fetch(presence, {method:'POST'})).ok) throw Error('Présence de la page');
      await report({ok:true, path, tiles:document.querySelectorAll('a.tool').length});
      return;
    }
    if (scenario.startsWith('fermer-')) {
      const lab = scenario.slice('fermer-'.length);
      const target = '/labs/' + lab + '/';
      if (path === '/') {
        const tile = Array.from(document.querySelectorAll('a.tool')).find(link => link.pathname === target);
        if (!tile) throw Error('Tuile introuvable : ' + lab);
        tile.click();
        return;
      }
      if (path !== target) throw Error('Atelier inattendu : ' + path);
      await wait(() => document.readyState === 'complete', lab);
      if (lab === 'dactylo') {
        await wait(() => document.querySelector('#btnStart')?.disabled === false, 'exercice disponible');
        document.getElementById('btnStart').click();
        const input = document.getElementById('typingArea');
        input.value = referenceText;
        input.dispatchEvent(new Event('input', {bubbles:true}));
        if (!input.disabled) throw Error('Exercice inachevé');
      } else {
        await wait(() => document.getElementById('code')?.tecView, 'éditeur ' + lab);
        const editor = document.getElementById('code').tecView;
        editor.dispatch({changes:{from:0, to:editor.state.doc.length, insert:'brouillon ' + lab}, userEvent:'input.type'});
      }
      await report({ok:true, path});
      return;
    }
    if (scenario === 'documents') {
      if (path !== '/labs/python/') return;
      for (const name of ['Élève A.py', 'Élève B.py']) {
        await wait(() => window.pythonScripts?.current()?.name === name, name);
        const editor = document.getElementById('code');
        if (editor.value !== '# ' + name) throw Error('Contenu du fichier ouvert');
        editor.value += '\n# enregistré';
        editor.dispatchEvent(new Event('input', {bubbles:true}));
        document.getElementById('saveLocal').click();
        await wait(() => window.pythonScripts.current().savedCode === editor.value, 'enregistrement direct');
      }
      await wait(() => window.pythonScripts.current()?.name === 'Élève A.py', 'Retour au premier fichier');
      if (document.querySelectorAll('#scriptBadges [role="tab"]').length !== 2 ||
          window.pythonScripts.current().code !== '# Élève A.py\n# enregistré') throw Error('Fichier ouvert en double');
      if (navigator.userAgent.includes('Macintosh')) {
        const editor = document.getElementById('code').tecView;
        editor.dispatch({changes:{from:editor.state.doc.length, insert:'\n# brouillon à la fermeture'}});
      }
      await report({ok:true});
      return;
    }
    if (location.hostname === 'localhost') {
      await wait(() => document.querySelector('input[value=activate]'), 'activation Admin');
      document.querySelector('header .wordmark').click();
    } else if (path === '/') {
      await wait(() => document.querySelectorAll('a.tool').length === 6 && document.title === 'TECd', 'six tuiles');
      if (localStorage.getItem('tec-window-check')) document.querySelector('a.typing').click();
      else {
        localStorage.setItem('tec-window-check', 'admin');
        document.querySelector('footer a[href="admin/"]').click();
      }
    } else if (path === '/labs/dactylo/') {
      await wait(() => document.querySelector('#btnStart')?.disabled === false, 'exercice 00a');
      const notice = TecDialog.alert('TECd');
      await wait(() => document.querySelector('.tec-dialog[open]'), 'message TEC');
      const box = document.querySelector('.tec-dialog[open]');
      const titles = {fr:'TEC nous dit :', en:'TEC tells us:', de:'TEC sagt uns:'};
      if (box.querySelector('h2').textContent !== titles[document.documentElement.lang]) throw Error('Titre du message TEC');
      box.querySelector('[type=submit]').click();
      await notice;
      await databaseReady();
      location.assign('/labs/sql/');
    } else if (path === '/labs/sql/') {
      await wait(() => document.querySelector('#code')?.tecView && document.querySelector('#output')?.textContent.includes('vide'), 'SQLite');
      document.querySelector('#code').value = 'SELECT 6 * 7';
      document.querySelector('#run').click();
      await wait(() => document.querySelector('#output').textContent.includes('42'), 'résultat SQL');
      await report({ok:true, engine:navigator.userAgent});
    }
  } catch (error) {
    const script = window.pythonScripts?.current();
    await report({ok:false, path:location.pathname, error:error.message, failures:failures.slice(-3),
      activeName:script?.name, ready:document.readyState, desktopFiles:!!window.tecDesktopFiles,
      launchedWithDocument:new URL(location.href).searchParams.has('document')});
  }
})();
