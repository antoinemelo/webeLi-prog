// This thread can be terminated even while Python never yields.
'use strict';
let control;
let bytes;
let output = '';
let lastOutput = 0;
let initializing = false;
let ready = false;
let running = false;
let relay = null;
let requestId = 0;
let bridgeError = '';
const decoder = new TextDecoder();
const MAX_OUTPUT = 100000;

function flushOutput(force = false) {
  if (output && (force || performance.now() - lastOutput >= 100)) {
    self.postMessage({type: 'output', text: output});
    output = '';
    lastOutput = performance.now();
  }
}

self.workshopOutput = text => {
  output = (output + text).slice(-MAX_OUTPUT);
  flushOutput();
};
self.workshopRequest = (kind, json) => {
  flushOutput(true);
  if (!control) {
    if (!relay) return JSON.stringify({error: {type: 'RuntimeError', message: bridgeError}});
    const id = ++requestId;
    self.postMessage({type: 'request', id, kind, payload: JSON.parse(json)});
    try {
      // Only this terminable Worker waits. The UI stays responsive over HTTP LAN.
      while (true) {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', relay.url + 'wait', false);
        xhr.setRequestHeader('Content-Type', 'application/json');
        xhr.send(JSON.stringify({token: relay.token, id}));
        if (xhr.status !== 200) throw new Error(bridgeError);
        const result = JSON.parse(xhr.responseText);
        if (result.response) return JSON.stringify(result.response);
        if (!result.pending) throw new Error(bridgeError);
      }
    } catch (_) {
      return JSON.stringify({error: {type: 'RuntimeError', message: bridgeError}});
    }
  }
  Atomics.store(control, 0, 0);
  self.postMessage({type: 'request', kind, payload: JSON.parse(json)});
  Atomics.wait(control, 0, 0);
  // TextDecoder accepts ordinary buffers, not a view over shared memory.
  return decoder.decode(new Uint8Array(bytes.subarray(0, Atomics.load(control, 1))));
};
self.workshopFigure = json => self.postMessage({type:'figure', figure:JSON.parse(json)});
self.workshopDiagnostic = (kind, detail, line, column, hint, suggestion, raw) => {
  self.postMessage({type:'diagnostic', kind, detail, line, column, hint, suggestion, raw});
};
self.workshopFinished = line => {
  flushOutput(true);
  running = false;
  self.postMessage({type: 'done', line: Number.isInteger(line) ? line : null});
};
self.workshopReady = () => {
  ready = true;
  self.postMessage({type: 'ready'});
};

async function initialize(shared) {
  if (shared) {
    control = new Int32Array(shared, 0, 2);
    bytes = new Uint8Array(shared, 8);
  }
  try {
    const runtime = new URL('../../assets/js/dist/brython@3.15.1/', self.location.href);
    self.__BRYTHON__ = {brython_path: runtime.href};
    importScripts(new URL('brython.js', runtime).href, new URL('brython_stdlib.js', runtime).href);
    __BRYTHON__.handle_error = error => {
      flushOutput(true);
      self.postMessage({type: 'error', text: String(error.message || error)});
    };
    const sqlitePath = new URL('../../assets/js/dist/sql-js@1.13.0/', self.location.href);
    importScripts('../../assets/js/workshop-sqlite.js', 'sqlite-worker.js', new URL('sql-wasm.js', sqlitePath).href);
    const sqliteReady = initSqlJs({locateFile: file => new URL(file, sqlitePath).href});
    const modules = ['sqlite3', 'virtual_files', 'execution', 'worker_runtime',
      'matplotlib/__init__', 'matplotlib/lines', 'matplotlib/pyplot',
      'dist/tabulate@0.10.0/tabulate/__init__',
      ...['__init__', 'more', 'recipes'].map(file => 'dist/more-itertools@10.5.0/more_itertools/' + file)];
    const sources = await Promise.all(modules.map(async name => {
      const response = await fetch(`${name}.py${self.location.search}`);
      if (!response.ok) throw new Error(`Chargement impossible : ${name}.py`);
      const isPackage = name.endsWith('/__init__');
      const module = name.replace(/^dist\/[^/]+\//, '').replace(/\/__init__$/, '').replaceAll('/', '.');
      const entry = ['.py', await response.text(), []];
      if (isPackage) entry.push(1);
      return [module, entry];
    }));
    sqliteEngine = await sqliteReady;
    __BRYTHON__.update_VFS(Object.fromEntries(sources));
    brython({debug: 1, indexedDB: false});
    __BRYTHON__.runPythonSource('import worker_runtime', {id: 'workshop_worker'});
  } catch (error) {
    flushOutput(true);
    self.postMessage({type: 'error', text: String(error.message || error)});
  }
}

self.onmessage = event => {
  if (event.data.type === 'init' && !initializing) {
    initializing = true;
    initialize(event.data.shared);
  } else if (event.data.type === 'run' && ready && !running) {
    running = true;
    relay = event.data.relay || null;
    requestId = 0;
    bridgeError = event.data.bridgeError;
    output = '';
    lastOutput = performance.now() - 100;
    try {
      self.workshopRun(event.data.code, event.data.files);
    } catch (error) {
      flushOutput(true);
      self.postMessage({type: 'error', text: String(error.message || error)});
    } finally { closeSQLiteConnections(); }
  }
};
