// Exercise the actual rendered text, in both parsing modes and themes.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE});
  const base=process.env.WORKSHOP_BASE_URL || 'http://127.0.0.1:8000/';
  const cases={
    python:['print(input("Nom"))\nif int("2"):\n    import math',{'print':'red','input':'red','int':'blue','import':'violet'}],
    sql:['SELECT COUNT(*) FROM eleves;',{'SELECT':'blue','COUNT':'red'}],
    html:['<article class="fiche">TEC</article>',{'article':'red','class':'blue'}],
    javascript:['<script>const x = 7;</script>',{'const':'blue'}],
    markdown:['# Atelier\n\n**Texte**',{'Atelier':'heading'}]
  };
  const colours={light:{red:'#cf222e',blue:'#0550ae',violet:'#6f42c1',heading:'#0550ae'},dark:{red:'#ff6b6b',blue:'#60a5fa',violet:'#b48cf2',heading:'#93c5fd'}};
  try{
    for(const [lab,[source,words]] of Object.entries(cases)){
      const page=await browser.newPage({locale:'fr-CH'});
      await page.goto(new URL('labs/'+lab+'/',base).href);
      await page.waitForFunction(()=>document.querySelector('#code')?.tecView);
      for(const large of [false,true]){
        await page.locator('#code').evaluate((f,doc)=>{f.value=doc;f.setSelectionRange(0,0);f.scrollTop=0;},source+(large?'\n'.repeat(1510):''));
        for(const theme of ['light','dark']){
          await page.evaluate(t=>{document.documentElement.dataset.theme=t;},theme);
          for(const [word,role] of Object.entries(words)){
            const colour=colours[theme][role];
            await page.waitForFunction(([word,colour])=>{
              const walker=document.createTreeWalker(document.querySelector('.cm-content'),NodeFilter.SHOW_TEXT);
              const rgb=colour.slice(1).match(/../g).map(h=>parseInt(h,16)).join(', ');
              while(walker.nextNode())if(walker.currentNode.textContent.trim().includes(word) &&
                getComputedStyle(walker.currentNode.parentElement).color==='rgb('+rgb+')')return true;
            },[word,colour],{timeout:2500}).catch(()=>{throw Error([lab,large,theme,word,colour].join(' / '));});
          }
        }
      }
      await page.setViewportSize({width:740,height:880});
      const wrapped=await page.locator('#code').evaluate(async f=>{
        const text='une même ligne '.repeat(60);
        f.value=text;f.setSelectionRange(0,0);
        await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
        const v=f.tecView;
        return v.lineWrapping && v.state.doc.lines===1 && f.value===text && v.coordsAtPos(text.length).top>v.coordsAtPos(0).top;
      });
      assert(wrapped,lab+' retour visuel sans modifier le fichier');
      if(lab==='html'){
        const keys=await page.evaluate(async()=>{
          const worker=new Worker('../../assets/js/dist/codemirror/html-lint.js');
          const inspect=text=>new Promise(resolve=>{
            worker.onmessage=e=>resolve(e.data.map(issue=>issue.key));worker.postMessage(text);
          });
          try{return [await inspect('<p>un<p>deux'),await inspect('<img>'),await inspect('<div a="x>'),
            await inspect('<p id="a"></p><b id="a"></b>'),await inspect('<article/>')];}
          finally{worker.terminate();}
        });
        assert.deepEqual(keys,[[],['ImageAlt','ImageSource'],['UnclosedAttribute'],['DuplicateId'],['SelfClosingTag']]);
      }
      if(lab==='sql'){
        await page.locator('#code').evaluate(f=>f.value='CREATE TABLE mesure (nom TEXT NOT NULL);\nINSERT INTO mesure VALUES (NULL);');
        await page.locator('#run').click();
        await page.waitForFunction(()=>document.getElementById('output').textContent.includes('NOT NULL'));
        const hint=await page.evaluate(()=>fetch('../../assets/aide/diagnostics.json').then(r=>r.json()).then(d=>d.entries['sql.NotNullConstraint'].fr));
        assert((await page.locator('#output').innerText()).includes(hint));
        await page.locator('#output button').click();
        assert.equal(await page.locator('#code').evaluate(f=>f.tecView.state.doc.lineAt(f.selectionStart).number),2);
        assert.match(await page.locator('.cm-line.tec-error-line').textContent(),/^INSERT INTO mesure/);
      }
      if(lab==='python'){
        await page.locator('#code').evaluate(f=>f.value='\n\n\n\nprint(Hello world")');
        await page.locator('#run').click();await page.locator('.py-diagnostic button').click();
        assert.equal(await page.locator('.py-diagnostic > pre').textContent(),'print("Hello world")');
        assert.equal(await page.locator('#code').evaluate(f=>f.selectionStart),10);
        assert((await page.locator('.py-diagnostic p').textContent()).includes('ouvrant'));
        assert((await page.locator('.py-diagnostic details').textContent()).includes('SyntaxError'));
        const loop='for _ in range (3)';
        await page.locator('#code').evaluate((f,line)=>f.value=['# TEC','',line,'    print(42)'].join('\n'),loop);
        await page.locator('#run').click();
        await page.getByRole('button',{name:'Voir la ligne 3'}).click();
        const marked=page.locator('.cm-line.tec-error-line');
        assert.equal(await marked.textContent(),loop);
        assert.equal(await page.locator('.py-diagnostic > pre').textContent(),loop+':');
        assert(!(await page.locator('.py-diagnostic').textContent()).includes('probablement'));
        for(const mode of ['light','dark']){
          await page.evaluate(mode=>Theme.apply(mode),mode);
          const rgba=await marked.evaluate(el=>getComputedStyle(el).backgroundColor);
          const [red,green,blue,alpha]=rgba.match(/[\d.]+/g).map(Number);
          assert(red>green && red>blue && alpha>0 && alpha<1,rgba);
        }
        await page.evaluate(()=>setLang('en'));
        assert.equal(await page.locator('.py-diagnostic > pre').textContent(),loop+':');
        assert((await page.locator('.py-diagnostic').innerText()).includes('Corrected line'));
        await page.evaluate(()=>setLang('de'));
        assert((await page.locator('.py-diagnostic').innerText()).includes('Korrigierte Zeile'));
        await page.locator('#code').evaluate((f,line)=>f.value=line+':\n    print(42)',loop);
        assert.equal(await marked.count(),0);
        await page.locator('#run').click();
        await page.waitForFunction(()=>document.getElementById('output').textContent==='42\n42\n42\n');
        await page.evaluate(()=>setLang('fr'));
        for(const [source,key] of [
          ['x = "incomplet','UnterminatedString'],
          ['if True:\n    print(1)\n  print(2)','IndentationError'],
          ["x = {'a': 1, 'b'}",'DictionaryColon'],
          ['for n in\n    pass','SyntaxError']
        ]){
          await page.locator('#code').evaluate((f,s)=>f.value=s,source);
          await page.locator('#run').click();
          const expected=await page.evaluate(k=>TecEditor.explain('python',k,undefined,false),key);
          await page.locator('.py-diagnostic p').filter({hasText:expected}).waitFor();
        }
      }
      console.log(lab+' couleurs vérifiées');await page.close();
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
