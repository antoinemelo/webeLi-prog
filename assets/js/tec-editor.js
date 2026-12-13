// CodeMirror owns the document, selection and undo state. Existing file/project
// adapters access the backing field only when saving, importing or running.
(() => {
  'use strict';
  const cm = window.TecCM;
  if (!cm) return;
  const language = () => document.documentElement.lang.split('-')[0];
  const tr = (fr, de, en) => ({fr, de, en})[language()] || fr;
  const modes = {html: cm.html, css: cm.css, javascript: cm.javascript,
    markdown: cm.markdown, python: cm.python, sql: () => cm.sql({dialect: cm.SQLite})};
  let explanations={}, examples={};
  const referenceUrl=new URL('../aide/diagnostics.json',document.currentScript.src);
  const refreshExplanations=()=>fetch(referenceUrl,{cache:'no-store'}).then(response=>response.json()).then(data=>{
    if(data.format==='tec-diagnostics-1'){explanations=data.entries;examples=data.examples || {};}
  }).catch(()=>{});
  refreshExplanations();
  const signal='tec-references:'+new URL('../../',referenceUrl).pathname+':diagnostics';
  window.addEventListener('storage',e=>{if(e.key===signal)refreshExplanations();});
  window.addEventListener('pageshow',e=>{if(e.persisted)refreshExplanations();});
  function explain(workshop,key,fallback,includeExample=true) {
    if(fallback && !Object.hasOwn(explanations,workshop+'.'+key))return fallback;
    const id=Object.hasOwn(explanations,workshop+'.'+key) ? workshop+'.'+key : workshop+'.default';
    const entry=explanations[id] || {};
    const lang=entry[language()] ? language() : entry.fr ? 'fr' : Object.keys(entry)[0];
    const message=entry[lang] || tr('Vérifiez cette ligne.', 'Diese Zeile prüfen.', 'Check this line.');
    const sample=includeExample && example(workshop,key);
    return sample ? message+'\n'+tr('Exemple','Beispiel','Example')+'\n'+sample : message;
  }
  function example(workshop,key) {
    const id=workshop+'.'+key, texts=explanations[id];
    if (!texts) return '';
    const lang=texts[language()] ? language() : texts.fr ? 'fr' : Object.keys(texts)[0];
    return examples[id]?.[lang] || '';
  }
  const htmlLintUrl=new URL('./dist/codemirror/html-lint.js?v=1',document.currentScript.src);
  const pending = new Set();
  function mount(field, mode, name) {
    if (field.tecView) return field.tecView;
    const primary = field.id === 'code';
    const position = primary && document.getElementById('cursorPos');
    function showPosition(state) {
      if (!position) return;
      const offset = state.selection.main.head;
      const line = state.doc.lineAt(offset);
      const label = `[${line.number},${offset - line.from + 1}]`;
      if (position.textContent !== label) position.textContent = label;
    }
    const initial = field.value;
    const host = document.createElement('div');
    host.className = primary ? 'tec-editor' : 'tec-editor tec-file-editor';
    host.dataset.mode=mode;
    field.after(host);
    field.hidden = true;
    if (primary) field.closest('.editor-wrap').classList.add('tec-editing');
    let timer, dirty = false, moved = false, cachedDoc, cachedText;
    function flush() {
      clearTimeout(timer);
      pending.delete(flush);
      const event = dirty ? 'input' : moved ? 'scroll' : '';
      dirty = moved = false;
      if (event && field.isConnected) field.dispatchEvent(new Event(event, {bubbles:true}));
    }
    function schedule() {
      clearTimeout(timer);
      pending.add(flush);
      timer = setTimeout(flush, 220);
    }
    let stopLint;
    const diagnostics = cm.linter(view => {
      if(mode==='html'){
        stopLint?.();
        return new Promise(resolve=>{
          const worker=new Worker(htmlLintUrl);
          const finish=items=>{worker.terminate();stopLint=null;resolve(items);};
          stopLint=()=>finish([]);
          worker.onmessage=event=>finish(event.data.map(({key,...range})=>({...range,message:explain('html',key)})));
          worker.onerror=()=>finish([]);
          worker.postMessage(view.state.doc.toString());
        });
      }
      const found = [];
      if (!['html','css','javascript','markdown'].includes(mode)) return found;
      if (mode === 'markdown') {
        let open = null;
        for (let i=1; i<=view.state.doc.lines; i++) {
          const line=view.state.doc.line(i), fence=/^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line.text);
          if (!fence) continue;
          if (!open) open={from:line.from,to:line.to,mark:fence[1]};
          else if (fence[1][0]===open.mark[0] && fence[1].length>=open.mark.length && !fence[2].trim()) open=null;
        }
        if (open) found.push({from:open.from,to:open.to,severity:'info',message:explain(mode,'UnclosedFence')});
      } else {
        cm.syntaxTree(view.state).iterate({enter(node) {
          if (node.type.isError && found.length < 12) found.push({from:node.from,to:node.to,severity:'warning',
            message:explain(mode,'SyntaxError')});
        }});
      }
      return found;
    }, {delay:650});
    function forwardFiles(event) {
      if (!event.dataTransfer?.types.includes('Files')) return false;
      const copy = new DragEvent(event.type,{bubbles:true,cancelable:true,dataTransfer:event.dataTransfer});
      field.dispatchEvent(copy);
      if (copy.defaultPrevented) event.preventDefault();
      return copy.defaultPrevented;
    }
    const languageMode = new cm.Compartment();
    const normalLanguage=modes[mode](), largeLanguage=cm.largeLanguages[mode];
    const large=doc=>doc.length>128*1024 || doc.lines>1500;
    const extensions = [cm.setup,
      cm.EditorState.transactionExtender.of(transaction=>{
        if(!transaction.docChanged || large(transaction.startState.doc)===large(transaction.newDoc))return null;
        return {effects:languageMode.reconfigure(large(transaction.newDoc)?largeLanguage:normalLanguage)};
      }), cm.syntaxHighlighting(cm.classHighlighter), cm.syntaxHighlighting(cm.workshopHighlighter), cm.workshopWords(mode), cm.indentUnit.of('    '),
      cm.EditorView.domEventHandlers({dragover:forwardFiles,drop:forwardFiles}),
      cm.keymap.of([cm.indentWithTab]), cm.EditorView.contentAttributes.of({
        'aria-label':name || field.getAttribute('aria-label') || mode, spellcheck:'false'}),
      cm.EditorView.updateListener.of(update => {
        if (update.docChanged) dirty = true;
        if (update.selectionSet) moved = true;
        if (update.docChanged || update.selectionSet) {
          showPosition(update.state);
          schedule();
        }
        if (update.transactions.some(t=>t.isUserEvent('undo') || t.isUserEvent('redo'))) queueMicrotask(flush);
      })];
    extensions.push(cm.EditorView.lineWrapping);
    if (['html','css','javascript','markdown'].includes(mode)) extensions.push(diagnostics);
    const state = doc => cm.EditorState.create({doc,extensions:[extensions,
      languageMode.of(doc.length>128*1024 || doc.split('\n',1501).length>1500 ? largeLanguage : normalLanguage)]});
    const view = new cm.EditorView({parent:host,state:state(initial)});
    field.tecView = view;
    showPosition(view.state);
    view.scrollDOM.addEventListener('scroll', () => { moved=true; schedule(); }, {passive:true});
    const selection = () => view.state.selection.main;
    const pos = n => Math.min(view.state.doc.length, Math.max(0,Number(n)||0));
    const select = (a,b=a,direction) => view.dispatch({selection:direction==='backward'
      ? {anchor:pos(b),head:pos(a)} : {anchor:pos(a),head:pos(b)}});
    Object.defineProperties(field,{
      value:{get() {
        if (cachedDoc!==view.state.doc) {cachedDoc=view.state.doc; cachedText=cachedDoc.toString();}
        return cachedText;
      },set(text) { text=String(text); if (text!==field.value) view.dispatch({changes:{from:0,to:view.state.doc.length,insert:text},selection:{anchor:text.length}}); }},
      selectionStart:{get:()=>selection().from,set:n=>select(n,Math.max(n,selection().to))},
      selectionEnd:{get:()=>selection().to,set:n=>select(Math.min(n,selection().from),n)},
      scrollTop:{get:()=>view.scrollDOM.scrollTop,set:n=>{view.scrollDOM.scrollTop=n;}},
      scrollLeft:{get:()=>view.scrollDOM.scrollLeft,set:n=>{view.scrollDOM.scrollLeft=n;}}
    });
    field.setSelectionRange=select;
    field.focus=()=>view.focus();
    field.setRangeText=(text,from=selection().from,to=selection().to,after='end')=>{
      const end=from+text.length;
      view.dispatch({changes:{from,to,insert:text},selection:{anchor:after==='end'?end:from,head:after==='start'?from:end}});
    };
    field.editorHistory={capture:()=>view.state,restore:saved=>{
      clearTimeout(timer);pending.delete(flush);dirty=moved=false;
      view.setState(saved instanceof cm.EditorState && saved.doc.toString()===field.value ? saved : state(field.value));
      showPosition(view.state);
    }};
    field.disposeEditor=()=>{
      clearTimeout(timer);
      pending.delete(flush);
      stopLint?.();
      view.destroy();
    };
    return view;
  }
  function locate(field,line,column=1,message='') {
    const view=field?.tecView;
    if (!view || !Number.isInteger(line) || line<1 || line>view.state.doc.lines) return;
    const row=view.state.doc.line(line);
    const from=Math.min(row.to,row.from+Math.max(0,column-1));
    view.dispatch(cm.setDiagnostics(view.state,[{from,to:Math.min(row.to,from+1),message,severity:'error'}]));
    view.dispatch({selection:{anchor:from}, effects:[cm.markErrorLine.of(row.from),cm.EditorView.scrollIntoView(from,{y:'center'})]});
    view.focus();
  }
  const flushAll = () => [...pending].forEach(flush=>flush());
  window.addEventListener('pagehide',flushAll,true);
  window.addEventListener('beforeunload',flushAll,true);
  document.addEventListener('visibilitychange',()=>{if(document.hidden) flushAll();});
  function clear(field) {
    const view=field?.tecView;
    if (view) view.dispatch(cm.setDiagnostics(view.state,[]),{effects:cm.markErrorLine.of(null)});
  }
  window.TecEditor={mount,locate,clear,flush:flushAll,tr,explain,example};
  document.addEventListener('DOMContentLoaded',()=>{
    const field=document.getElementById('code'), lab=document.body.dataset.app;
    if (field && modes[lab]) mount(field,lab==='javascript'?'html':lab);
  });
})();
