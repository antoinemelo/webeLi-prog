(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const root = byId('lexicon') || byId('diagnostics') || byId('distribution');
  if (!root) return;
  const csrf = root.dataset.csrf;
  async function request(url, options) {
    const response = await fetch(url, {cache:'no-store',...options});
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
      const page = new DOMParser().parseFromString(await response.text(),'text/html');
      throw new Error(page.querySelector('.notice')?.textContent || 'Session expirée ou service indisponible. Rechargez la page.');
    }
    return response.json();
  }
  const post = (action,data={}) => request('./',{method:'POST',body:new URLSearchParams({action,csrf,...data})});
  if (root.id==='distribution') {
    const button=byId('release-upload'), status=byId('release-status');
    button.onclick=async()=>{
      const file=byId('release-file').files[0];
      if (!file || !file.size || file.size>64*1024*1024) {status.textContent='Choisissez un paquet TEC de moins de 64 Mio.';return;}
      button.disabled=true;
      try {
        const upload=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
        for(let offset=0; offset<file.size; offset+=262144){
          const bytes=new Uint8Array(await file.slice(offset,offset+262144).arrayBuffer());
          let raw=''; for(let n=0;n<bytes.length;n+=8192) raw+=String.fromCharCode(...bytes.subarray(n,n+8192));
          const end=offset+bytes.length;
          status.textContent='Dépôt du paquet · '+Math.round(100*end/file.size)+' %';
          const result=await post('release_chunk',{upload,offset,chunk:btoa(raw),final:end===file.size?'1':'0'});
          if (result.revision) {
            status.textContent='Version '+result.version+' vérifiée et disponible. ';
            const form=document.createElement('form');form.method='post';form.action='./';
            for(const [name,value] of Object.entries({csrf,action:'install_release',commit:result.revision})){
              const input=document.createElement('input');input.type='hidden';input.name=name;input.value=value;form.append(input);
            }
            const install=document.createElement('button');install.className='primary';install.textContent='Installer sur cette instance';
            form.append(install);status.after(form);
          }
        }
      } catch(error){status.textContent=error.message;} finally {button.disabled=false;}
    };
    return;
  }

  function setupRemote(kind, check, download, status, version, load) {
    check.onclick=async()=>{
      download.hidden=true;
      try {
        const versions=await post('reference_versions');
        if(!Number.isSafeInteger(versions[kind]))throw new Error('Catalogue des versions indisponible.');
        download.hidden=versions[kind]<=version();
        status.textContent=download.hidden?'Votre base est à jour (version '+version()+').':
          'Version installée '+version()+' · version disponible '+versions[kind]+'.';
      } catch(error){status.textContent=error.message;}
    };
    download.onclick=async()=>{
      download.disabled=true;
      try {
        const data=await post(kind==='lexicon'?'lex_remote':'diagnostics_remote');
        if (!Number.isSafeInteger(data.version) || data.version<=version()) throw new Error('Aucune version plus récente disponible.');
        load(data);status.textContent='Version '+data.version+' téléchargée. Prévisualisez les changements.';
        download.hidden=true;
      } catch(error){status.textContent=error.message;} finally {download.disabled=false;}
    };
  }

  if(root.id==='diagnostics'){
    const el=id=>byId('err-'+id);
    let base, version, candidate, draft;
    const run=handler=>async()=>{try {await handler();}catch(error){el('status').textContent=error.message;}};
    function stage(data){
      if(data?.format!=='tec-diagnostics-1' || !data.entries)throw new Error('Format de base des explications inconnu.');
      candidate=data;draft=null;el('summary').textContent='';el('publish').hidden=true;el('preview').disabled=false;
    }
    async function current(){
      const data=await request('./?diagnostics=data');base=data.base;version=data.version;
      candidate=draft=null;el('publish').hidden=true;el('preview').disabled=true;el('summary').textContent='';
      el('status').textContent='Version installée '+version+' · '+Object.keys(data.entries).length+' explications.';
    }
    setupRemote('diagnostics',el('check'),el('download'),el('status'),()=>version,stage);
    el('file').onchange=run(async()=>{
      const file=el('file').files[0];if(!file || file.size>2*1024*1024)throw new Error('Choisissez une base JSON de moins de 2 Mio.');
      stage(JSON.parse(await file.text()));el('status').textContent='Import chargé en brouillon.';
    });
    el('restore').onclick=run(async()=>{stage(await request('./?diagnostics=previous'));el('status').textContent='Version précédente chargée pour comparaison.';});
    el('preview').onclick=run(async()=>{
      const snapshot=candidate;
      const result=await post('diagnostics_preview',{contents:JSON.stringify(snapshot),base});
      if(snapshot!==candidate)return;
      draft=result.draft;el('summary').textContent=result.summary.join('\n');el('publish').hidden=!draft;
    });
    el('publish').onclick=run(async()=>{if(!draft)return;await post('diagnostics_publish',{base,draft});await current();});
    run(current)();
    return;
  }
  const el = name => byId('lex-'+name);
  let tables, base, draft, source, termDirty=false, generation=0, candidateVersion=0;
  const tableNames=['LANGUES','THEMES','CHAPITRES','SOUS_CHAPITRES','TERMES'];
  const nextId=rows=>rows.reduce((max,r)=>Math.max(max,r.id),0)+1;
  const value=id=>Number(el(id).value);
  function options(id,rows,title,empty) {
    const select=el(id), previous=select.value;
    select.replaceChildren();
    if(empty) select.add(new Option(empty,''));
    for(const row of rows) select.add(new Option(row[title],row.id));
    if([...select.options].some(o=>o.value===previous)) select.value=previous;
  }
  function chapters() {
    options('chapter',tables.CHAPITRES.filter(r=>r.id_theme===value('theme') && r.id_langue===value('lang')),'titre');
    subs();
  }
  function subs() {
    options('sub',tables.SOUS_CHAPITRES.filter(r=>r.id_chapitre===value('chapter')),'titre','Directement dans le chapitre');
    terms();
  }
  function terms() {
    const rows=tables.TERMES.filter(r=>(r.id_chapitre===value('chapter') || (r.id_chapitre==null && r.id_souschapitre===value('sub')))
      && (r.id_souschapitre||0)===value('sub') && r.terme.toLocaleLowerCase().includes(el('search').value.toLocaleLowerCase()));
    options('term',rows.sort((a,b)=>a.rang-b.rang),'terme','Nouveau terme');
    edit();
  }
  function edit() {
    const row=tables.TERMES.find(r=>r.id===value('term'));
    for(const [id,key] of [['name','terme'],['text','explication'],['example','exemple'],['rank','rang']]) el(id).value=row?.[key]??(id==='rank'?1:'');
    el('delete').disabled=!row;
    termDirty=false;
  }
  function invalidate(){generation++;draft=null;el('publish').hidden=true;el('summary').textContent='';}
  function load(data) {
    if (!data.tables || !tableNames.every(key=>Array.isArray(data.tables[key]))) throw new Error('Format de lexique inconnu.');
    tables=data.tables; candidateVersion=data.version??0;
    options('theme',tables.THEMES,'nom');options('lang',tables.LANGUES,'nom');chapters();
    el('fields').disabled=false;invalidate();
  }
  async function current() {
    const data=await request('./?lexicon=data');base=data.base;source=data.version;
    load(data);el('status').textContent='Version locale '+source+' · '+tables.TERMES.length+' termes.';
  }
  const run=fn=>async()=>{try{await fn();}catch(error){el('status').textContent=error.message;}};
  const filtered=(id,fn)=>el(id).addEventListener('change',fn);
  filtered('theme',chapters);filtered('lang',chapters);filtered('chapter',subs);filtered('sub',terms);filtered('term',edit);
  el('search').oninput=terms;
  for(const id of ['theme','lang','chapter','sub']) {
    if(id==='theme' || id==='lang') {
      const button=document.createElement('button');button.type='button';
      button.textContent=id==='theme'?'Ajouter un atelier':'Ajouter une langue';
      el(id).parentNode.after(button);
      button.onclick=()=>{const name=prompt(id==='theme'?'Nom de l’atelier':'Code de langue (fr, de, en…)')?.trim();if(!name)return;
        const rows=id==='theme'?tables.THEMES:tables.LANGUES;
        if(rows.some(r=>(r.code||r.nom)===name))return;
        const row={id:nextId(rows),nom:name};if(id==='lang')row.code=name;
        rows.push(row);options(id,rows,'nom');el(id).value=row.id;chapters();invalidate();};
    } else el('add-'+id).onclick=()=>{
      if(id==='sub' && !value('chapter'))return;
      const titre=prompt(id==='chapter'?'Titre du chapitre':'Titre du sous-chapitre')?.trim();if(!titre)return;
      const rows=id==='chapter'?tables.CHAPITRES:tables.SOUS_CHAPITRES;
      const row={id:nextId(rows),rang:rows.length+1,titre};
      Object.assign(row,id==='chapter'?{id_theme:value('theme'),id_langue:value('lang')}:{id_chapitre:value('chapter')});
      rows.push(row);chapters();el(id).value=row.id;if(id==='chapter')subs();else terms();invalidate();
    };
  }
  function saveTerm(){
    const name=el('name').value.trim(), rank=Number(el('rank').value);
    if(!value('chapter') || !name || !Number.isSafeInteger(rank) || rank<0) throw new Error('Choisissez un chapitre, un terme et un ordre valide.');
    let term=tables.TERMES.find(r=>r.id===value('term'));
    if(!term){term={id:nextId(tables.TERMES)};tables.TERMES.push(term);}
    Object.assign(term,{id_chapitre:value('chapter'),id_souschapitre:value('sub')||null,rang:rank,terme:name,
      explication:el('text').value,exemple:el('example').value});
    invalidate();terms();el('term').value=term.id;edit();
  }
  el('save').onclick=run(saveTerm);
  el('delete').onclick=()=>{tables.TERMES=tables.TERMES.filter(r=>r.id!==value('term'));invalidate();terms();};
  for(const id of ['name','text','example','rank']) el(id).addEventListener('input',()=>{termDirty=true;invalidate();});
  setupRemote('lexicon',el('remote'),el('download'),el('status'),()=>source,load);
  el('restore').onclick=run(async()=>{const data=await request('./?lexicon=previous');load(data);el('status').textContent='Version précédente chargée pour comparaison.';});
  el('file').onchange=run(async()=>{
    const file=el('file').files[0];if(!file || file.size>2*1024*1024)throw new Error('Limite d’import : 2 Mio.');
    if(file.name.toLowerCase().endsWith('.json')) load(JSON.parse(await file.text()));
    else {
      const SQL=await initSqlJs({locateFile:()=> '../assets/js/dist/sql-js@1.13.0/sql-wasm.wasm'});
      const db=new SQL.Database(new Uint8Array(await file.arrayBuffer()));
      try {
        const data={};
        for(const name of tableNames){const query=db.prepare('SELECT * FROM '+name);data[name]=[];
          try {while(query.step())data[name].push(query.getAsObject());}finally{query.free();}}
        const version=db.exec('PRAGMA user_version')[0].values[0][0];
        load({tables:data,version});
      } finally{db.close();}
    }
    el('status').textContent='Import chargé en brouillon.';
  });
  el('preview').onclick=run(async()=>{
    if(!tables)return;
    if(termDirty)saveTerm();
    const previewGeneration=generation;
    const result=await post('lex_preview',{tables:JSON.stringify(tables),version:candidateVersion,base});
    if(generation!==previewGeneration)return;
    draft=result.draft;el('summary').textContent=result.summary.join('\n');el('publish').hidden=!draft;
    el('status').textContent=draft?'Brouillon prêt à publier.':'Le contenu correspond au lexique installé.';
  });
  el('publish').onclick=run(async()=>{if(!draft)return;await post('lex_publish',{base,draft});await current();el('status').textContent='Lexique publié · version '+source;});
  run(current)();
})();
