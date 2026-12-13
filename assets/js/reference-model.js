// Keep database IDs and parent relationships intact while editing a local draft.
(() => {
  'use strict';
  const labels={language:'Langue',theme:'Atelier',chapter:'Chapitre',sub:'Sous-chapitre',term:'Terme',group:'Atelier',error:'Erreur'};
  const tables={language:'LANGUES',theme:'THEMES',chapter:'CHAPITRES',sub:'SOUS_CHAPITRES',term:'TERMES'};
  const titleFields={language:'nom',theme:'nom',chapter:'titre',sub:'titre',term:'terme'};
  const groups={css:'CSS',html:'HTML',javascript:'JavaScript',markdown:'Markdown',python:'Python',sql:'SQL'};
  const allowed={chapter:['theme'],sub:['chapter'],term:['chapter','sub'],error:['group']};
  const compare = new Intl.Collator('fr', {numeric:true, sensitivity:'base'}).compare;

  function outline(){
    const nodes=new Map(), roots=[];
    function add(key,kind,parent,row,title){
      const node={key,kind,parent,row,title,children:[]};
      nodes.set(key,node);
      (parent ? parent.children : roots).push(node);
      return node;
    }
    return {nodes,roots,add};
  }

  function glossary(data){
    const rows=data.tables;
    if(!rows || !Object.values(tables).every(name=>Array.isArray(rows[name])))throw new Error('Les cinq tables du lexique sont requises.');
    function tree(){
      const t=outline();
      for(const lang of rows.LANGUES){
        const root=t.add('language:'+lang.id,'language',null,lang,lang.nom);
        for(const theme of rows.THEMES)t.add('theme:'+lang.id+':'+theme.id,'theme',root,theme,theme.nom);
      }
      function insert(kind,row,parent){
        if(!parent)throw new Error('Parent introuvable pour '+labels[kind]+' '+row.id+'.');
        t.add(kind+':'+row.id,kind,parent,row,row[titleFields[kind]]);
      }
      for(const r of rows.CHAPITRES)insert('chapter',r,t.nodes.get('theme:'+r.id_langue+':'+r.id_theme));
      for(const r of rows.SOUS_CHAPITRES)insert('sub',r,t.nodes.get('chapter:'+r.id_chapitre));
      for(const r of rows.TERMES)insert('term',r,r.id_souschapitre==null ? t.nodes.get('chapter:'+r.id_chapitre) : t.nodes.get('sub:'+r.id_souschapitre));
      t.roots.sort((a,b)=>compare(a.title,b.title));
      for(const n of t.nodes.values())n.children.sort((a,b)=>{
        if(a.kind!==b.kind)return a.kind==='term'?-1:1;
        if(a.kind==='theme')return compare(a.title,b.title);
        return (a.row.rang??0)-(b.row.rang??0) || a.row.id-b.row.id;
      });
      return t;
    }
    function setParent(kind,r,dest){
      if(kind==='chapter'){r.id_theme=dest.row.id;r.id_langue=dest.parent.row.id;}
      if(kind==='sub'){
        r.id_chapitre=dest.row.id;
        for(const term of rows.TERMES)if(term.id_souschapitre===r.id && term.id_chapitre!==null)term.id_chapitre=dest.row.id;
      }
      if(kind==='term'){
        r.id_chapitre=dest.kind==='sub'?dest.row.id_chapitre:dest.row.id;
        r.id_souschapitre=dest.kind==='sub'?dest.row.id:null;
      }
    }
    function create(kind,parent){
      const list=rows[tables[kind]];
      const id=list.reduce((m,r)=>Math.max(m,r.id),0)+1;
      const row={id,[titleFields[kind]]:({language:'Nouvelle langue',theme:'Nouvel atelier',chapter:'Nouveau chapitre',sub:'Nouveau sous-chapitre',term:'Nouveau terme'})[kind]};
      if(kind==='language')row.code='';
      if(kind==='theme'){
        let i=2;
        while(list.some(r=>r.nom===row.nom))row.nom='Nouvel atelier '+i++;
      }
      if(allowed[kind]){
        row.rang=parent.children.filter(n=>n.kind===kind).reduce((m,n)=>Math.max(m,n.row.rang||0),0)+1;
        setParent(kind,row,parent);
      }
      if(kind==='term')Object.assign(row,{explication:'',exemple:null});
      list.push(row);
      return kind==='theme'?'theme:'+parent.row.id+':'+id:kind+':'+id;
    }
    function move(n,dest,target,after){
      const others=dest.children.filter(x=>x.kind===n.kind && x.key!==n.key);
      const index=target?others.findIndex(x=>x.key===target.key)+Number(after):others.length;
      others.splice(index,0,n);
      setParent(n.kind,n.row,dest);
      others.forEach((x,i)=>{x.row.rang=i+1;});
    }
    function remove(n,t){
      const removed=new Map(Object.keys(tables).map(k=>[k,new Set()]));
      function collect(x){
        // Themes are shared across languages. Removing a language only removes its chapters.
        if(n.kind!=='language' || x.kind!=='theme')removed.get(x.kind).add(x.row.id);
        x.children.forEach(collect);
      }
      if(n.kind==='theme'){
        for(const x of t.nodes.values())if(x.kind==='theme' && x.row.id===n.row.id)collect(x);
      }else collect(n);
      for(const [kind,ids] of removed)rows[tables[kind]]=rows[tables[kind]].filter(r=>!ids.has(r.id));
    }
    return {tree,create,move,remove,data:()=>({version:data.version??0,tables:rows})};
  }

  function diagnostics(data){
    if(data.format!=='tec-diagnostics-1' || !data.entries)throw new Error('Format des explications inconnu.');
    const keys=data.order || Object.keys(data.entries);
    let serial=0;
    const items=keys.map(key=>{
      const [group,code]=key.split('.');
      return {id:++serial,group,code,texts:{...data.entries[key]},examples:{...data.examples?.[key]}};
    });
    function tree(){
      const t=outline();
      for(const [key,name] of Object.entries(groups))t.add('group:'+key,'group',null,{code:key},name);
      for(const item of items)t.add('error:'+item.id,'error',t.nodes.get('group:'+item.group),item,item.code);
      return t;
    }
    function create(kind,parent){
      const row={id:++serial,group:parent.row.code,code:'NouvelleErreur',texts:{},examples:{}};
      let suffix=2;
      while(items.some(x=>x.group===row.group && x.code===row.code))row.code='NouvelleErreur'+suffix++;
      items.push(row);
      return 'error:'+row.id;
    }
    function move(n,dest,target,after){
      if(items.some(x=>x!==n.row && x.group===dest.row.code && x.code===n.row.code))throw new Error('Cet atelier contient déjà cette erreur.');
      items.splice(items.indexOf(n.row),1);
      n.row.group=dest.row.code;
      items.splice(target?items.indexOf(target.row)+Number(after):items.length,0,n.row);
    }
    function serialize(){
      const entries={},examples={},order=[];
      for(const r of items){
        if(!/^[A-Za-z][A-Za-z0-9_]{0,79}$/.test(r.code))throw new Error('Identifiant d’erreur invalide dans '+groups[r.group]+'.');
        const key=r.group+'.'+r.code;
        if(Object.hasOwn(entries,key))throw new Error('Identifiant dupliqué : '+key);
        const texts=Object.fromEntries(Object.entries(r.texts).filter(([,v])=>v.trim()));
        if(!Object.keys(texts).length)throw new Error('Ajoutez une explication pour '+key+'.');
        entries[key]=texts;order.push(key);
        const samples=Object.fromEntries(Object.entries(r.examples).filter(([,v])=>v.trim()));
        if(Object.keys(samples).length)examples[key]=samples;
      }
      return {format:data.format,version:data.version,entries,examples,order};
    }
    return {tree,create,move,remove:n=>items.splice(items.indexOf(n.row),1),data:serialize};
  }
  window.ReferenceData={glossary,diagnostics,tables,labels,titleFields,allowed};
})();
