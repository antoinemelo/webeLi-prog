(() => {
  'use strict';
  Theme.init({canWrite:false});
  const $ = id => document.getElementById(id);
  const workshops = {css:'CSS', html:'HTML', javascript:'JavaScript', markdown:'Markdown', python:'Python', sql:'SQL'};
  const translations = {
    fr:{
      title:'Erreurs courantes', glossary:'Lexique', guide:'Guide utilisateur', print:'Imprimer / PDF', language:'Langue',
      workshop:'Atelier', contents:'Ateliers', all:'Tous les ateliers', search:'Rechercher une erreur', example:'Exemple',
      one:'fiche', many:'fiches', empty:'Aucune fiche ne correspond à cette recherche.', unavailable:'Impossible de charger les explications.'
    },
    de:{
      title:'Häufige Fehler', glossary:'Glossar', guide:'Benutzerhandbuch', print:'Drucken / PDF', language:'Sprache',
      workshop:'Werkstatt', contents:'Werkstätten', all:'Alle Werkstätten', search:'Fehler suchen', example:'Beispiel',
      one:'Eintrag', many:'Einträge', empty:'Keine passenden Einträge gefunden.', unavailable:'Die Erklärungen konnten nicht geladen werden.'
    },
    en:{
      title:'Common errors', glossary:'Glossary', guide:'User guide', print:'Print / PDF', language:'Language',
      workshop:'Workshop', contents:'Workshops', all:'All workshops', search:'Search errors', example:'Example',
      one:'entry', many:'entries', empty:'No entries match your search.', unavailable:'The explanations could not be loaded.'
    }
  };
  const params = new URLSearchParams(location.search);
  const compact = params.get('source') === 'atelier';
  const originWorkshop = params.get('origine') ?? params.get('atelier') ?? '';
  document.body.classList.toggle('reference-compact',compact);
  let preferred;
  try { preferred = localStorage.getItem('lang'); } catch { /* Storage is optional. */ }
  const lang = params.get('lang') || preferred || navigator.language.split('-')[0].toLowerCase();
  $('locale').value = Object.hasOwn(translations,lang) ? lang : 'fr';
  function node(tag,text,className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }
  for (const [value,name] of Object.entries({'':'',...workshops})) {
    $('workshop').add(new Option(name,value));
    const button = node('button',name,'list-group-item list-group-item-action');
    button.type = 'button';
    button.value = value;
    button.addEventListener('click',() => {
      $('workshop').value = value;
      changeFilter();
    });
    $('toc').append(button);
  }
  const workshop = (params.get('atelier') || '').toLowerCase();
  $('workshop').value = Object.hasOwn(workshops,workshop) ? workshop : '';
  const normal = value => value.toLocaleLowerCase().normalize('NFD').replace(/\p{M}/gu,'');
  let data;
  function labels() {
    const lang = $('locale').value, t = translations[lang];
    document.documentElement.lang = lang;
    document.title = t.title + ' · ' + document.title.split(' · ').pop();
    document.querySelector('h1').textContent = $('brand-title').textContent = t.title;
    $('glossary-link').textContent = $('workshop-glossary').querySelector('span').textContent = t.glossary;
    const glossaryQuery = new URLSearchParams({lang});
    $('glossary-link').href = 'lexique.html?'+glossaryQuery;
    if (originWorkshop) glossaryQuery.set('atelier',originWorkshop);
    $('workshop-glossary').href = 'index.html?'+glossaryQuery;
    $('user-guide').textContent = t.guide;
    $('print').querySelector('span').textContent = t.print;
    $('toc-title').textContent = t.contents;
    $('workshop-label').textContent = t.workshop;
    $('search-label').textContent = t.search;
    $('locale-label').textContent = t.language;
    $('workshop').options[0].text = $('toc').firstElementChild.textContent = t.all;
    for (const button of $('toc').children) {
      button.setAttribute('aria-current',String(button.value === $('workshop').value));
    }
  }

  function entry(key,code,message,sample,used) {
    const explanation = node('p',message,'explication');
    explanation.lang = used;
    let container, body;
    if (compact) {
      container = node('div',null,'accordion-item');
      const id = 'error-'+key.replace('.','-');
      const heading = node('h3',null,'accordion-header');
      const button = node('button',code,'accordion-button collapsed');
      button.type = 'button';
      button.dataset.bsToggle = 'collapse';
      button.dataset.bsTarget = '#'+id;
      button.setAttribute('aria-expanded','false');
      button.setAttribute('aria-controls',id);
      heading.append(button);
      const panel = node('div',null,'accordion-collapse collapse');
      panel.id = id;
      body = node('div',null,'accordion-body');
      panel.append(body);
      container.append(heading,panel);
      body.append(explanation);
    } else {
      container = node('article',null,'term');
      const description = node('div');
      description.append(node('h3',code),explanation);
      container.append(description);
      body = container;
    }
    if (sample) {
      const pre = node('pre',null,'exemple');
      pre.setAttribute('aria-label',translations[$('locale').value].example);
      pre.lang = used;
      pre.append(node('code',sample));
      body.append(pre);
    }
    return container;
  }

  function render() {
    const lang = $('locale').value, t = translations[lang];
    const filter = $('workshop').value, query = normal($('search').value.trim());
    const groups = new Map();
    let count = 0;
    for (const key of data?.order || Object.keys(data?.entries || {})) {
      const [group,code] = key.split('.');
      if (filter && group !== filter) continue;
      const texts = data.entries[key], used = texts[lang] ? lang : texts.fr ? 'fr' : Object.keys(texts)[0];
      const message = texts[used], sample = data.examples?.[key]?.[used] || '';
      if (query && !normal([key,message,sample].join(' ')).includes(query)) continue;
      if (!groups.has(group)) groups.set(group,document.createDocumentFragment());
      groups.get(group).append(entry(key,code,message,sample,used));
      count++;
    }
    const sections = [];
    for (const [group,name] of Object.entries(workshops)) {
      if (!groups.has(group)) continue;
      const section = node('section');
      const list = node('div',null,compact ? 'accordion' : '');
      list.append(groups.get(group));
      section.append(node('h2',name),list);
      sections.push(section);
    }
    $('results').replaceChildren(...sections);
    if (!data) $('count').textContent = t.unavailable;
    else $('count').textContent = count ? count+' '+(count===1 ? t.one : t.many) : t.empty;
  }
  async function refresh() {
    try {
      const response = await fetch('diagnostics.json',{cache:'no-store'});
      if (!response.ok) throw new Error(String(response.status));
      data = await response.json();
    } catch { data = null; }
    render();
  }
  function changeFilter() {
    const url = new URL(location.href);
    url.searchParams.set('lang',$('locale').value);
    if ($('workshop').value) url.searchParams.set('atelier',$('workshop').value);
    else url.searchParams.delete('atelier');
    if (compact && originWorkshop !== $('workshop').value) url.searchParams.set('origine',originWorkshop);
    else url.searchParams.delete('origine');
    history.replaceState(null,'',url);
    labels();
    render();
  }
  $('print').addEventListener('click',() => window.print());
  $('search').addEventListener('input',render);
  for (const id of ['locale','workshop']) $(id).addEventListener('change',changeFilter);
  if (compact) window.addEventListener('message',e => {
    if (e.source === window.parent && e.data?.action === 'focusSearch') $('search').focus();
  });
  const signal = 'tec-references:'+new URL('../../',location.href).pathname+':diagnostics';
  window.addEventListener('storage',e => { if (e.key === signal) refresh(); });
  window.addEventListener('pageshow',e => { if (e.persisted) refresh(); });
  labels();
  refresh();
})();
