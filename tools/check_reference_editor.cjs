// Run against a disposable ServeurHTTP or PHP installation with a test account.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.TEC_QA_INSTANCE_URL;
if (!base || !process.env.TEC_QA_PASSWORD) throw new Error('Une instance de test et son compte sont requis.');

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE});
  try {
    const context = await browser.newContext({locale:'fr-CH'});
    const page = await context.newPage();
    const learner = await context.newPage();
    const url = path => new URL(path,base).href;
    const select = async kind => {
      await page.goto(url('admin/?'+kind+'=edit'));
      await page.locator('#ref-detail textarea').first().waitFor();
    };
    const sheet = page.locator('#ref-detail');
    async function publish() {
      await page.getByRole('button',{name:'Enregistrer dans la base active'}).click();
      await page.waitForFunction(() => document.querySelector('#ref-status').textContent.includes('Base active enregistrée'));
      assert(await page.locator('#ref-publish').isDisabled());
    }
    async function exported(kind) {
      const wait = page.waitForEvent('download');
      await page.locator('a[href="./?export='+kind+'"]').click();
      const file = await wait;
      return fs.readFile(await file.path());
    }
    await page.goto(url('admin/'));
    await page.locator('[name=username]').fill('admin');
    await page.locator('[name=password]').fill(process.env.TEC_QA_PASSWORD);
    await page.getByRole('button',{name:'Se connecter'}).click();
    await page.getByRole('button',{name:'Vérifier sur GitHub'}).waitFor();
    await select('lexicon');
    const initial = await exported('lexicon');
    assert(initial.subarray(0,15).toString().startsWith('SQLite format'));
    await learner.goto(url('assets/aide/lexique.html'));
    await learner.locator('#toc a').first().waitFor();
    const parent = page.locator('.ref-row:has(> .ref-node[aria-current=true])').locator('xpath=../..');
    const initialKey = await parent.locator(':scope > li > .ref-row').first().getAttribute('data-key');
    await sheet.getByRole('button',{name:'Ajouter un terme'}).click();
    await sheet.getByLabel('Terme',{exact:true}).fill('Terme du test TEC');
    await sheet.getByLabel('Explication',{exact:true}).fill('Explication du test TEC.');
    await sheet.getByLabel('Exemple',{exact:true}).fill('print("atelier")');
    const selected = page.locator('.ref-row:has(> .ref-node[aria-current=true])');
    const target = page.locator('.ref-row[data-key="'+initialKey+'"]');
    await selected.dragTo(target,{targetPosition:{x:16,y:2}});
    const key = await selected.getAttribute('data-key');
    assert.equal(await target.locator('xpath=../preceding-sibling::li[1]/div').getAttribute('data-key'),key);
    await publish();
    await learner.getByText('Terme du test TEC',{exact:true}).waitFor();
    await learner.reload();
    await learner.getByText('Terme du test TEC',{exact:true}).waitFor();
    const current = await exported('lexicon');
    assert(!initial.equals(current));
    await page.locator('#ref-file').setInputFiles({name:'aide.db',mimeType:'application/octet-stream',buffer:initial});
    await page.waitForFunction(()=>document.getElementById('ref-status').textContent.includes('Import de'));
    await publish();
    await learner.getByText('Terme du test TEC',{exact:true}).waitFor({state:'detached'});

    await select('diagnostics');
    const original = JSON.parse((await exported('diagnostics')).toString());
    await learner.goto(url('assets/aide/erreurs.html?atelier=python&lang=fr'));
    await learner.locator('#results .term').first().waitFor();
    assert.equal(await learner.locator('#toc [aria-current=true]').textContent(),'Python');
    await page.locator('#ref-search').fill('NameError');
    await page.locator('#ref-tree').getByRole('button',{name:'NameError',exact:true}).click();
    const message = 'Définissez ce nom avant son utilisation dans le test TEC.';
    await sheet.getByLabel('Explication',{exact:true}).fill(message);
    await sheet.getByLabel('Exemple',{exact:true}).fill('nom = "TEC"\nprint(nom)');
    await page.getByRole('button',{name:'Voir les changements'}).click();
    await page.locator('#ref-summary').waitFor();
    assert.deepEqual(JSON.parse((await exported('diagnostics')).toString()),original);
    await publish();
    await learner.locator('#search').fill('test TEC');
    await learner.locator('.term .explication',{hasText:message}).waitFor();
    assert.equal(await learner.locator('pre code').textContent(),'nom = "TEC"\nprint(nom)');
    await learner.goto(url('labs/python/'));
    await learner.waitForFunction(()=>document.querySelector('#code')?.tecView);
    await learner.locator('#code').evaluate(el=>el.value='print(nom_de_test_absent)');
    await learner.locator('#run').click();
    await learner.locator('.py-diagnostic',{hasText:message}).waitFor();
    const output = JSON.parse((await exported('diagnostics')).toString());
    assert.equal(output.entries['python.NameError'].fr,message);
    assert.deepEqual(output.order,original.order || Object.keys(original.entries));
    await page.locator('#ref-file').setInputFiles({name:'diagnostics.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(original))});
    await page.waitForFunction(()=>document.getElementById('ref-status').textContent.includes('Import de'));
    await publish();
    await page.setViewportSize({width:390,height:844});
    await page.locator('#ref-search').fill('NameError');
    await page.locator('#ref-tree').getByRole('button',{name:'NameError',exact:true}).click();
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    await learner.setViewportSize({width:390,height:844});
    await learner.goto(url('assets/aide/erreurs.html?atelier=html&lang=de'));
    await learner.getByRole('heading',{name:'Häufige Fehler'}).waitFor();
    await learner.locator('#search').fill('ImageAlt');
    await learner.getByRole('heading',{name:'ImageAlt',exact:true}).waitFor();
    assert.equal(await learner.locator('.term').count(),1);
    assert(await learner.locator('pre.exemple').isVisible());
    assert(await learner.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    await learner.locator('#search').fill('no_such_diagnostic');
    assert.equal(await learner.getByRole('status').textContent(),'Keine passenden Einträge gefunden.');

    await learner.goto(url('assets/aide/index.html?atelier=html&lang=de'));
    await learner.getByRole('link',{name:'Häufige Fehler'}).click();
    await learner.locator('#search').fill('ImageAlt');
    const explanation = learner.locator('.accordion-body .explication');
    await learner.getByRole('button',{name:'ImageAlt',exact:true}).click();
    await explanation.waitFor();
    assert.equal(await explanation.textContent(),original.entries['html.ImageAlt'].de);
    assert.equal(await learner.locator('.accordion-body code').textContent(),original.examples['html.ImageAlt'].de);
    await learner.locator('#workshop').selectOption('python');
    await learner.locator('#locale').selectOption('en');
    await learner.reload();
    await learner.getByRole('link',{name:'Glossary',exact:true}).click();
    assert.equal(new URL(learner.url()).searchParams.get('atelier'),'html');
    assert.equal(new URL(learner.url()).searchParams.get('lang'),'en');
    console.log('Structure, déplacement, publication, vues élève et atelier, exports et imports SQLite/JSON vérifiés.');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
