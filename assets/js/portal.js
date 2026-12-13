const preferences = document.querySelector(".preferences");
document.getElementById("language").addEventListener("change", event => setLang(event.target.value));
preferences.hidden = false;

const toolGrid = document.querySelector(".tool-grid");
if (toolGrid) {
  function sortTools() {
    const collator = new Intl.Collator(document.documentElement.lang);
    const cards = Array.from(toolGrid.children);
    cards.sort((a, b) => collator.compare(a.querySelector("h2").textContent, b.querySelector("h2").textContent));
    toolGrid.append(...cards);
  }
  document.addEventListener("tec-language-change", sortTools);
  sortTools();
}
Theme.init({canWrite: true});

const releaseNumber = document.querySelector('[data-release]');
if (releaseNumber) {
  fetch(releaseNumber.dataset.release, {cache:'no-cache'})
    .then(response => response.ok ? response.json() : null)
    .then(manifest => {
      if (manifest?.application !== 'webeLi-tec' || typeof manifest.version !== 'string') return;
      releaseNumber.lastElementChild.textContent = manifest.version;
      releaseNumber.hidden = false;
    })
    .catch(() => {}); // An incomplete local copy still provides navigation.

  function updateIconTitles() {
    for (const link of document.querySelectorAll('.site-footer nav a, .desktop-downloads summary')) {
      link.title = link.querySelector('.sr-only').textContent;
    }
  }
  updateIconTitles();
  document.addEventListener('tec-language-change', updateIconTitles);
}

const downloads = document.querySelector('.desktop-downloads');
if (downloads && !document.documentElement.dataset.tecDesktop && !navigator.userAgent.endsWith(' TEC-Desktop')) {
  downloads.hidden = false;
  const packages = [
    ['TECd-Windows-x64.zip', 'Windows 11 · x64'],
    ['TECd-macOS-arm64.zip', 'macOS · Apple Silicon'],
    ['TECd-macOS-x64.zip', 'macOS · Intel'],
    ['TECd-Debian-amd64.tar.gz', 'Debian 12 / 13 · amd64'],
  ];
  const repository = 'https://github.com/antoinemelo/webeLi-prog/releases';
  const status = downloads.querySelector('[role=status]');
  let loading = false;
  downloads.addEventListener('toggle', async () => {
    if (!downloads.open || loading || downloads.querySelector('[data-package]')) return;
    loading = true;
    status.dataset.i18n = 'portalLooking';
    status.textContent = translations[document.documentElement.lang].portalLooking;
    try {
      const response = await fetch('https://api.github.com/repos/antoinemelo/webeLi-prog/releases/latest',
        {credentials:'omit', referrerPolicy:'no-referrer', signal:AbortSignal.timeout(8000)});
      if (response.ok) {
        const release = await response.json();
        for (const [name, label] of packages) {
          if (!release.assets?.some(asset => asset.name === name && asset.state === 'uploaded')) continue;
          const link = document.createElement('a');
          link.href = repository + '/download/' + encodeURIComponent(release.tag_name) + '/' + name;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          link.textContent = label;
          link.dataset.package = name;
          status.before(link);
        }
      }
    } catch { /* The release index remains available as a regular link. */ }
    loading = false;
    status.hidden = !!downloads.querySelector('[data-package]');
    status.dataset.i18n = 'portalNoDownloads';
    status.textContent = translations[document.documentElement.lang].portalNoDownloads;
  });
}
