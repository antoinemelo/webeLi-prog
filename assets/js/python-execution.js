// Keep the interpreter warm; replace its Worker only after an interruption/failure.
(() => {
  'use strict';
  const run = document.getElementById('run');
  const stop = document.getElementById('stopPython');
  const output = document.getElementById('output');
  const MAX_OUTPUT = 100000;
  const STOP_DELAY = 3500;
  const encoder = new TextEncoder();
  const bridgeUrl = new URL('_bridge/', window.location.href).href;
  let engine = null;
  let active = null;
  let turtleReady;

  function loadTurtle() {
    if (!turtleReady) turtleReady = (async () => {
      for (const file of ['brython.js', 'brython_stdlib.js']) {
        await new Promise((resolve, reject) => {
          const script = document.createElement('script');
          script.src = '../../assets/js/dist/brython@3.15.1/' + file;
          script.onload = resolve;
          script.onerror = () => reject(new Error('Chargement de Turtle impossible.'));
          document.head.append(script);
        });
      }
      await new Promise((resolve, reject) => {
        const ready = () => { clearTimeout(timer); resolve(); };
        const timer = setTimeout(() => {
          window.removeEventListener('tec-turtle-ready', ready);
          reject(new Error('Turtle ne répond pas.'));
        }, 30000);
        window.addEventListener('tec-turtle-ready', ready, {once:true});
        window.brython();
      });
    })().catch(error => { turtleReady = null; throw error; });
    return turtleReady;
  }

  const syntaxHints = {
    MissingOpeningQuote:()=>TecEditor.tr("Il manque le guillemet ouvrant avant le texte à afficher ou à saisir. Entourez le texte avec deux guillemets de même type.", "Vor dem Text fehlt das öffnende Anführungszeichen. Verwenden Sie dasselbe Zeichen vor und nach dem Text.", "The opening quotation mark is missing before the text. Use matching quotation marks around it."),
    MissingClosingQuote:()=>TecEditor.tr("Le texte commence par un guillemet. Ajoutez le guillemet fermant avant la parenthèse.", "Das schließende Anführungszeichen fehlt vor der Klammer.", "Close the quoted text before the closing parenthesis."),
    UnclosedParenthesis:()=>TecEditor.tr("Une parenthèse ouvrante reste ouverte. Ajoutez la parenthèse fermante à la fin de cet appel.", "Eine öffnende Klammer ist noch offen. Schließen Sie den Aufruf mit einer Klammer.", "An opening parenthesis is still open. Add the closing parenthesis at the end of this call."),
  };
  function pythonDiagnostic(kind,detail){
    if(kind==='SyntaxError'){
      if(/unterminated string|EOL while scanning|triple-quoted string/i.test(detail))return 'UnterminatedString';
      if(/does not match opening/i.test(detail))return 'MismatchedDelimiter';
      if(/unmatched ['"]/i.test(detail))return 'UnexpectedCloser';
      if(/was never closed/i.test(detail))return detail.includes("'('")?'UnclosedParenthesis':'UnclosedBracket';
      if (/(?:expected ':'|':' expected) after dictionary key/i.test(detail)) return 'DictionaryColon';
      if (/^expected ':'(?:$| \()/i.test(detail)) return 'MissingColon';
      if (/forgot a comma/i.test(detail)) return 'MissingComma';
    }
    if(kind==='IndentationError'){
      if(/expected an indented block/i.test(detail))return 'ExpectedIndent';
      if(/unexpected indent/i.test(detail))return 'UnexpectedIndent';
    }
    if(kind==='EOFError' && detail==='Saisie annulée')return 'CancelledInput';
    if(kind==='TypeError' && /can only concatenate str.*"(?:int|float)"|unsupported operand type.*\+.*(?:'str'.*'(?:int|float)'|'(?:int|float)'.*'str')/i.test(detail))return 'TextAndNumber';
    if(kind==='TypeError' && /not callable/i.test(detail))return 'NotCallable';
    if(kind==='TypeError' && /missing .*argument/i.test(detail))return 'MissingArgument';
    if(kind==='ValueError' && /invalid literal for int/i.test(detail))return 'InvalidInteger';
    return kind;
  }

  let lastDiagnostic;
  function showDiagnostic(current,locate) {
    const {line,column,detail,hint,suggestion,raw}=current.diagnostic;
    const kind=({VirtualFileNotFoundError:'FileNotFoundError',VirtualFileExistsError:'FileExistsError'})[current.diagnostic.kind] || current.diagnostic.kind;
    const tr=TecEditor.tr;
    const key = hint || pythonDiagnostic(kind,detail);
    const tip=TecEditor.explain('python',key,syntaxHints[key]?.(),false);
    const box=document.createElement('section');box.className='py-diagnostic';
    const title=document.createElement('strong');
    title.textContent=kind==='SyntaxError'?tr('Erreur de syntaxe','Syntaxfehler','Syntax error'):kind;
    const message=document.createElement('p');message.textContent=tip;
    box.append(title,message);
    if(detail && !/^(SyntaxError|IndentationError|TabError)$/.test(kind)){
      const reason=document.createElement('pre');reason.textContent=detail;box.append(reason);
    }
    const sample=suggestion || TecEditor.example('python',key);
    if(sample){
      const label=document.createElement('strong');label.textContent=suggestion ? tr('Ligne corrigée','Korrigierte Zeile','Corrected line') : tr('Exemple','Beispiel','Example');
      const pre=document.createElement('pre');pre.textContent=sample;box.append(label,pre);
    }
    if(line){
      const field=document.getElementById('code'),button=document.createElement('button');
      button.className='btn btn-sm btn-outline-danger';button.type='button';
      button.textContent=tr('Voir la ligne','Zur Zeile','Go to line')+' '+line;
      button.onclick=()=>{
        if(field.value===current.code) TecEditor.locate(field,line,column,tip);
        else button.textContent=tr('Le script a changé. Relancez-le pour retrouver la ligne.','Das Skript wurde geändert. Starten Sie es erneut.','The script has changed. Run it again to locate the line.');
      };
      box.append(button);
      if(locate)button.onclick();
    }
    const details=document.createElement('details'),summary=document.createElement('summary'),trace=document.createElement('pre');
    summary.textContent=tr('Message original de Python','Originalmeldung von Python','Original Python message');
    trace.textContent=raw || detail;details.append(summary,trace);box.append(details);output.append(box);
  }
  document.addEventListener('tec-language-change',() => {
    const box=output.querySelector('.py-diagnostic');
    if (lastDiagnostic && box) {
      const expanded=box.querySelector('details').open;
      box.remove();
      showDiagnostic(lastDiagnostic,false);
      output.querySelector('details').open=expanded;
    }
  });
  document.getElementById('clear').addEventListener('click',() => {
    window.pythonPlots.clear();
    lastDiagnostic=null;
    TecEditor.clear(document.getElementById('code'));
  });

  function message(key) {
    const lang = document.documentElement.lang || 'fr';
    return translations[lang]?.[key] || translations.fr[key];
  }

  function append(text) {
    const atEnd = output.scrollHeight - output.scrollTop - output.clientHeight < 24;
    output.textContent = (output.textContent + text).slice(-MAX_OUTPUT);
    if (atEnd) output.scrollTop = output.scrollHeight;
  }

  function discard(currentEngine) {
    currentEngine.worker.terminate();
    if (engine === currentEngine) engine = null;
  }

  async function bridgeCall(action, data, keepalive = false) {
    const response = await fetch(bridgeUrl + action, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(data), cache: 'no-store', keepalive,
      signal: AbortSignal.timeout(10000)
    });
    if (!response.ok) throw new Error(message('pyBridgeUnavailable'));
    return response.json();
  }

  function closeRelay(relay) {
    if (relay) bridgeCall('close', {token: relay.token}, true).catch(() => {});
  }

  function relayFailed(current) {
    if (active !== current) return;
    append(`${message('pyBridgeUnavailable')}\n`);
    finish(current, true);
  }

  function finish(current, interrupted = false) {
    if (active !== current) return;
    current.input?.abort();
    clearTimeout(current.timer);
    clearInterval(current.heartbeat);
    closeRelay(current.relay);
    if (interrupted) discard(current.engine);
    active = null;
    window.pythonScripts.setExecuting(false);
    run.disabled = false;
    run.removeAttribute('aria-busy');
    stop.hidden = true;
    window.pythonFiles.save();
  }

  async function execute(current) {
    if (active !== current || current.started || !current.engine.ready) return;
    current.started = true;
    if (!current.engine.shared) {
      try {
        const {token} = await bridgeCall('open', {});
        if (typeof token !== 'string') throw new Error('Invalid relay session');
        const relay = {token, url: bridgeUrl};
        if (active !== current) { closeRelay(relay); return; }
        current.relay = relay;
        current.heartbeat = setInterval(() => {
          bridgeCall('touch', {token}).catch(() => relayFailed(current));
        }, 30000);
      } catch (_) {
        // A static server can still run calculations without the optional bridge.
      }
    }
    if (active !== current) return;
    current.engine.worker.postMessage({type: 'run', code: current.code, files: current.files,
      relay: current.relay, bridgeError: message('pyBridgeUnavailable')});
  }

  function prepare() {
    if (engine) return engine;
    const shared = window.crossOriginIsolated && typeof SharedArrayBuffer !== 'undefined'
      ? new SharedArrayBuffer(8 * 1024 * 1024 + 8) : null;
    const worker = new Worker('worker.js?v=tec-python-315');
    const prepared = engine = {worker, shared, ready: false};
    function failed(text) {
      if (engine !== prepared) return;
      if (active?.engine === prepared) {
        append(`${message('pyExecutionError')}\n${text}\n`);
        finish(active, true);
      } else discard(prepared);
    }
    worker.onmessage = ({data}) => {
      if (engine !== prepared) return;
      if (data.type === 'ready') {
        prepared.ready = true;
        if (active?.engine === prepared) execute(active);
        return;
      }
      if (data.type === 'error') {
        failed(data.text);
        return;
      }
      const current = active;
      if (!current || current.engine !== prepared) return;
      if (data.type === 'diagnostic') {
        current.diagnostic = data;
      } else if (data.type === 'figure') window.pythonPlots.show(data.figure);
      else if (data.type === 'output') append(data.text);
      else if (data.type === 'request') handleRequest(current, data);
      else if (data.type === 'done') {
        if (current.diagnostic) {
          lastDiagnostic = current;
          showDiagnostic(current,true);
        } else if (data.line) window.highlight_error_line(data.line);
        finish(current);
      }
    };
    worker.onerror = event => {
      event.preventDefault();
      failed(event.message);
    };
    worker.postMessage({type: 'init', shared});
    return prepared;
  }

  function prewarm() {
    // A preload failure must not disable the page. The next click retries it.
    try { prepare(); } catch (_) { if (engine) discard(engine); }
  }

  function answer(current, requestId, response) {
    if (active !== current) return;
    let encoded = encoder.encode(JSON.stringify(response));
    if (encoded.length > 8 * 1024 * 1024) {
      encoded = encoder.encode(JSON.stringify({error: {type: 'ValueError', message: message('pyFileTooLarge')}}));
    }
    if (current.relay) {
      bridgeCall('answer', {token: current.relay.token, id: requestId,
        response: JSON.parse(new TextDecoder().decode(encoded))}).catch(() => relayFailed(current));
      return;
    }
    if (!current.engine.shared) return;
    const control = new Int32Array(current.engine.shared, 0, 2);
    const data = new Uint8Array(current.engine.shared, 8);
    data.set(encoded);
    Atomics.store(control, 1, encoded.length);
    Atomics.store(control, 0, 1);
    Atomics.notify(control, 0);
  }

  async function handleRequest(current, event) {
    const {kind, payload, id} = event;
    try {
      let value;
      if (kind === 'file_read') value = window.pythonFiles.read(payload.name);
      else if (kind === 'file_write') window.pythonFiles.update(payload.name, payload.content);
      else if (kind === 'sqlite_read') {
        const record = WorkshopSQLite.read(payload.name);
        if (record && !payload.revision) window.pythonScripts.usedDatabase(payload.name);
        value = record && record.revision === payload.revision ? {unchanged:true} : record;
      } else if (kind === 'sqlite_save') {
        value = await WorkshopSQLite.locked(payload.name, () => {
          if (active !== current) throw new Error(message('pyInterrupted'));
          return WorkshopSQLite.save(payload.name, payload.revision, payload.data);
        });
        if (!payload.revision && active === current) window.pythonScripts.usedDatabase(payload.name);
      } else if (kind === 'input') {
        current.input = new AbortController();
        value = await TecDialog.prompt(payload.message, '', current.input.signal);
        current.input = null;
      }
      else if (kind === 'turtle') {
        await loadTurtle();
        if (active !== current) return;
        answer(current, id, JSON.parse(window.pythonTurtleRequest(JSON.stringify(payload))));
        return;
      } else throw new Error('Requête Python inconnue.');
      answer(current, id, {value: value ?? null});
    } catch (error) {
      answer(current, id, {error: {type: 'RuntimeError', message: error.message || String(error)}});
    }
  }

  run.addEventListener('click', () => {
    if (active || window.pythonScripts.busy()) return;
    output.textContent = '';
    lastDiagnostic = null;
    window.pythonPlots.clear();
    window.highlight_error_line(0);
    window.TecEditor?.clear(document.getElementById('code'));
    window.pythonTurtleReset?.();
    run.disabled = true;
    run.setAttribute('aria-busy', 'true');
    window.pythonScripts.setExecuting(true);
    stop.hidden = true;
    let current;
    try {
      current = active = {engine: prepare(), timer: null, started: false,
        code: document.getElementById('code').value, files: window.pythonFiles.serialize()};
      current.timer = setTimeout(() => {
        if (active === current) stop.hidden = false;
      }, STOP_DELAY);
      execute(current);
    } catch (error) {
      append(`${message('pyExecutionError')}\n${error.message}\n`);
      if (current) finish(current, true);
      else {
        if (engine) discard(engine);
        window.pythonScripts.setExecuting(false);
        run.disabled = false;
        run.removeAttribute('aria-busy');
      }
    }
  });

  function interrupt() {
    if (!active) return;
    finish(active, true);
    append(`\n${message('pyInterrupted')}\n`);
    prewarm();
  }
  stop.addEventListener('click', interrupt);
  // Capture also works when an editor completion menu handles Escape itself.
  window.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || event.isComposing || !active) return;
    event.preventDefault();
    interrupt();
  }, true);
  window.addEventListener('pagehide', () => {
    if (active) finish(active, true);
    if (engine) discard(engine);
  });
  if (!window.tecDesktopFiles) {
    window.addEventListener('pageshow', prewarm);
    prewarm();
  }
})();
