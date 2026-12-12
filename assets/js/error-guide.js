(() => {
  'use strict';
  Theme.init({canWrite:false});
  const $ = id => document.getElementById(id);
  const workshops = {css:'CSS', html:'HTML', javascript:'JavaScript', markdown:'Markdown', python:'Python', sql:'SQL'};
  const translations = {
    fr:['Erreurs courantes','Lexique','Atelier','Rechercher une erreur','Tous les ateliers','Résultats','Exemple','Impossible de charger les explications.','Langue'],
    de:['Häufige Fehler','Glossar','Werkstatt','Fehler suchen','Alle Werkstätten','Ergebnisse','Beispiel','Die Erklärungen konnten nicht geladen werden.','Sprache'],
    en:['Common errors','Glossary','Workshop','Search errors','All workshops','Results','Example','The explanations could not be loaded.','Language']
  };
  const params = new URLSearchParams(location.search);
  let preferred;
  try { preferred = localStorage.getItem('lang'); } catch { /* Storage is optional. */ }
  const deviceLanguage = navigator.language.split('-')[0].toLowerCase();
  const lang = params.get('lang') || preferred || deviceLanguage;
  $('locale').value = Object.hasOwn(translations,lang) ? lang : 'fr';
  $('workshop').add(new Option('', ''));
  for (const [key,name] of Object.entries(workshops)) $('workshop').add(new Option(name,key));
  const workshop = (params.get('atelier') || '').toLowerCase();
  $('workshop').value = Object.hasOwn(workshops,workshop) ? workshop : '';
  let data;
  const node = (tag,text) => Object.assign(document.createElement(tag),{textContent:text});
  const normal = value => value.toLocaleLowerCase().normalize('NFD').replace(/\p{M}/gu,'');
  function render() {
    const lang = $('locale').value;
    const [title,glossary,workshopLabel,search,all,results,example,unavailable,language] = translations[lang];
    document.documentElement.lang = lang;
    document.title = title+' · TEC';
    document.querySelector('h1').textContent = title;
    $('glossary-link').textContent = glossary;
    const glossaryQuery = new URLSearchParams({lang});
    if (params.get('source') === 'atelier' && $('workshop').value) glossaryQuery.set('atelier',$('workshop').value);
    $('glossary-link').href = (params.get('source') === 'atelier' ? 'index.html?' : 'lexique.html?')+glossaryQuery;
    $('locale').setAttribute('aria-label',language);
    $('workshop-label').textContent = workshopLabel;
    $('search-label').textContent = search;
    $('workshop').options[0].text = all;
    const filter = $('workshop').value, query = normal($('search').value.trim());
    const groups = new Map();
    let count = 0;
    for (const key of data?.order || Object.keys(data?.entries || {})) {
      const [group,code] = key.split('.');
      if (filter && group !== filter) continue;
      const texts = data.entries[key], used = texts[lang] ? lang : texts.fr ? 'fr' : Object.keys(texts)[0];
      const message = texts[used], sample = data.examples?.[key]?.[used] || '';
      if (query && !normal([key,message,sample].join(' ')).includes(query)) continue;
      if (!groups.has(group)) {
        const section = document.createElement('section');
        section.append(node('h2',workshops[group] || group));
        groups.set(group,section);
      }
      const card = document.createElement('details');
      const summary = document.createElement('summary');
      const lead = message.match(/^.*?[.!?](?=\s|$)/u)?.[0] || message;
      summary.append(node('code',code),' · ',lead);
      summary.lang = used;
      card.append(summary);
      const rest = message.slice(lead.length).trim();
      if (rest) {
        const body = node('p',rest);
        body.lang = used;
        card.append(body);
      }
      if (sample) {
        const pre = document.createElement('pre');
        pre.append(node('code',sample));
        card.append(node('strong',example),pre);
      }
      groups.get(group).append(card);
      count++;
    }
    $('results').replaceChildren(...groups.values());
    $('count').textContent = data ? results+' · '+count : unavailable;
  }
  async function refresh() {
    try {
      const response = await fetch('diagnostics.json',{cache:'no-store'});
      if (!response.ok) throw new Error(String(response.status));
      data = await response.json();
    } catch { data = null; }
    render();
  }
  $('search').addEventListener('input',render);
  for (const id of ['locale','workshop']) $(id).addEventListener('change',() => {
    const url = new URL(location.href);
    url.searchParams.set('lang',$('locale').value);
    if ($('workshop').value) url.searchParams.set('atelier',$('workshop').value);
    else url.searchParams.delete('atelier');
    history.replaceState(null,'',url);
    render();
  });
  const signal = 'tec-references:'+new URL('../../',location.href).pathname+':diagnostics';
  window.addEventListener('storage',e => { if (e.key === signal) refresh(); });
  window.addEventListener('pageshow',e => { if (e.persisted) refresh(); });
  refresh();
})();
