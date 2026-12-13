// Real pointer selections in a scrolled editor, using a disposable browser profile.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE});
  const base=process.env.WORKSHOP_BASE_URL || 'http://127.0.0.1:8000/';
  const errors=[];
  try{
    for(const lab of ['sql','html','javascript','markdown','python']){
      const page=await browser.newPage({locale:'fr-CH',viewport:{width:1280,height:800}});
      page.on('pageerror',e=>{if(lab!=='javascript' || !e.message.includes('missingTec')) errors.push(lab+': '+e.message);});
      await page.route('**/*',route=>new URL(route.request().url()).origin===new URL(base).origin ? route.continue() : route.abort());
      await page.goto(new URL('labs/'+lab+'/',base).href);
      await page.waitForFunction(()=>document.querySelector('#code')?.tecView);
      const field=page.locator('#code');
      await field.evaluate(el=>{ el.value='un\ndeux'; el.setSelectionRange(5,5); });
      assert.equal(await page.locator('#cursorPos').textContent(),'[2,3]');
      if (lab === 'html') {
        const loads = () => page.frames().filter(frame => frame.url().includes('/assets/aide/')).length;
        assert.equal(loads(), 0);
        const open = () => page.locator('[data-bs-target="#sidePanel"]:visible').first().click();
        await open();
        const search = page.frameLocator('#helpFrame').locator('#search');
        await search.fill('div');
        const panel = page.locator('#sidePanel');
        await panel.locator('[data-bs-dismiss="offcanvas"]').click();
        await panel.waitFor({state:'hidden'});
        await open();
        assert.equal(await search.inputValue(), 'div');
        assert.equal(loads(), 1);
        await panel.locator('[data-bs-dismiss="offcanvas"]').click();
        await panel.waitFor({state:'hidden'});
      }
      for(const size of [60,600,5000]){
        const doc=Array.from({length:size},(_,i)=>'L'+String(i+1).padStart(4,'0')+' '+('une longue ligne de texte '.repeat(7))).join('\n');
        await field.evaluate((el,doc)=>{el.value=doc;const view=el.tecView;view.dispatch({effects:TecCM.EditorView.scrollIntoView(view.state.doc.line(view.state.doc.lines-4).from,{y:'center'})});},doc);
        await page.waitForTimeout(400);
        const points=await field.evaluate(el=>{
          const v=el.tecView, doc=v.state.doc;
          return [doc.lines-5,doc.lines-3].map(n=>{const p=doc.line(n).from+2;const b=v.coordsAtPos(p);return {p,x:b.left+.1,y:(b.top+b.bottom)/2};});
        });
        const [a,b]=points;
        await page.mouse.move(a.x,a.y);await page.mouse.down();await page.mouse.move(b.x,b.y,{steps:8});await page.mouse.up();
        const actual=await field.evaluate(el=>({start:el.selectionStart,end:el.selectionEnd, range:el.tecView.state.selection.main.toJSON(), scroll:el.tecView.scrollDOM.scrollTop,viewport:el.tecView.viewport, rect:el.tecView.dom.getBoundingClientRect().toJSON()}));
        assert.deepEqual([actual.start,actual.end],[a.p,b.p],lab+' '+size+' '+JSON.stringify({actual,points}));
        await page.keyboard.insertText('TEC');
        assert.equal(await field.evaluate(el=>el.value),doc.slice(0,a.p)+'TEC'+doc.slice(b.p));
        await page.keyboard.press('Control+z');assert.equal(await field.evaluate(el=>el.value),doc);
      }
      console.log(lab+' : sélection, remplacement et annulation à 60, 600 et 5 000 lignes.');
      const p95=await field.evaluate(async el=>{
        const v=el.tecView, samples=[];
        for(let n=0;n<40;n++){
          await new Promise(resolve=>requestAnimationFrame(resolve));
          const from=v.state.selection.main.head, start=performance.now();
          v.dispatch({changes:{from,insert:'a'},selection:{anchor:from+1},userEvent:'input.type'});
          samples.push(performance.now()-start);
        }
        return samples.sort((a,b)=>a-b)[37];
      });
      console.log(lab+' · transaction de saisie, p95 sur 40 opérations : '+p95.toFixed(1)+' ms');
      if(lab==='javascript'){
        await field.evaluate(el=>el.value='<html>\n<body>\n<script>\nmissingTec();\n</script></body></html>');
        await page.locator('#run').click();
        const jump=page.locator('#consoleOutput button');
        await jump.click({timeout:5000});
        assert.equal(await field.evaluate(el=>el.tecView.state.doc.lineAt(el.selectionStart).number),4);
      }
      if(lab==='javascript'){
        await field.evaluate(el=>el.value='<script src="exercice.js"></script>');
        await page.locator('#run').click();
        const annex=page.locator('#fileTabContentJs textarea');
        await annex.evaluate(el=>el.value='// exercice\n'.repeat(599)+'missingTec();');
        await page.locator('#run').click();
        await page.locator('#consoleOutput button').click({timeout:5000});
        assert.equal(await annex.evaluate(el=>el.tecView.state.doc.lineAt(el.selectionStart).number),600);
        await page.reload();await page.locator('#run').click();
        assert.equal(await annex.evaluate(el=>el.value.split('\n').length),600);
      }
      if(lab==='sql'){
        await field.evaluate(el=>el.value='SELECT 1;\n\n\nSELECT nom FROM table_inconnue;');
        await page.locator('#run').click();await page.locator('#output button').click();
        assert.equal(await field.evaluate(el=>el.tecView.state.doc.lineAt(el.selectionStart).number),4);
        const run = async source => {
          await field.evaluate((el,value)=>el.value=value,source);
          await page.locator('#run').click();
          return page.locator('#output').innerText();
        };
        await run('CREATE TABLE mots(val); CREATE TABLE journal(val); CREATE TEMP TABLE saisie(n);');
        await run("CREATE TRIGGER note AFTER INSERT ON mots BEGIN INSERT INTO journal VALUES ('a;b'); INSERT INTO journal VALUES (new.val); END;");
        await run("BEGIN; INSERT INTO mots VALUES ('été'); INSERT INTO saisie VALUES (8);");
        assert.match(await run('SELECT n FROM saisie;'), /8/);
        await run('COMMIT;');
        assert.match(await run('SELECT val FROM journal;'), /a;b[\s\S]*été/);
        assert.match(await run('PRAGMA foreign_keys;'), /foreign_keys\s+1/);
        await page.reload();
        assert.match(await run('SELECT val FROM mots;'), /été/);
      }
      if(lab==='python'){
        await field.evaluate(el=>el.value='x = 1\nprint(missing_tec)');
        await page.locator('#run').click();await page.locator('#output button').click({timeout:45000});
        assert.equal(await field.evaluate(el=>el.tecView.state.doc.lineAt(el.selectionStart).number),2);
      }
      await page.close();
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
