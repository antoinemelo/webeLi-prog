// Exercise TECd in an installed browser using its test-only debugging port.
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
  const failures = [];
  const requests = new Map();
  socket.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (msg.method === 'Network.requestWillBeSent') {
      try { requests.set(msg.params.requestId, new URL(msg.params.request.url).pathname); } catch {}
    } else if (msg.method === 'Network.loadingFailed' && !msg.params.canceled) {
      failures.push([requests.get(msg.params.requestId), msg.params.errorText]);
    } else if (msg.method === 'Network.responseReceived' && msg.params.response.status >= 400) {
      failures.push([requests.get(msg.params.requestId), msg.params.response.status]);
    } else if (msg.method === 'Runtime.exceptionThrown') {
      failures.push(msg.params.exceptionDetails.exception?.description?.slice(0, 200));
    }
    if (msg.method === 'Page.javascriptDialogOpening' && msg.params.type === 'beforeunload') {
      socket.send(JSON.stringify({id:++serial, method:'Page.handleJavaScriptDialog', params:{accept:true}}));
      return;
    }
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
    const result = await call('Runtime.evaluate', {expression, returnByValue:true, awaitPromise:true, userGesture:true});
    if (result.result?.exceptionDetails) throw Error(result.result.exceptionDetails.exception?.description);
    return result.result?.result.value;
  };
  const until = async expression => {
    for (let i = 0; i < 300; ++i) {
      if (await js(expression)) return;
      await sleep(200);
    }
    const state = await js("({page:location.pathname,ready:document.readyState,title:document.title,editor:!!document.querySelector('#code')})");
    const details = await js("({exercise:document.querySelector('#exerciseDisplay')?.textContent?.slice(0,120),cards:document.querySelectorAll('.exo-card').length,script:typeof onExerciseCardClick})");
    throw Error('Attente expirée : ' + expression + ' · ' + JSON.stringify({state,details,failures:failures.slice(-10)}));
  };
  const closePage = () => socket.send(JSON.stringify({id:++serial, method:'Page.close'}));
  await Promise.all(['Page.enable','Runtime.enable','Network.enable'].map(method => call(method)));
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
    assert.equal(await js("fetch('/admin/').then(r=>r.status===403)"), true);
    if (process.env.TEC_EXPECT_RESTORE === 'True') {
      assert.equal(await js("localStorage.getItem('tec-smoke')"), 'travail local de l’élève');
      assert.equal(await js("localStorage.getItem('tec-fermeture')"), 'dernière frappe');
      assert((await js("Object.keys(localStorage)")).some(key=>key.includes('sql_editor')));
      assert.equal(await js("localStorage.getItem('tec-long')?.length"), 180000);
      await js(`document.querySelector('footer a[href="admin/"]').click()`);
      const login = await connect(await findPage(p => p.url === page.url.replace('127.0.0.1','localhost') + 'admin/'));
      try {
        await login.until("!!document.querySelector('input[value=login]')");
        assert.equal(await login.js("!!document.querySelector('input[value=activate]')"), false);
        login.closePage();
      } finally { login.socket.close(); }
      console.log("Travaux restaurés et compte Admin conservé à la réouverture.");
      closePage();
      return;
    }
    console.log('Ouverture du compte Admin.');
    await js(`document.querySelector('footer a[href="admin/"]').click()`);
    const admin = await connect(await findPage(p => p.url === page.url.replace('127.0.0.1','localhost') + 'admin/'));
    try {
      await admin.until("!!document.querySelector('#password')");
      assert.equal(await admin.js("!!document.querySelector('input[value=activate]')"), true);
      await admin.js("document.querySelector('#password').value=document.querySelector('#confirmation').value=" +
        JSON.stringify(process.env.TEC_TEST_PASSWORD) + ";document.querySelector('#password').form.requestSubmit()");
      await admin.until("!!document.querySelector('input[value=check_release]')");
      assert.equal(await js("fetch('/admin/').then(r=>r.status===403)"), true);
      admin.closePage();
      console.log('Activation à la demande et connexion Admin vérifiées.');
    } finally { admin.socket.close(); }
    await js("localStorage.setItem('tec-smoke','travail local de l’élève')");
    for(const lab of ['html','javascript','markdown','sql','python','dactylo']){
      await call('Page.navigate',{url:page.url+'labs/'+lab+'/'});
      const ready=lab==='dactylo'?'document.querySelector("#btnStart")?.disabled === false':'!!document.querySelector("#code")?.tecView';
      await until("location.pathname === '/labs/"+lab+"/' && "+ready);
      if(lab==='dactylo'){
        const first = await js("fetch('../../assets/js/exercices/' + technicalExercises[0].file).then(r => r.text())");
        assert(first.trim().length > 0);
        assert.equal(await js("referenceText.trim()"), first.replaceAll('\r\n','\n').trim());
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
    console.log('Six ateliers vérifiés dans le navigateur du poste.');
    await until("document.documentElement.dataset.tecWriter === 'ready'");
    await js("addEventListener('pagehide', () => { localStorage.setItem('tec-fermeture','dernière frappe'); localStorage.setItem('tec-long','x'.repeat(180000)); })");
    closePage();
  }finally{socket.close();}
})().catch(error=>{console.error(error);process.exit(1);});
