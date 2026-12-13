const tecDialogs = require('./tec-dialog-browser.cjs');
// Run against ServeurHTTP_Web.py with a temporary browser profile.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.WORKSHOP_BASE_URL || 'http://127.0.0.1:8000/';

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE || undefined});
  try {
    for (const [lab, ext] of Object.entries({python:'py', html:'html', javascript:'html', markdown:'md', sql:'sql'})) {
      const page = await browser.newPage({locale:'fr-CH'});
      const errors = [], questions = [];
      let accept = false;
      page.on('pageerror', e => errors.push(e.message));
      await tecDialogs(page, async dialog => {
        questions.push(dialog.message());
        if (accept) await dialog.accept(); else await dialog.dismiss();
      });
      const ready = () => page.waitForFunction(() => window.pythonScripts?.current() ||
        window.workshopDocuments && !workshopDocuments.busy() || window.EditorFS);
      const value = () => page.locator('#code').evaluate(el => el.value);
      const set = text => page.locator('#code').evaluate((el, text) => {
        el.value = text;
        el.dispatchEvent(new Event('input', {bubbles:true}));
      }, text);
      const drop = (text, modified) => page.evaluate(async ({text, modified, ext}) => {
        const file = new File([text], 'Élève.' + ext, {lastModified:modified});
        const data = new DataTransfer();
        data.items.add(file);
        const drop = () => document.getElementById('code').dispatchEvent(
          new DragEvent('drop', {dataTransfer:data, bubbles:true, cancelable:true}));
        if (!window.pythonScripts && !window.workshopDocuments) {
          // The single-document JavaScript workshop exposes its asynchronous import directly.
          const open = EditorFS.open;
          let imported;
          EditorFS.open = (...args) => (imported = open(...args));
          try { drop(); await imported; } finally { EditorFS.open = open; }
          return;
        }
        drop();
        // File reads and confirmation handling finish after the DOM drop handler.
        while ((window.pythonScripts || window.workshopDocuments).busy()) await new Promise(r => setTimeout(r, 10));
      }, {text, modified, ext});
      await page.goto(new URL('labs/' + lab + '/', base).href);
      await ready();
      const old = Date.UTC(2020, 0, 1), newer = Date.now() + 600000;
      await drop('version A', old);
      assert.equal(await value(), 'version A', lab + ': ' + [...errors, ...questions].join(' · '));
      await set('mon brouillon');
      await page.locator('#code').evaluate(el => { el.setSelectionRange(2, 6); el.dispatchEvent(new Event('select')); });
      const add = page.locator('#addPythonScript, #addDocument');
      if (await add.count()) await add.click();
      await drop('version A', old);
      assert.equal(await value(), 'mon brouillon');
      assert.deepEqual(await page.locator('#code').evaluate(el => [el.selectionStart, el.selectionEnd]), [2, 6]);
      assert.equal(questions.length, 0);
      await page.reload();
      await ready();
      await drop('version A', old);
      assert.equal(await value(), 'mon brouillon');
      assert.equal(questions.length, 0);
      await drop('version B', newer);
      assert.equal(await value(), 'mon brouillon');
      assert.match(questions.pop(), /fichier choisi est plus récent/);
      accept = true;
      await drop('version B', newer);
      assert.equal(await value(), 'version B');
      assert.match(questions.pop(), /non enregistrées/);
      accept = false;
      await drop('version A', old);
      assert.equal(await value(), 'version B');
      assert.match(questions.pop(), /atelier est plus récente/);
      const tabs = page.locator('#scriptBadges [role=tab], #documentBadges [role=tab]');
      if (await add.count()) assert.equal(await tabs.count(), 2);
      assert.deepEqual(errors, []);
      await page.close();
      console.log(lab + ' · doublons, sélection, reprise du brouillon et versions plus ancienne / récente vérifiés');
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
