// Exercise a running TEC window through Qt's local, explicitly enabled test port.
const assert = require('node:assert/strict');
const {setTimeout: sleep} = require('node:timers/promises');

const address = process.env.TEC_TEST_CDP;

async function findPage(matches) {
  const deadline = Date.now() + 100_000;
  let urls = [];
  let failure = '';
  while (Date.now() < deadline) {
    try {
      const pages = await (await fetch(address + '/json/list', {signal:AbortSignal.timeout(3000)})).json();
      urls = pages.map(p => p.url);
      const page = pages.find(matches);
      if (page) return page;
      failure = '';
    } catch (error) {
      failure = error.cause?.code || error.message;
    }
    await sleep(200);
  }
  throw Error('Onglet TECd introuvable sur ' + address + '. Pages : ' + JSON.stringify(urls) + '. ' + failure);
}

async function connect(page) {
  const socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => { socket.close(); reject(Error('Connexion à la fenêtre expirée')); }, 20000);
    socket.onopen = () => { clearTimeout(timeout); resolve(); };
    socket.onerror = () => { clearTimeout(timeout); reject(Error('Connexion à la fenêtre interrompue')); };
  });
  let serial = 0;
  const pending = new Map();
  socket.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (!pending.has(msg.id)) return;
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  };
  const call = (method, params) => new Promise((resolve, reject) => {
    const id = ++serial;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(Error(method + ' sans réponse dans ' + page.url));
    }, 30000);
    pending.set(id, result => { clearTimeout(timeout); resolve(result); });
    socket.send(JSON.stringify({id, method, params}));
  });
  const js = async expression => {
    const result = await call('Runtime.evaluate', {expression, returnByValue:true, awaitPromise:true});
    if (result.result?.exceptionDetails) throw Error(result.result.exceptionDetails.exception?.description);
    return result.result?.result.value;
  };
  const until = async expression => {
    for (let i = 0; i < 300; ++i) {
      if (await js(expression)) return;
      await sleep(200);
    }
    throw Error('Attente expirée : ' + expression);
  };
  const closePage = () => socket.send(JSON.stringify({id:++serial, method:'Page.close'}));
  return {socket, call, js, until, closePage};
}

(async () => {
  console.log('Ouverture de la fenêtre TECd.');
  const page = await findPage(p => /^http:\/\/127\.0\.0\.1:\d+\/$/.test(p.url));
  const {socket, call, js, until, closePage} = await connect(page);
  try {
    console.log('Vérification de l’accueil.');
    await until("document.querySelectorAll('.tool-grid a').length === 6");
    assert.equal(await js('window.isSecureContext'),true);
    assert.equal(await js('document.title'), 'TECd');
    assert.equal(await js("document.querySelector('.desktop-downloads').hidden"), true);
    assert.equal(await js("fetch('/admin/').then(()=>false,()=>true)"), true);
    if (process.env.TEC_EXPECT_RESTORE === 'True') {
      assert.equal(await js("localStorage.getItem('tec-smoke')"), 'travail local de l’élève');
      assert.equal(await js("localStorage.getItem('tec-fermeture')"), 'dernière frappe');
      assert((await js("Object.keys(localStorage)")).some(key=>key.includes('sql_editor')));
      console.log("Travaux restaurés dans une autre session depuis le dossier copié.");
      closePage();
      return;
    }
    console.log('Ouverture du compte Admin.');
    await js("document.querySelector('footer a[href=\"admin/\"]').click()");
    const admin = await connect(await findPage(p => p.url === page.url + 'admin/'));
    try {
      await admin.until("!!document.querySelector('#password')");
      await admin.js("document.querySelector('#password').value=" + JSON.stringify(process.env.TEC_TEST_PASSWORD) +
        ";document.querySelector('#password').form.requestSubmit()");
      await admin.until("!!document.querySelector('input[value=check_release]')");
      assert.equal(await js("fetch('/admin/').then(()=>false,()=>true)"), true);
      admin.closePage();
      console.log('Connexion Admin vérifiée dans un profil séparé.');
    } finally { admin.socket.close(); }
    await js("localStorage.setItem('tec-smoke','travail local de l’élève')");
    for(const lab of ['html','javascript','markdown','sql','python','dactylo']){
      await call('Page.navigate',{url:page.url+'labs/'+lab+'/'});
      const ready=lab==='dactylo'?'document.querySelector("#btnStart")?.disabled === false':'!!document.querySelector("#code")?.tecView';
      await until("location.pathname === '/labs/"+lab+"/' && "+ready);
      if(lab==='dactylo'){
        await js("loadCustomText('ab');startExercise();typingArea.value='a';onTypingInput();typingArea.value='ab';onTypingInput()");
        assert.equal(await js("typingArea.disabled"),true);
      }else{
        const ms=await js(`(()=>{
          const field=document.querySelector('#code'), view=field.tecView;
          field.value='ligne de travail\\n'.repeat(5000);
          view.dispatch({selection:{anchor:30500,head:31000}});
          const before=view.state.doc.length,samples=[];
          view.dispatch({...view.state.replaceSelection('élève'),userEvent:'input.type'});
          if(view.state.doc.length!==before-500+5)throw Error('sélection perdue');
          for(let i=0;i<40;i++){
            const at=performance.now();view.dispatch({...view.state.replaceSelection('a'),userEvent:'input.type'});
            samples.push(performance.now()-at);
          }return samples.sort((a,b)=>a-b)[37];
        })()`);
        console.log(lab+' · saisie sur 5 000 lignes, p95 de 40 transactions : '+ms.toFixed(1)+' ms');
        assert(ms < 150, lab + ' : latence excessive lors de la saisie');
        await js("document.querySelector('#code').tecView.focus()");
        await call('Input.insertText', {text:'¤'});
        await until("document.querySelector('#code').tecView.state.doc.toString().includes('¤')");
        if(lab==='python' || lab==='sql'){
          const code=lab==='python'?'print(6 * 7)':'SELECT 6 * 7 AS resultat;';
          await until("!document.querySelector('#run').disabled");
          await js("document.querySelector('#code').value="+JSON.stringify(code)+";document.querySelector('#run').click()");
          await until("document.querySelector('#output')?.textContent.includes('42')");
        }
        // Finish with a loaded document before navigating to the next workshop.
        // Real keyboard input activates the native confirmation for unsaved scripts.
        await js("window.workshopDocuments?.loaded(document.querySelector('#code').value)");
      }
    }
    console.log('Six ateliers vérifiés dans la fenêtre native.');
    await js("localStorage.setItem('tec-fermeture','dernière frappe')");
    closePage();
  }finally{socket.close();}
})().catch(error=>{console.error(error);process.exit(1);});
