const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const base = process.env.WORKSHOP_BASE_URL || 'http://127.0.0.1:8000/';
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:320,height:540},locale:'fr-CH'});
    const native = [];
    page.on('dialog', async dialog => {native.push(dialog.message()); await dialog.dismiss();});
    await page.goto(new URL('exam/', base).href);
    const input = page.locator('#schoolInput');
    await input.fill('X'); await input.press('Enter');
    const notice = page.getByRole('alertdialog',{name:'TEC nous dit :',exact:true});
    await notice.waitFor();
    assert.equal(await notice.locator('p').innerText(), 'Le code est incorrect.');
    const bounds = await notice.boundingBox();
    assert(bounds.x >= 0 && bounds.x + bounds.width <= 320);
    await page.keyboard.press('Enter'); await notice.waitFor({state:'detached'});
    assert(await input.evaluate(el => el === document.activeElement));
    await page.evaluate(() => {
      window.responses = Promise.all([
        TecDialog.confirm('Remplacer le fichier ?'),
        TecDialog.prompt('Votre nom :', 'Exemple'),
        TecDialog.alert('<img src=x onerror=console.error(1)>')
      ]);
    });
    await notice.waitFor();
    assert.equal(await notice.locator(':focus').textContent(), 'Annuler');
    await page.keyboard.press('Escape');
    const prompt = page.getByRole('dialog',{name:'TEC nous dit :',exact:true});
    await prompt.waitFor();
    const field = prompt.getByRole('textbox',{name:'Votre nom :'});
    await field.fill('Élève'); await field.press('Enter');
    await notice.waitFor();
    assert.equal(await notice.locator('img').count(), 0);
    assert.match(await notice.innerText(), /<img src=x/);
    await notice.getByRole('button',{name:'OK'}).click();
    assert.deepEqual(await page.evaluate(() => responses), [false,'Élève',true]);
    await page.goto(new URL('labs/javascript/', base).href);
    for (const [lang,title] of [['de','TEC sagt uns:'],['en','TEC tells us:']]) {
      await page.evaluate(lang => {setLang(lang); document.getElementById('reset').click();},lang);
      const local = page.getByRole('alertdialog',{name:title,exact:true});
      await local.getByRole('button',{name:lang === 'en' ? 'Cancel' : 'Abbrechen'}).click();
      await local.waitFor({state:'detached'});
    }
    assert.deepEqual(native,[]);
    console.log('OK — erreur du formulaire, titre accessible, focus, Échap, Entrée, messages successifs, texte littéral, FR/DE/EN et écran de 320 px.');
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode=1; });
