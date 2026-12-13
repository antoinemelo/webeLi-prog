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
    for (const link of document.querySelectorAll('.site-footer nav a')) {
      link.title = link.querySelector('.sr-only').textContent;
    }
  }
  updateIconTitles();
  document.addEventListener('tec-language-change', updateIconTitles);
}
