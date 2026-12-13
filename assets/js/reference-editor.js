(() => {
  'use strict';
  const root=document.querySelector('.reference');
  if(!root)return;
  const {glossary,diagnostics,tables,labels,titleFields,allowed}=window.ReferenceData;
  const lex=root.id==='lexicon', kind=root.id, build=lex?glossary:diagnostics;
  const $=id=>document.getElementById('ref-'+id);
  const icons={language:'translate',theme:'folder2',chapter:'journal',sub:'collection',term:'type',group:'folder2',error:'exclamation-circle'};
  const open=new Set();
  let model, tree, selected, base, installedVersion, dirty=false, editingLang='fr', dragging;
  function element(tag,text,cls){
    const node=document.createElement(tag);
    if(text!=null)node.textContent=text;
    if(cls)node.className=cls;
    return node;
  }
  function button(text,callback,icon){
    const node=element('button',text);
    node.type='button';node.onclick=callback;
    if(icon){const i=element('i',null,'bi bi-'+icon);i.setAttribute('aria-hidden','true');node.prepend(i,' ');}
    return node;
  }
  function status(text){$('status').textContent=text;}
  async function request(url,options){
    const response=await fetch(url,{cache:'no-store',...options});
    if(!response.ok || !response.headers.get('Content-Type')?.includes('application/json')){
      const page=new DOMParser().parseFromString(await response.text(),'text/html');
      throw new Error(page.querySelector('.notice')?.textContent || 'Service indisponible. Vérifiez votre connexion à Admin.');
    }
    return response.json();
  }
  const post=(action,fields={})=>request('./',{method:'POST',body:new URLSearchParams({action,csrf:root.dataset.csrf,...fields})});
  function action(fn){
    return async()=>{
      if(root.inert)return;
      root.inert=true;
      try{await fn();}catch(e){status(e.message);}finally{root.inert=false;}
    };
  }
  function setDirty(value){
    dirty=value;
    $('preview').disabled=!value;
    $('publish').disabled=!value;
    $('summary').hidden=true;
  }
  function mark(){
    setDirty(true);
    status('Modifications non enregistrées');
  }
  function path(n){const names=[];for(;n;n=n.parent)names.unshift(n.title||labels[n.kind]);return names.join(' › ');}
  function reveal(n){for(let p=n?.parent;p;p=p.parent)open.add(p.key);}
  function select(key,focus=false){
    selected=key;const n=tree.nodes.get(key);reveal(n);drawTree();drawSheet();
    if(focus)$('detail').querySelector('input,textarea,button')?.focus();
  }
  function rebuild(key){
    tree=model.tree();
    select(tree.nodes.has(key)?key:tree.roots[0]?.key);
  }
  function load(data,previous){
    const incoming=build(data), outline=incoming.tree();
    model=incoming;tree=outline;open.clear();$('search').value='';
    const first=[...tree.nodes.values()].find(n=>lex?n.kind==='term':n.kind==='error' && n.row.group==='python');
    const retained=previous?.kind==='error'
      ? [...tree.nodes.values()].find(n=>n.kind==='error' && n.row.code===previous.row.code && n.row.group===previous.row.group)
      : tree.nodes.get(previous?.key);
    select(retained?.key || first?.key || tree.roots[0]?.key);
  }
  async function current(){
    const data=await request('./?'+kind+'=data');
    load(data,tree?.nodes.get(selected));base=data.base;installedVersion=data.version;setDirty(false);
    $('version').textContent='Version installée '+data.version;
    $('download').hidden=true;
    const count=lex?data.tables.TERMES.length:Object.keys(data.entries).length;
    status(count+(lex?' termes':' explications')+' dans la base installée');
  }
  const normalize=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
  function drawTree(){
    const term=normalize($('search').value.trim()), matches=new Set();
    if(term){
      for(const n of tree.nodes.values()){
        if(normalize([n.title,n.row.explication,n.row.exemple,...Object.values(n.row.texts||{}),...Object.values(n.row.examples||{})].join(' ')).includes(term)){
          for(let p=n;p;p=p.parent)matches.add(p.key);
        }
      }
    }
    function branch(nodes){
      const list=element('ul');
      for(const n of nodes){
        if(term && !matches.has(n.key))continue;
        const li=element('li'), row=element('div',null,'ref-row');
        row.dataset.key=n.key;
        const expanded=Boolean(term || open.has(n.key));
        if(n.children.length){
          const toggle=button('',()=>{if(open.has(n.key))open.delete(n.key);else open.add(n.key);drawTree();},expanded?'chevron-down':'chevron-right');
          toggle.className='ref-toggle';toggle.setAttribute('aria-expanded',String(expanded));toggle.setAttribute('aria-label',(expanded?'Replier ':'Déplier ')+n.title);row.append(toggle);
        }else row.append(element('span',null,'ref-spacer'));
        const name=button(n.title||'Sans titre',()=>select(n.key),icons[n.kind]);
        name.className='ref-node';name.setAttribute('aria-current',n.key===selected?'true':'false');
        name.title=path(n);row.append(name);
        if(allowed[n.kind])row.draggable=true;
        li.append(row);
        if(n.children.length && expanded)li.append(branch(n.children));
        list.append(li);
      }
      return list;
    }
    const content=branch(tree.roots);
    $('tree').replaceChildren(content.children.length?content:element('p',term?'Aucun résultat.':'La structure est vide.','ref-empty'));
  }
  $('search').oninput=()=>{if(tree)drawTree();};
  function move(n,parent,target,after){
    if(!n || !allowed[n.kind]?.includes(parent?.kind) || n.key===target?.key)return;
    try{model.move(n,parent,target,after);mark();$('search').value='';rebuild(n.key);}catch(e){status(e.message);}
  }
  function dropPosition(event){
    const row=event.target.closest('.ref-row'), dest=tree.nodes.get(row?.dataset.key), src=tree.nodes.get(dragging);
    if(!src || !dest || src===dest)return;
    if(allowed[src.kind]?.includes(dest.kind))return {row,src,parent:dest,position:'inside'};
    if(src.kind===dest.kind && dest.parent){
      const rect=row.getBoundingClientRect(),after=event.clientY>rect.top+rect.height/2;
      return {row,src,parent:dest.parent,target:dest,after,position:after?'after':'before'};
    }
  }
  const clearDrop=()=>root.querySelector('[data-drop]')?.removeAttribute('data-drop');
  $('tree').ondragstart=e=>{
    const row=e.target.closest('.ref-row');
    if(!row?.draggable)return;
    dragging=row.dataset.key;e.dataTransfer.setData('text/plain',dragging);e.dataTransfer.effectAllowed='move';
  };
  $('tree').ondragover=e=>{
    clearDrop();const drop=dropPosition(e);
    if(drop){e.preventDefault();e.dataTransfer.dropEffect='move';drop.row.dataset.drop=drop.position;}
  };
  $('tree').ondragleave=e=>{if(!$('tree').contains(e.relatedTarget))clearDrop();};
  $('tree').ondragend=()=>{dragging=null;clearDrop();};
  $('tree').ondrop=e=>{
    const drop=dropPosition(e);clearDrop();dragging=null;
    if(drop){e.preventDefault();move(drop.src,drop.parent,drop.target,drop.after);}
  };

  function field(parent,title,value,write,options={}){
    const label=element('label',title),input=element(options.multiline?'textarea':'input');
    input.value=value??'';input.className='form-control';input.maxLength=options.limit||32000;
    if(options.code){input.classList.add('ref-code');input.spellcheck=false;}
    if(options.multiline)input.rows=options.code?4:3;
    input.oninput=()=>{write(input.value);mark();};
    label.append(input);parent.append(label);return input;
  }
  function create(kind,parent){
    const key=model.create(kind,parent);mark();$('search').value='';tree=model.tree();select(key,true);
  }
  function addActions(host,n){
    const bar=element('div',null,'ref-controls');
    const add=(kind,parent)=>bar.append(button('Ajouter '+({language:'une langue',theme:'un atelier',chapter:'un chapitre',sub:'un sous-chapitre',term:'un terme',error:'une erreur'})[kind],()=>create(kind,parent),'plus'));
    if(lex){
      if(!n || n.kind==='language')add('language',null);
      if(n?.kind==='language')add('theme',n);
      if(n?.kind==='theme')add('chapter',n);
      if(n?.kind==='chapter'){add('sub',n);add('term',n);}
      if(n?.kind==='sub')add('term',n);
      if(n?.kind==='term')add('term',n.parent);
    }else add('error',n.kind==='group'?n:n.parent);
    host.append(bar);
  }
  function placement(host,n){
    if(!allowed[n.kind])return;
    const group=element('details',null,'ref-placement'),summary=element('summary','Déplacer ou réordonner');
    const select=element('select');select.className='form-select';
    for(const dest of tree.nodes.values()){
      if(allowed[n.kind].includes(dest.kind))select.add(new Option(path(dest),dest.key));
    }
    select.value=n.parent.key;
    const label=element('label','Destination');label.append(select);
    const actions=element('div',null,'ref-controls');
    const siblings=n.parent.children.filter(x=>x.kind===n.kind),i=siblings.indexOf(n);
    const up=button('Monter',()=>move(n,n.parent,siblings[i-1],false),'arrow-up');
    const down=button('Descendre',()=>move(n,n.parent,siblings[i+1],true),'arrow-down');
    up.disabled=i===0;down.disabled=i===siblings.length-1;
    actions.append(up,down,button('Déplacer ici',()=>move(n,tree.nodes.get(select.value)),'folder-symlink'));
    group.append(summary,label,actions);host.append(group);
  }
  function drawSheet(){
    const host=$('detail'), n=tree.nodes.get(selected);host.replaceChildren();
    if(!n){addActions(host,null);return;}
    const where=element('p',n.parent?path(n.parent):labels[n.kind],'ref-path');
    const heading=element('h2',n.title||'Sans titre');
    host.append(where,heading);
    const rename=v=>{
      if(n.kind==='error')n.row.code=v;else n.row[titleFields[n.kind]]=v;
      n.title=v;heading.textContent=v||'Sans titre';tree=model.tree();drawTree();
    };
    if(n.kind!=='group')field(host,n.kind==='error'?'Identifiant de l’erreur':labels[n.kind],n.title,rename,{limit:n.kind==='error'?80:32000});
    if(n.kind==='language')field(host,'Code de langue',n.row.code,v=>{n.row.code=v;},{limit:32});
    if(n.kind==='theme')host.append(element('p','Le nom de cet atelier est commun à toutes les langues.','ref-note'));
    if(n.kind==='term'){
      field(host,'Explication',n.row.explication,v=>{n.row.explication=v;},{multiline:true});
      field(host,'Exemple',n.row.exemple,v=>{n.row.exemple=v||null;},{multiline:true,code:true});
    }
    if(n.kind==='error'){
      host.append(element('p','Utilisez l’identifiant signalé par le moteur de l’atelier.','ref-note'));
      const label=element('label','Langue de la fiche'), language=element('select');language.className='form-select';
      for(const [code,title] of Object.entries({fr:'Français',de:'Deutsch',en:'English'}))language.add(new Option(title,code));
      language.value=editingLang;language.onchange=()=>{editingLang=language.value;drawSheet();};label.append(language);host.append(label);
      field(host,'Explication',n.row.texts[editingLang],v=>{n.row.texts[editingLang]=v;},{multiline:true,limit:4000});
      field(host,'Exemple',n.row.examples[editingLang],v=>{n.row.examples[editingLang]=v;},{multiline:true,code:true});
    }
    addActions(host,n);
    if(!['term','error'].includes(n.kind)){
      const items=element('ul',null,'ref-children');
      for(const child of n.children){const li=element('li');li.append(button(child.title,()=>select(child.key),icons[child.kind]));items.append(li);}
      if(n.children.length)host.append(items);
    }
    placement(host,n);
    if(n.kind!=='group'){
      const remove=button('Supprimer '+({language:'la langue',theme:'l’atelier',chapter:'le chapitre',sub:'le sous-chapitre',term:'le terme',error:'l’erreur'})[n.kind],async()=>{
        const scope=n.kind==='theme'?' et son contenu dans toutes les langues':n.children.length?' et tout son contenu':'';
        if(!await TecDialog.confirm('Retirer « '+n.title+' »'+scope+' du brouillon ?'))return;
        model.remove(n,tree);mark();rebuild(n.parent?.key);
      },'trash');remove.className='ref-delete';host.append(remove);
    }
  }

  const preview=data=>lex?post('lex_preview',{tables:JSON.stringify(data.tables),version:data.version,base})
    :post('diagnostics_preview',{contents:JSON.stringify(data),base});
  async function stage(data,source){
    const result=await preview(data); // Validate before replacing the current draft.
    load(data);
    setDirty(Boolean(result.draft));
    $('summary').textContent=result.summary.join('\n');$('summary').hidden=false;
    status(source+(result.draft?' · modifications à enregistrer.':' · base active identique.'));
  }
  const replaceDraft=async()=>!dirty || await TecDialog.confirm('Remplacer les modifications du brouillon en cours ?');
  $('preview').onclick=action(async()=>{
    const result=await preview(model.data());
    setDirty(Boolean(result.draft));
    $('summary').textContent=result.summary.join('\n');$('summary').hidden=false;
    status(result.draft?'Aperçu des modifications à enregistrer.':'La base active est déjà identique.');
  });
  $('publish').onclick=action(async()=>{
    if(!dirty)return;
    status('Enregistrement en cours…');
    const {draft}=await preview(model.data());
    if(!draft){setDirty(false);status('La base active est déjà identique.');return;}
    await post(lex?'lex_publish':'diagnostics_publish',{draft,base});
    setDirty(false);
    try{localStorage.setItem('tec-references:'+new URL('../',location.href).pathname+':'+kind,String(Date.now()));}catch{}
    try{await current();}catch{
      status('Base enregistrée. Rechargez la page pour reprendre l’édition.');
      $('detail').inert=true;$('tree').inert=true;
      return;
    }
    status('Base active enregistrée · version '+installedVersion);
  });
  $('import').onclick=()=>{if(model)$('file').click();};
  $('file').onchange=action(async()=>{
    const file=$('file').files[0];$('file').value='';
    if(!file || !await replaceDraft())return;
    if(file.size>2*1024*1024)throw new Error('La taille maximale est de 2 Mio.');
    let data;
    if(lex && !file.name.toLowerCase().endsWith('.json')){
      const sql=await initSqlJs({locateFile:()=> '../assets/js/dist/sql-js@1.13.0/sql-wasm.wasm'});
      const db=new sql.Database(new Uint8Array(await file.arrayBuffer()));
      try{
        data={tables:{},version:db.exec('PRAGMA user_version')[0].values[0][0]};
        for(const name of Object.values(tables)){
          const query=db.prepare('SELECT * FROM '+name);data.tables[name]=[];
          try{while(query.step())data.tables[name].push(query.getAsObject());}finally{query.free();}
        }
      }finally{db.close();}
    }else data=JSON.parse(await file.text());
    await stage(data,'Import de '+file.name);
  });
  $('check').onclick=action(async()=>{
    $('download').hidden=true;
    const remote=(await post('reference_versions'))[kind];
    if(!Number.isSafeInteger(remote))throw new Error('Version distante inconnue.');
    $('download').hidden=remote<=installedVersion;
    status(remote>installedVersion?'Version '+remote+' disponible sur webe.li.':'Votre base est à jour.');
  });
  $('download').onclick=action(async()=>{
    if(!await replaceDraft())return;
    const data=await post(lex?'lex_remote':'diagnostics_remote');
    if(data.version<=installedVersion)throw new Error('Aucune version plus récente disponible.');
    await stage(data,'Version '+data.version+' téléchargée');$('transfer').open=false;
  });
  if(!lex)$('provided').onclick=action(async()=>{
    const catalogue=await request('./?diagnostics=provided');
    const data=model.data();let added=0;
    for(const key of catalogue.order || Object.keys(catalogue.entries)){
      if(!Object.hasOwn(data.entries,key)){
        data.entries[key]=catalogue.entries[key];data.order.push(key);added++;
      }
      for(const [lang,text] of Object.entries(catalogue.examples?.[key] || {})){
        if(data.entries[key][lang] && !data.examples[key]?.[lang]){
          (data.examples[key] ||= {})[lang]=text;added++;
        }
      }
    }
    if(!added){status('Toutes les fiches et tous les exemples du catalogue sont déjà présents.');return;}
    data.version=Math.max(data.version,catalogue.version);
    await stage(data,'Fiches et exemples manquants ajoutés au brouillon');$('transfer').open=false;
  });
  $('restore').onclick=action(async()=>{
    if(!await replaceDraft())return;
    await stage(await request('./?'+kind+'=previous'),'Version précédente chargée');$('transfer').open=false;
  });
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  action(current)();
})();
