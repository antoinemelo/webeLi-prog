// Loaded only during the packaged application's explicit native window check.
(async () => {
  const report = message => fetch('/_tecd/check', {method:'POST', body:JSON.stringify(message)});
  async function wait(check, label) {
    for (let i = 0; i < 300; i++) {
      if (check()) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw Error(label);
  }
  try {
    const path = location.pathname;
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
      location.assign('/labs/sql/');
    } else if (path === '/labs/sql/') {
      await wait(() => document.querySelector('#code')?.tecView && document.querySelector('#output')?.textContent.includes('vide'), 'SQLite');
      document.querySelector('#code').value = 'SELECT 6 * 7';
      document.querySelector('#run').click();
      await wait(() => document.querySelector('#output').textContent.includes('42'), 'résultat SQL');
      await report({ok:true, engine:navigator.userAgent});
    }
  } catch (error) {
    await report({ok:false, path:location.pathname, error:error.message});
  }
})();
